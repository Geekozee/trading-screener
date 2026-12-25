"""
Shadow Account Journal Replay (RM0, Zero LLM Burn)
Replays logged trades from journal.db (both manual trades and Auto Paper-Bot trades)
bar-by-bar against historical OHLCV data following strict, unemotional SL / TP rules.
Quantifies the exact RM/$ discipline gap caused by early profit-taking or moving stops.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
import sqlite3

import pandas as pd

from agents.data_cache import get_ohlcv


DB_PATH = Path(__file__).resolve().parent.parent / "journal.db"


def _replay_one(trade: dict[str, Any]) -> dict[str, Any]:
    sym = str(trade["symbol"]).strip().upper()
    entry = float(trade["entry_price"])
    sl = float(trade["stop_loss"])
    tp = float(trade["take_profit"])
    shares = float(trade["shares"])
    opened_str = str(trade["opened_at"])
    actual_pnl = float(trade["actual_pnl"])
    actual_exit = float(trade["actual_exit"])

    # Fetch recent 5m or 1h bars (1h covers up to 60d cleanly)
    df, _ = get_ohlcv(sym, period="60d", interval="1h")
    if df is None or df.empty:
        df, _ = get_ohlcv(sym, period="6mo", interval="1d")

    shadow_exit = actual_exit
    shadow_reason = "NO BAR DATA"
    if df is not None and not df.empty:
        try:
            open_dt = pd.to_datetime(opened_str)
            after = df[df.index >= open_dt]
            if after.empty:
                after = df.tail(5)
            hit = False
            for _, bar in after.iterrows():
                lo = float(bar["Low"])
                hi = float(bar["High"])
                if lo <= sl:
                    shadow_exit = sl
                    shadow_reason = "STRICT SL"
                    hit = True
                    break
                if hi >= tp:
                    shadow_exit = tp
                    shadow_reason = "STRICT TP"
                    hit = True
                    break
            if not hit:
                shadow_exit = float(after["Close"].iloc[-1])
                shadow_reason = "STILL OPEN (MTM)"
        except Exception:
            shadow_reason = "REPLAY FALLBACK"

    shadow_pnl = round((shadow_exit - entry) * shares, 2)
    gap = round(actual_pnl - shadow_pnl, 2)  # positive = beat rules, negative = emotional leak

    if gap < -0.5:
        habit = "Costly override (exited early or widened SL)"
    elif gap > 0.5:
        habit = "Discretionary edge (exited better than static TP/SL)"
    else:
        habit = "Disciplined execution (matched plan)"

    return {
        "source": trade["source"],
        "symbol": sym,
        "opened_at": opened_str,
        "entry": round(entry, 4),
        "sl": round(sl, 4),
        "tp": round(tp, 4),
        "actual_exit": round(actual_exit, 4),
        "actual_pnl": round(actual_pnl, 2),
        "shadow_exit": round(shadow_exit, 4),
        "shadow_pnl": shadow_pnl,
        "shadow_reason": shadow_reason,
        "discipline_gap": gap,
        "habit_note": habit,
    }


def run_shadow_replay(source: str = "all") -> dict[str, Any]:
    """Replay closed trades from journal.db (manual, bot, or all) against strict SL/TP."""
    if not DB_PATH.exists():
        return {"ok": True, "trades_count": 0, "summary": "No journal.db found yet.", "items": []}

    raw_trades: list[dict[str, Any]] = []
    with sqlite3.connect(DB_PATH, timeout=10) as conn:
        conn.row_factory = sqlite3.Row
        if source in ("all", "manual"):
            try:
                rows = conn.execute(
                    "SELECT * FROM trades WHERE status IN ('WIN','LOSS','BREAKEVEN') ORDER BY id DESC LIMIT 20"
                ).fetchall()
                for r in rows:
                    raw_trades.append(
                        {
                            "source": "MANUAL",
                            "symbol": r["symbol"],
                            "opened_at": r["created_at"],
                            "entry_price": r["entry_price"],
                            "stop_loss": r["stop_loss"],
                            "take_profit": r["take_profit"],
                            "shares": r["shares"],
                            "actual_exit": r["exit_price"] or r["entry_price"],
                            "actual_pnl": r["pnl_amount"] or 0.0,
                        }
                    )
            except Exception:
                pass
        if source in ("all", "bot"):
            try:
                rows = conn.execute(
                    "SELECT * FROM bot_trades WHERE status IN ('WIN','LOSS','BREAKEVEN') ORDER BY id DESC LIMIT 20"
                ).fetchall()
                for r in rows:
                    raw_trades.append(
                        {
                            "source": "BOT",
                            "symbol": r["symbol"],
                            "opened_at": r["opened_at"],
                            "entry_price": r["entry_price"],
                            "stop_loss": r["initial_sl"] or r["stop_loss"],
                            "take_profit": r["take_profit"],
                            "shares": r["shares"],
                            "actual_exit": r["exit_price"] or r["entry_price"],
                            "actual_pnl": r["pnl_net"] or 0.0,
                        }
                    )
            except Exception:
                pass

    if not raw_trades:
        return {
            "ok": True,
            "trades_count": 0,
            "actual_total_pnl": 0.0,
            "shadow_total_pnl": 0.0,
            "discipline_gap": 0.0,
            "summary": "No closed trades in journal.db yet. Close a manual or bot paper trade to run Shadow Replay!",
            "items": [],
        }

    items = [_replay_one(t) for t in raw_trades]
    actual_total = round(sum(i["actual_pnl"] for i in items), 2)
    shadow_total = round(sum(i["shadow_pnl"] for i in items), 2)
    gap_total = round(actual_total - shadow_total, 2)

    if gap_total < -1.0:
        summary = f"Discipline Leak: Actual ({actual_total:+.2f}) trailed strict SL/TP rules ({shadow_total:+.2f}) by {gap_total:+.2f}. Stop overriding exits!"
    elif gap_total > 1.0:
        summary = f"Outperformed Static Rules: Actual ({actual_total:+.2f}) beat static SL/TP ({shadow_total:+.2f}) by {gap_total:+.2f}."
    else:
        summary = f"Tight Execution: Actual ({actual_total:+.2f}) closely tracked strict SL/TP rules ({shadow_total:+.2f})."

    return {
        "ok": True,
        "trades_count": len(items),
        "actual_total_pnl": actual_total,
        "shadow_total_pnl": shadow_total,
        "discipline_gap": gap_total,
        "summary": summary,
        "items": items,
    }
