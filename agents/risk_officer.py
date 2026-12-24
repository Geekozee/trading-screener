"""
Agent 4: Risk Officer — Position Sizer, Fee Impact Estimator & SQLite Journal
Calculates exact share sizing, VWAP-based Stop Loss, 1:2 Take Profit, Moomoo fee
drag warnings, and persists ocenz's Paper Trading Journal in local SQLite.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
import math
import sqlite3


DB_PATH = Path(__file__).resolve().parent.parent / "journal.db"


def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                closed_at TEXT,
                market TEXT NOT NULL,
                symbol TEXT NOT NULL,
                setup_grade TEXT NOT NULL,
                entry_price REAL NOT NULL,
                stop_loss REAL NOT NULL,
                take_profit REAL NOT NULL,
                shares REAL NOT NULL,
                budget REAL NOT NULL,
                exit_price REAL,
                status TEXT NOT NULL DEFAULT 'OPEN',
                pnl_amount REAL,
                pnl_pct REAL,
                notes TEXT DEFAULT ''
            )
            """
        )
        conn.commit()


def build_trade_plan(
    entry_price: float,
    vwap: float,
    hod: float,
    budget: float = 1000.0,
    market: str = "us_scalp",
    max_risk_pct: float = 1.0,
) -> dict[str, Any]:
    """Generate a disciplined scalping plan with exact shares, SL, TP, and fee check."""
    if entry_price <= 0:
        return {"valid": False, "warning": "Harga entry tidak sah."}

    # Stop Loss: prefer slightly below VWAP (0.3% buffer) if VWAP is within 0.3%–1.5% below entry
    default_sl = entry_price * (1.0 - max_risk_pct / 100.0)
    if vwap > 0 and vwap < entry_price:
        vwap_sl = vwap * 0.997
        vwap_risk_pct = (entry_price - vwap_sl) / entry_price * 100.0
        if 0.35 <= vwap_risk_pct <= 1.6:
            stop_loss = vwap_sl
            sl_basis = "Bawah VWAP (-0.3% buffer)"
        else:
            stop_loss = default_sl
            sl_basis = f"Had Risk -{max_risk_pct:.1f}% dari Entry"
    else:
        stop_loss = default_sl
        sl_basis = f"Had Risk -{max_risk_pct:.1f}% dari Entry"

    risk_per_share = max(entry_price - stop_loss, entry_price * 0.003)
    # 1:2 Risk-to-Reward Take Profit
    tp_1to2 = entry_price + (risk_per_share * 2.0)
    # Also consider HOD if it offers at least 1:1.3 R:R
    hod_rr = ((hod - entry_price) / risk_per_share) if hod > entry_price else 0.0
    take_profit = tp_1to2
    tp_basis = "Target 1:2 Risk-Reward"
    if 1.4 <= hod_rr < 2.0:
        tp_basis = f"Target 1:2 (HOD di {hod:.2f}, R:R {hod_rr:.1f}x)"

    # Share sizing (whole shares for stocks, fractional for crypto, 100-unit lots for Bursa)
    if market == "bursa":
        lots = int(budget // (entry_price * 100))
        shares = float(max(lots * 100, 100))
        fee_roundtrip = max(6.0, shares * entry_price * 0.0025)  # rough MY brokerage+clearing+stamp
        currency = "RM"
    elif market == "crypto":
        shares = round(budget / entry_price, 5)
        fee_roundtrip = round(budget * 0.002, 2)  # ~0.1% each side
        currency = "$"
    else:
        shares = float(max(int(math.floor(budget / entry_price)), 1))
        fee_roundtrip = 1.98  # Moomoo US ~$0.99 platform fee each side
        currency = "$"

    position_cost = round(shares * entry_price, 2)
    max_loss_amt = round(shares * risk_per_share, 2)
    max_loss_pct = round((risk_per_share / entry_price) * 100.0, 2)
    target_profit_amt = round(shares * (take_profit - entry_price), 2)
    target_profit_pct = round(((take_profit - entry_price) / entry_price) * 100.0, 2)
    net_profit_after_fee = round(target_profit_amt - fee_roundtrip, 2)
    fee_drag_pct = round((fee_roundtrip / target_profit_amt * 100.0), 1) if target_profit_amt > 0 else 100.0

    # Risk Officer warnings
    warnings = []
    if fee_drag_pct >= 20.0:
        warnings.append(
            f"Yuran broker ({currency}{fee_roundtrip:.2f}) makan {fee_drag_pct}% daripada target untung! Naikkan bajet atau elak scalp terlalu nipis."
        )
    if market == "bursa" and position_cost > budget * 1.1:
        warnings.append(
            f"Bursa wajib minimum 1 lot (100 unit = {currency}{position_cost:.2f}), melebihi bajet {currency}{budget:.0f}."
        )
    if not warnings:
        warnings.append(
            f"Saiz posisi sihat. Risiko terkawal {currency}{max_loss_amt:.2f} (-{max_loss_pct}%), target bersih {currency}{net_profit_after_fee:.2f}."
        )

    return {
        "valid": True,
        "currency": currency,
        "entry_price": round(entry_price, 4),
        "stop_loss": round(stop_loss, 4),
        "sl_basis": sl_basis,
        "take_profit": round(take_profit, 4),
        "tp_basis": tp_basis,
        "hod": round(hod, 4),
        "shares": shares,
        "position_cost": position_cost,
        "max_loss_amt": max_loss_amt,
        "max_loss_pct": max_loss_pct,
        "target_profit_amt": target_profit_amt,
        "target_profit_pct": target_profit_pct,
        "rr_ratio": round((take_profit - entry_price) / risk_per_share, 2),
        "est_fee_roundtrip": round(fee_roundtrip, 2),
        "net_profit_after_fee": net_profit_after_fee,
        "fee_drag_pct": fee_drag_pct,
        "risk_note": " ".join(warnings),
    }


def log_trade(payload: dict[str, Any]) -> dict[str, Any]:
    init_db()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    entry = float(payload["entry_price"])
    sl = float(payload["stop_loss"])
    tp = float(payload["take_profit"])
    shares = float(payload["shares"])
    budget = round(entry * shares, 2)

    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute(
            """
            INSERT INTO trades (
                created_at, market, symbol, setup_grade,
                entry_price, stop_loss, take_profit, shares, budget, status, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?)
            """,
            (
                now,
                str(payload.get("market", "us_scalp")),
                str(payload["symbol"]).upper().strip(),
                str(payload.get("setup_grade", "MANUAL")),
                entry,
                sl,
                tp,
                shares,
                budget,
                str(payload.get("notes", "")).strip(),
            ),
        )
        conn.commit()
        trade_id = cur.lastrowid

    return get_trade(trade_id)


def close_trade(trade_id: int, exit_price: float, notes: str | None = None) -> dict[str, Any] | None:
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
        if not row:
            return None

        entry = float(row["entry_price"])
        shares = float(row["shares"])
        pnl_amount = round((exit_price - entry) * shares, 2)
        pnl_pct = round(((exit_price - entry) / entry) * 100.0, 2) if entry > 0 else 0.0

        if pnl_amount > 0.01:
            status = "WIN"
        elif pnl_amount < -0.01:
            status = "LOSS"
        else:
            status = "BREAKEVEN"

        closed_at = datetime.now().strftime("%Y-%m-%d %H:%M")
        updated_notes = row["notes"]
        if notes is not None and notes.strip():
            updated_notes = f"{updated_notes} | Exit: {notes.strip()}" if updated_notes else notes.strip()

        conn.execute(
            """
            UPDATE trades
            SET exit_price = ?, status = ?, pnl_amount = ?, pnl_pct = ?, closed_at = ?, notes = ?
            WHERE id = ?
            """,
            (exit_price, status, pnl_amount, pnl_pct, closed_at, updated_notes, trade_id),
        )
        conn.commit()

    return get_trade(trade_id)


def delete_trade(trade_id: int) -> bool:
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute("DELETE FROM trades WHERE id = ?", (trade_id,))
        conn.commit()
        return cur.rowcount > 0


def get_trade(trade_id: int) -> dict[str, Any] | None:
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
        return dict(row) if row else None


def list_trades() -> list[dict[str, Any]]:
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM trades ORDER BY id DESC LIMIT 100").fetchall()
        return [dict(r) for r in rows]


def get_journal_stats() -> dict[str, Any]:
    init_db()
    trades = list_trades()
    closed = [t for t in trades if t["status"] in ("WIN", "LOSS", "BREAKEVEN")]
    open_trades = [t for t in trades if t["status"] == "OPEN"]
    wins = [t for t in closed if t["status"] == "WIN"]
    losses = [t for t in closed if t["status"] == "LOSS"]

    total_closed = len(closed)
    win_rate = round((len(wins) / total_closed * 100.0), 1) if total_closed > 0 else 0.0
    total_pnl = round(sum(float(t["pnl_amount"] or 0.0) for t in closed), 2)
    avg_win = round(sum(float(t["pnl_amount"] or 0.0) for t in wins) / len(wins), 2) if wins else 0.0
    avg_loss = round(sum(float(t["pnl_amount"] or 0.0) for t in losses) / len(losses), 2) if losses else 0.0
    expectancy = round(total_pnl / total_closed, 2) if total_closed > 0 else 0.0

    # Risk Officer honest feedback
    if total_closed == 0:
        coach_note = "Belum ada rekod Paper Trade lagi. Log trade pertama kau malam ni untuk mula track konsistensi!"
    elif abs(avg_loss) > avg_win and avg_win > 0:
        coach_note = f"AMARAN DISIPLIN: Purata rugi ({avg_loss:+.2f}) lebih besar dari purata untung ({avg_win:+.2f}). Ketatkan Stop Loss & jangan potong untung awal!"
    elif win_rate >= 50 and total_pnl > 0:
        coach_note = f"Padu! Win rate {win_rate}% dengan net P&L {total_pnl:+.2f}. Kekalkan disiplin — jangan overtrade."
    elif total_pnl > 0:
        coach_note = f"Risk-Reward menjadi! Walaupun win rate {win_rate}%, akaun tetap hijau ({total_pnl:+.2f})."
    else:
        coach_note = f"Akaun merah ({total_pnl:+.2f}) — semak balik: kau masuk bawah VWAP atau langgar Stop Loss ke? Review setiap loss!"

    return {
        "total_trades": len(trades),
        "open_count": len(open_trades),
        "closed_count": total_closed,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": win_rate,
        "total_pnl": total_pnl,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "expectancy": expectancy,
        "coach_note": coach_note,
    }
