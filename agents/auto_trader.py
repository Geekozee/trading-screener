"""
Auto Paper-Trading Engine (24/7 Simulation — RM0 Real Money Risk)
Connects the 4 Strategy Managers (Scalp / Day / Swing / Position) to an automated
paper-trading loop with strict Shariah guardrails, realistic brokerage fees,
live SL/TP monitoring, equity curve tracking, and a daily-loss kill-switch.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any
import json
import math
import sqlite3
import threading
import time

import yfinance as yf

from agents.orchestrator import run_desk_scan
from agents.scout import WATCHLISTS
from agents.telegram_bot import load_config as load_tg_config, send_message
from agents.market_regime import get_market_regime
from agents.risk_analytics import check_correlation_with_open, portfolio_correlation_summary


DB_PATH = Path(__file__).resolve().parent.parent / "journal.db"

DEFAULT_CONFIG: dict[str, Any] = {
    "market": "us_scalp",
    "style": "auto",          # auto | scalp | day | swing | position
    "starting_capital": 1000.0,
    "min_confidence": 60,
    "max_positions": 3,
    "max_daily_loss_pct": 3.0,
    "interval_sec": 180,
    "shariah_only": True,
    "notify_telegram": True,
    "respect_regime": True,
    "smart_exits": True,
    "max_corr": 0.80,
}


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _prefix_for(market: str) -> str:
    return WATCHLISTS.get(market, WATCHLISTS["us_scalp"])["symbol_prefix"]


def _est_fee(market: str, cost: float) -> float:
    if market == "bursa":
        return round(max(6.0, cost * 0.0025), 2)
    if market == "crypto":
        return round(cost * 0.002, 2)
    return 1.98  # US round-trip platform fee estimate


def _fast_price(symbol: str) -> float | None:
    try:
        fi = yf.Ticker(symbol).fast_info
        p = fi.get("lastPrice") or fi.get("regularMarketPrice")
        if p and float(p) > 0:
            return round(float(p), 5)
    except Exception:
        pass
    try:
        h = yf.Ticker(symbol).history(period="1d", interval="1m")
        if h is not None and not h.empty:
            return round(float(h["Close"].iloc[-1]), 5)
    except Exception:
        pass
    return None


class AutoPaperTrader:
    """Thread-safe 24/7 paper-trading bot backed by local SQLite."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self._lock = threading.RLock()
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._cycle_busy = False
        self._running = False
        self._kill_switch_hit = False
        self._last_cycle_at: str | None = None
        self._last_error: str | None = None
        self._init_db()

    # ------------------------------------------------------------------
    # SQLite schema & helpers
    # ------------------------------------------------------------------
    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bot_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bot_trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    opened_at TEXT NOT NULL,
                    closed_at TEXT,
                    market TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    style TEXT NOT NULL,
                    confidence INTEGER NOT NULL,
                    entry_price REAL NOT NULL,
                    last_price REAL NOT NULL,
                    stop_loss REAL NOT NULL,
                    take_profit REAL NOT NULL,
                    shares REAL NOT NULL,
                    position_cost REAL NOT NULL,
                    fee_est REAL NOT NULL,
                    exit_price REAL,
                    exit_reason TEXT,
                    status TEXT NOT NULL DEFAULT 'OPEN',
                    pnl_net REAL DEFAULT 0.0,
                    pnl_pct REAL DEFAULT 0.0,
                    initial_sl REAL DEFAULT 0.0,
                    high_water REAL DEFAULT 0.0,
                    be_armed INTEGER DEFAULT 0
                )
                """
            )
            # Safe schema migration for existing journal.db
            existing_cols = {r["name"] for r in conn.execute("PRAGMA table_info(bot_trades)").fetchall()}
            for col_name, col_def in (
                ("initial_sl", "REAL DEFAULT 0.0"),
                ("high_water", "REAL DEFAULT 0.0"),
                ("be_armed", "INTEGER DEFAULT 0"),
            ):
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE bot_trades ADD COLUMN {col_name} {col_def}")
            conn.execute("UPDATE bot_trades SET initial_sl = stop_loss WHERE initial_sl IS NULL OR initial_sl <= 0")
            conn.execute("UPDATE bot_trades SET high_water = MAX(entry_price, last_price) WHERE high_water IS NULL OR high_water <= 0")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bot_equity (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    equity REAL NOT NULL,
                    cash REAL NOT NULL,
                    unrealized REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bot_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL
                )
                """
            )
            # Ensure default config & initial equity point exist
            row = conn.execute("SELECT value FROM bot_meta WHERE key = 'config'").fetchone()
            if not row:
                conn.execute(
                    "INSERT INTO bot_meta (key, value) VALUES ('config', ?)",
                    (json.dumps(DEFAULT_CONFIG),),
                )
            eq_count = conn.execute("SELECT COUNT(*) AS c FROM bot_equity").fetchone()["c"]
            if eq_count == 0:
                cfg = self._load_config_unlocked(conn)
                cap = float(cfg["starting_capital"])
                conn.execute(
                    "INSERT INTO bot_equity (ts, equity, cash, unrealized) VALUES (?, ?, ?, 0.0)",
                    (_now_str(), cap, cap),
                )
            conn.commit()

    def _load_config_unlocked(self, conn: sqlite3.Connection) -> dict[str, Any]:
        row = conn.execute("SELECT value FROM bot_meta WHERE key = 'config'").fetchone()
        cfg = dict(DEFAULT_CONFIG)
        if row:
            try:
                cfg.update(json.loads(row["value"]))
            except Exception:
                pass
        return cfg

    def get_config(self) -> dict[str, Any]:
        with self._lock, self._conn() as conn:
            return self._load_config_unlocked(conn)

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._conn() as conn:
            cfg = self._load_config_unlocked(conn)
            for k in DEFAULT_CONFIG:
                if k in updates and updates[k] is not None:
                    cfg[k] = updates[k]
            # Clamp safe ranges
            cfg["starting_capital"] = max(100.0, float(cfg["starting_capital"]))
            cfg["min_confidence"] = max(40, min(95, int(cfg["min_confidence"])))
            cfg["max_positions"] = max(1, min(10, int(cfg["max_positions"])))
            cfg["max_daily_loss_pct"] = max(0.5, min(15.0, float(cfg["max_daily_loss_pct"])))
            cfg["interval_sec"] = max(60, min(3600, int(cfg["interval_sec"])))
            cfg["max_corr"] = max(0.30, min(0.99, float(cfg.get("max_corr", 0.80))))
            if cfg["market"] not in ("us_scalp", "bursa", "crypto"):
                cfg["market"] = "us_scalp"
            if cfg["style"] not in ("auto", "scalp", "day", "swing", "position"):
                cfg["style"] = "auto"
            conn.execute(
                "INSERT OR REPLACE INTO bot_meta (key, value) VALUES ('config', ?)",
                (json.dumps(cfg),),
            )
            conn.commit()
            self._log_unlocked(
                conn,
                "INFO",
                f"Config updated: {cfg['market']} | style={cfg['style']} | min_conf={cfg['min_confidence']}% | max_pos={cfg['max_positions']} | kill=-{cfg['max_daily_loss_pct']}%",
            )
            conn.commit()
            return cfg

    def _log_unlocked(self, conn: sqlite3.Connection, level: str, message: str) -> None:
        conn.execute(
            "INSERT INTO bot_logs (ts, level, message) VALUES (?, ?, ?)",
            (_now_str(), level, message),
        )
        conn.execute(
            "DELETE FROM bot_logs WHERE id NOT IN (SELECT id FROM bot_logs ORDER BY id DESC LIMIT 120)"
        )

    def _notify_tg(self, text_html: str, cfg: dict[str, Any]) -> None:
        if not cfg.get("notify_telegram", True):
            return
        try:
            tg = load_tg_config()
            if tg.get("bot_token") and tg.get("chat_id"):
                send_message(text_html)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Lifecycle: Start / Stop / Reset / Close All
    # ------------------------------------------------------------------
    def start(self) -> dict[str, Any]:
        with self._lock:
            if self._running:
                return self.get_status()
            self._kill_switch_hit = False
            self._last_error = None
            self._stop_evt.clear()
            self._running = True
            with self._conn() as conn:
                cfg = self._load_config_unlocked(conn)
                self._log_unlocked(
                    conn,
                    "START",
                    f"Auto Paper-Bot STARTED ({cfg['market']} • {cfg['style'].upper()} • scan every {cfg['interval_sec']}s).",
                )
                conn.commit()
            self._thread = threading.Thread(target=self._loop, name="AutoPaperTrader", daemon=True)
            self._thread.start()
        return self.get_status()

    def stop(self, reason: str = "Paused by user.") -> dict[str, Any]:
        with self._lock:
            self._running = False
            self._stop_evt.set()
            with self._conn() as conn:
                self._log_unlocked(conn, "STOP", f"Auto Paper-Bot STOPPED — {reason}")
                conn.commit()
        return self.get_status()

    def reset(self, starting_capital: float | None = None) -> dict[str, Any]:
        with self._lock:
            self._running = False
            self._stop_evt.set()
            self._kill_switch_hit = False
            self._last_error = None
            self._last_cycle_at = None
            with self._conn() as conn:
                cfg = self._load_config_unlocked(conn)
                if starting_capital is not None and starting_capital >= 100:
                    cfg["starting_capital"] = float(starting_capital)
                    conn.execute(
                        "INSERT OR REPLACE INTO bot_meta (key, value) VALUES ('config', ?)",
                        (json.dumps(cfg),),
                    )
                cap = float(cfg["starting_capital"])
                conn.execute("DELETE FROM bot_trades")
                conn.execute("DELETE FROM bot_equity")
                conn.execute("DELETE FROM bot_logs")
                conn.execute(
                    "INSERT INTO bot_equity (ts, equity, cash, unrealized) VALUES (?, ?, ?, 0.0)",
                    (_now_str(), cap, cap),
                )
                self._log_unlocked(conn, "INFO", f"Paper account reset to {_prefix_for(cfg['market'])}{cap:,.2f}.")
                conn.commit()
        return self.get_status()

    def close_position(self, trade_id: int, reason: str = "MANUAL CLOSE") -> dict[str, Any]:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM bot_trades WHERE id = ? AND status = 'OPEN'", (trade_id,)).fetchone()
            if not row:
                return self.get_status()
            price = _fast_price(row["symbol"]) or float(row["last_price"])
            self._close_trade_unlocked(conn, dict(row), price, reason)
            self._record_equity_unlocked(conn)
            conn.commit()
        return self.get_status()

    def close_all_positions(self, reason: str = "CLOSE ALL") -> dict[str, Any]:
        with self._lock, self._conn() as conn:
            rows = conn.execute("SELECT * FROM bot_trades WHERE status = 'OPEN'").fetchall()
            for r in rows:
                d = dict(r)
                price = _fast_price(d["symbol"]) or float(d["last_price"])
                self._close_trade_unlocked(conn, d, price, reason)
            if rows:
                self._record_equity_unlocked(conn)
                conn.commit()
        return self.get_status()

    # ------------------------------------------------------------------
    # Background 24/7 loop & on-demand cycle
    # ------------------------------------------------------------------
    def _loop(self) -> None:
        last_scan_ts = 0.0
        while not self._stop_evt.is_set():
            cfg = self.get_config()
            now = time.time()
            try:
                # 1. Monitor open positions frequently (every ~15s)
                self._monitor_open_positions()
                if self._kill_switch_hit:
                    break
                # 2. Full Strategy Manager scan every interval_sec
                if now - last_scan_ts >= float(cfg["interval_sec"]):
                    self.run_cycle()
                    last_scan_ts = time.time()
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)
                    with self._conn() as conn:
                        self._log_unlocked(conn, "WARN", f"Loop warning: {str(exc)[:140]}")
                        conn.commit()
            self._stop_evt.wait(15.0)

    def _compute_account_unlocked(self, conn: sqlite3.Connection) -> dict[str, Any]:
        cfg = self._load_config_unlocked(conn)
        start_cap = float(cfg["starting_capital"])
        rows = [dict(r) for r in conn.execute("SELECT * FROM bot_trades ORDER BY id DESC").fetchall()]
        open_pos = [r for r in rows if r["status"] == "OPEN"]
        closed = [r for r in rows if r["status"] != "OPEN"]

        realized_pnl = round(sum(float(r["pnl_net"] or 0.0) for r in closed), 2)
        locked_cost = round(sum(float(r["position_cost"] or 0.0) for r in open_pos), 2)
        unrealized_pnl = round(
            sum((float(r["last_price"]) - float(r["entry_price"])) * float(r["shares"]) for r in open_pos),
            2,
        )
        cash = round(start_cap + realized_pnl - locked_cost, 2)
        equity = round(start_cap + realized_pnl + unrealized_pnl, 2)

        # Daily P&L for kill-switch
        today = _today_str()
        today_realized = sum(
            float(r["pnl_net"] or 0.0) for r in closed if str(r.get("closed_at") or "").startswith(today)
        )
        daily_pnl = round(today_realized + unrealized_pnl, 2)
        daily_loss_pct = round((-daily_pnl / start_cap * 100.0), 2) if (daily_pnl < 0 and start_cap > 0) else 0.0

        return {
            "cfg": cfg,
            "start_cap": start_cap,
            "open_pos": open_pos,
            "closed": closed,
            "realized_pnl": realized_pnl,
            "unrealized_pnl": unrealized_pnl,
            "cash": cash,
            "equity": equity,
            "daily_pnl": daily_pnl,
            "daily_loss_pct": daily_loss_pct,
        }

    def _record_equity_unlocked(self, conn: sqlite3.Connection) -> None:
        acc = self._compute_account_unlocked(conn)
        conn.execute(
            "INSERT INTO bot_equity (ts, equity, cash, unrealized) VALUES (?, ?, ?, ?)",
            (_now_str(), acc["equity"], acc["cash"], acc["unrealized_pnl"]),
        )
        conn.execute(
            "DELETE FROM bot_equity WHERE id NOT IN (SELECT id FROM bot_equity ORDER BY id DESC LIMIT 200)"
        )

    def _close_trade_unlocked(
        self, conn: sqlite3.Connection, trade: dict[str, Any], exit_price: float, reason: str
    ) -> None:
        entry = float(trade["entry_price"])
        shares = float(trade["shares"])
        fee = float(trade["fee_est"])
        gross = (exit_price - entry) * shares
        net = round(gross - fee, 2)
        pct = round(((exit_price - entry) / entry * 100.0), 2) if entry > 0 else 0.0
        status = "WIN" if net > 0.01 else ("LOSS" if net < -0.01 else "BREAKEVEN")
        conn.execute(
            """
            UPDATE bot_trades
            SET last_price = ?, exit_price = ?, exit_reason = ?, status = ?,
                pnl_net = ?, pnl_pct = ?, closed_at = ?
            WHERE id = ?
            """,
            (exit_price, exit_price, reason, status, net, pct, _now_str(), trade["id"]),
        )
        prefix = _prefix_for(trade["market"])
        self._log_unlocked(
            conn,
            "WIN" if status == "WIN" else "LOSS",
            f"{reason}: {trade['symbol']} ({trade['style']}) @ {prefix}{exit_price:.4g} | Net {net:+.2f} ({pct:+.2f}%, fee {prefix}{fee:.2f})",
        )
        cfg = self._load_config_unlocked(conn)
        emoji = "🎯" if status == "WIN" else "🛑"
        self._notify_tg(
            f"{emoji} <b>AUTO PAPER {reason}: {trade['symbol']}</b>\n"
            f"Style: {trade['style'].upper()} | Exit: {prefix}{exit_price:.4g}\n"
            f"Net P&amp;L: <b>{prefix}{net:+.2f} ({pct:+.2f}%)</b> (after fee)",
            cfg,
        )

    def _monitor_open_positions(self) -> None:
        with self._lock, self._conn() as conn:
            open_rows = [dict(r) for r in conn.execute("SELECT * FROM bot_trades WHERE status = 'OPEN'").fetchall()]
        if not open_rows:
            return

        symbols = list({r["symbol"] for r in open_rows})
        prices: dict[str, float] = {}
        with ThreadPoolExecutor(max_workers=min(6, len(symbols))) as pool:
            for sym, p in zip(symbols, pool.map(_fast_price, symbols)):
                if p is not None:
                    prices[sym] = p

        with self._lock, self._conn() as conn:
            cfg = self._load_config_unlocked(conn)
            smart_exits = bool(cfg.get("smart_exits", True))
            changed = False
            now_dt = datetime.now()
            for r in open_rows:
                p = prices.get(r["symbol"])
                if p is None:
                    continue
                entry = float(r["entry_price"])
                cur_sl = float(r["stop_loss"])
                init_sl = float(r.get("initial_sl") or cur_sl)
                init_risk = max(entry - init_sl, entry * 0.003)
                high_water = max(float(r.get("high_water") or entry), p)
                be_armed = int(r.get("be_armed") or 0)
                prefix = _prefix_for(r["market"])

                # Smart Exit Manager: Breakeven at +1R + Trailing Stop
                if smart_exits and init_risk > 0:
                    if not be_armed and p >= entry + init_risk:
                        be_armed = 1
                        new_sl = round(entry * 1.001, 5)
                        if new_sl > cur_sl:
                            cur_sl = new_sl
                            self._log_unlocked(
                                conn,
                                "INFO",
                                f"BE ARMED: {r['symbol']} hit +1R ({prefix}{p:.4g}) — SL moved to breakeven {prefix}{cur_sl:.4g}",
                            )
                    if be_armed:
                        trail_sl = round(high_water - 0.8 * init_risk, 5)
                        if trail_sl > cur_sl:
                            cur_sl = trail_sl

                # Time-Stop for dead intraday trades (scalp >90m, day >8h)
                time_stopped = False
                if smart_exits and r.get("style") in ("scalp", "day"):
                    try:
                        opened_dt = datetime.strptime(str(r["opened_at"]), "%Y-%m-%d %H:%M:%S")
                        age_min = (now_dt - opened_dt).total_seconds() / 60.0
                        max_age = 90.0 if r["style"] == "scalp" else 480.0
                        move_pct = abs((p - entry) / entry * 100.0) if entry > 0 else 0.0
                        if age_min >= max_age and move_pct < 0.4:
                            self._close_trade_unlocked(conn, r, p, "TIME STOP")
                            changed = True
                            time_stopped = True
                    except Exception:
                        pass
                if time_stopped:
                    continue

                if p <= cur_sl:
                    reason = "TRAIL STOP" if be_armed else "SL HIT"
                    self._close_trade_unlocked(conn, r, p, reason)
                    changed = True
                elif p >= float(r["take_profit"]):
                    self._close_trade_unlocked(conn, r, p, "TP HIT")
                    changed = True
                else:
                    conn.execute(
                        "UPDATE bot_trades SET last_price = ?, stop_loss = ?, high_water = ?, be_armed = ? WHERE id = ?",
                        (p, cur_sl, high_water, be_armed, r["id"]),
                    )
                    changed = True

            acc = self._compute_account_unlocked(conn)
            max_loss = float(acc["cfg"]["max_daily_loss_pct"])
            if acc["daily_loss_pct"] >= max_loss and not self._kill_switch_hit:
                self._kill_switch_hit = True
                self._running = False
                self._stop_evt.set()
                self._log_unlocked(
                    conn,
                    "KILL",
                    f"KILL-SWITCH TRIGGERED: Daily drawdown -{acc['daily_loss_pct']:.2f}% hit limit -{max_loss:.1f}%. Bot auto-paused.",
                )
            if changed:
                self._record_equity_unlocked(conn)
            conn.commit()

    def run_cycle(self) -> dict[str, Any]:
        """Run 1 complete monitor + Strategy Manager scan + paper-execution cycle."""
        with self._lock:
            if self._cycle_busy:
                return self.get_status()
            self._cycle_busy = True

        try:
            self._monitor_open_positions()
            if self._kill_switch_hit:
                return self.get_status()

            cfg = self.get_config()
            market = cfg["market"]
            style_pref = cfg["style"]
            min_conf = int(cfg["min_confidence"])
            max_pos = int(cfg["max_positions"])
            shariah_only = bool(cfg["shariah_only"])

            with self._lock, self._conn() as conn:
                acc = self._compute_account_unlocked(conn)
                budget = max(100.0, acc["equity"])

            # Market Regime & Exposure Coach gate (spot long-only protection)
            regime = get_market_regime(market)
            respect_regime = bool(cfg.get("respect_regime", True))
            size_mult = float(regime.get("size_multiplier", 1.0)) if respect_regime else 1.0
            if respect_regime and not regime.get("allow_new_buys", True):
                with self._lock, self._conn() as conn:
                    self._log_unlocked(
                        conn,
                        "WARN",
                        f"REGIME PAUSE ({regime['posture']}): {regime['summary']} Skipping new entries.",
                    )
                    self._last_cycle_at = _now_str()
                    conn.commit()
                return self.get_status()

            scan = run_desk_scan(
                market=market,
                budget=budget,
                shariah_only=shariah_only,
            )

            # Collect candidate BUY setups from the 4 Strategy Managers
            candidates: list[dict[str, Any]] = []
            for item in scan.get("results", []):
                if not item.get("ok") or item.get("grade") == "BLOCKED":
                    continue
                sh_status = (item.get("fundamental") or {}).get("shariah_status", "REVIEW")
                if shariah_only and sh_status != "SHARIAH PASS":
                    continue
                managers = (item.get("strategy") or {}).get("managers") or []
                for m in managers:
                    if style_pref != "auto" and m.get("key") != style_pref:
                        continue
                    if m.get("stance") != "BUY" or not m.get("plan"):
                        continue
                    conf = int(m.get("confidence", 0))
                    if conf < min_conf:
                        continue
                    candidates.append(
                        {
                            "symbol": item["symbol"],
                            "style": m["key"],
                            "confidence": conf,
                            "plan": m["plan"],
                        }
                    )

            # Highest confidence first, unique per symbol
            candidates.sort(key=lambda c: -c["confidence"])
            seen_syms: set[str] = set()
            unique_cands: list[dict[str, Any]] = []
            for c in candidates:
                if c["symbol"] not in seen_syms:
                    seen_syms.add(c["symbol"])
                    unique_cands.append(c)

            opened_count = 0
            with self._lock, self._conn() as conn:
                acc = self._compute_account_unlocked(conn)
                open_syms = {r["symbol"] for r in acc["open_pos"]}
                open_count = len(acc["open_pos"])
                cash = acc["cash"]
                prefix = _prefix_for(market)

                for cand in unique_cands:
                    if open_count >= max_pos:
                        break
                    if cand["symbol"] in open_syms:
                        continue
                    # Correlation / Concentration Guardrail (avoid stacking clones of the same bet)
                    max_corr_lim = float(cfg.get("max_corr", 0.80))
                    corr_chk = check_correlation_with_open(cand["symbol"], list(open_syms), threshold=max_corr_lim)
                    if corr_chk["blocked"]:
                        self._log_unlocked(
                            conn,
                            "WARN",
                            f"CORR SKIP: {cand['symbol']} ({corr_chk['max_corr']:.2f} corr with {corr_chk['conflict_symbol']} ≥ {max_corr_lim:.2f})",
                        )
                        continue
                    plan = cand["plan"]
                    entry = float(plan["entry"])
                    sl = float(plan["sl"])
                    tp = float(plan["tp1"])
                    if entry <= 0 or sl <= 0 or tp <= entry:
                        continue

                    # Allocate at most 1/max_pos of equity (scaled by Exposure Coach multiplier!)
                    slot_cap = min(cash, (acc["equity"] / max_pos) * size_mult)
                    if slot_cap < 50:
                        continue

                    # Respect manager's risk sizing, capped by slot_cap
                    risk_dist = max(entry - sl, entry * 0.003)
                    risk_amt = acc["equity"] * (float(plan.get("risk_pct", 1.0)) / 100.0) * size_mult
                    raw_shares = min(risk_amt / risk_dist, slot_cap / entry)

                    if market == "bursa":
                        lots = int(raw_shares // 100)
                        if lots < 1:
                            if slot_cap >= entry * 100:
                                lots = 1
                            else:
                                continue
                        shares = float(lots * 100)
                    elif market == "crypto":
                        shares = round(raw_shares, 5)
                    else:
                        shares = round(raw_shares, 4) if raw_shares < 10 else float(int(math.floor(raw_shares)))

                    cost = round(shares * entry, 2)
                    if shares <= 0 or cost > cash or cost < 20:
                        continue

                    fee = _est_fee(market, cost)
                    # Skip if estimated fee eats >= 35% of expected TP1 profit
                    expected_profit = (tp - entry) * shares
                    if expected_profit <= 0 or (fee / expected_profit) >= 0.35:
                        continue

                    conn.execute(
                        """
                        INSERT INTO bot_trades (
                            opened_at, market, symbol, style, confidence,
                            entry_price, last_price, stop_loss, take_profit,
                            shares, position_cost, fee_est, status,
                            initial_sl, high_water, be_armed
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, ?, 0)
                        """,
                        (
                            _now_str(),
                            market,
                            cand["symbol"],
                            cand["style"],
                            cand["confidence"],
                            entry,
                            entry,
                            sl,
                            tp,
                            shares,
                            cost,
                            fee,
                            sl,
                            entry,
                        ),
                    )
                    cash = round(cash - cost, 2)
                    open_count += 1
                    open_syms.add(cand["symbol"])
                    opened_count += 1
                    self._log_unlocked(
                        conn,
                        "BUY",
                        f"AUTO BUY {cand['symbol']} ({cand['style'].upper()} {cand['confidence']}%) • {shares} @ {prefix}{entry:.4g} | SL {prefix}{sl:.4g} | TP1 {prefix}{tp:.4g}",
                    )
                    self._notify_tg(
                        f"🤖 <b>AUTO PAPER BUY: {cand['symbol']}</b>\n"
                        f"Manager: <b>{cand['style'].upper()} ({cand['confidence']}%)</b> | {shares} units\n"
                        f"Entry: {prefix}{entry:.4g} | SL: {prefix}{sl:.4g} | TP1: {prefix}{tp:.4g}",
                        cfg,
                    )

                self._log_unlocked(
                    conn,
                    "SCAN",
                    f"Cycle done ({market} • {style_pref}): {len(unique_cands)} qualified BUY, {opened_count} opened, {open_count}/{max_pos} open.",
                )
                self._record_equity_unlocked(conn)
                self._last_cycle_at = _now_str()
                self._last_error = None
                conn.commit()
        finally:
            with self._lock:
                self._cycle_busy = False

        return self.get_status()

    # ------------------------------------------------------------------
    # Full Status Snapshot for UI
    # ------------------------------------------------------------------
    def get_status(self) -> dict[str, Any]:
        with self._lock, self._conn() as conn:
            acc = self._compute_account_unlocked(conn)
            cfg = acc["cfg"]
            start_cap = acc["start_cap"]
            equity = acc["equity"]
            net_pnl = round(equity - start_cap, 2)
            net_pnl_pct = round((net_pnl / start_cap * 100.0), 2) if start_cap > 0 else 0.0

            closed = acc["closed"]
            wins = [t for t in closed if t["status"] == "WIN"]
            losses = [t for t in closed if t["status"] == "LOSS"]
            win_rate = round((len(wins) / len(closed) * 100.0), 1) if closed else 0.0
            total_fees = round(sum(float(t["fee_est"] or 0.0) for t in closed), 2)

            eq_rows = [dict(r) for r in conn.execute("SELECT ts, equity, cash, unrealized FROM bot_equity ORDER BY id ASC").fetchall()]
            peak = start_cap
            max_dd = 0.0
            for pt in eq_rows:
                val = float(pt["equity"])
                if val > peak:
                    peak = val
                dd = ((peak - val) / peak * 100.0) if peak > 0 else 0.0
                if dd > max_dd:
                    max_dd = dd

            logs = [dict(r) for r in conn.execute("SELECT ts, level, message FROM bot_logs ORDER BY id DESC LIMIT 30").fetchall()]

            # Enrich open positions with live unrealized P&L
            open_enriched = []
            for r in acc["open_pos"]:
                upnl = round((float(r["last_price"]) - float(r["entry_price"])) * float(r["shares"]), 2)
                upct = round(((float(r["last_price"]) - float(r["entry_price"])) / float(r["entry_price"]) * 100.0), 2)
                open_enriched.append({**r, "unrealized_pnl": upnl, "unrealized_pct": upct})

            return {
                "running": self._running,
                "cycle_busy": self._cycle_busy,
                "kill_switch_hit": self._kill_switch_hit,
                "last_cycle_at": self._last_cycle_at,
                "last_error": self._last_error,
                "prefix": _prefix_for(cfg["market"]),
                "regime": get_market_regime(cfg["market"]),
                "correlation": portfolio_correlation_summary([r["symbol"] for r in open_enriched]),
                "config": cfg,
                "account": {
                    "starting_capital": start_cap,
                    "equity": equity,
                    "cash": acc["cash"],
                    "realized_pnl": acc["realized_pnl"],
                    "unrealized_pnl": acc["unrealized_pnl"],
                    "net_pnl": net_pnl,
                    "net_pnl_pct": net_pnl_pct,
                    "daily_loss_pct": acc["daily_loss_pct"],
                    "max_drawdown_pct": round(max_dd, 2),
                    "win_rate": win_rate,
                    "wins": len(wins),
                    "losses": len(losses),
                    "closed_count": len(closed),
                    "open_count": len(open_enriched),
                    "total_fees": total_fees,
                },
                "open_positions": open_enriched,
                "closed_trades": closed[:25],
                "equity_curve": eq_rows[-60:],
                "logs": logs,
            }


BOT = AutoPaperTrader()
