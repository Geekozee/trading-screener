"""
Agent 6: Tactician Pricer (Price & Pips Calculator)
Dedicated specialist that reads live market price & 5m candle momentum,
computes exact predicted prices for SL, TP1 (+50p), TP2 (+100p), TP3 (+150p),
and calculates honest momentum-based ETAs so traders never do manual math.
"""

from __future__ import annotations

from typing import Any


def _r(val: float) -> float:
    if val >= 100:
        return round(val, 2)
    if val >= 1:
        return round(val, 3)
    return round(val, 4)


def pip_spec(symbol: str, market: str) -> tuple[float, str]:
    """Return (pip_size, unit_label) for accurate pip/point calculation."""
    s = symbol.upper()
    if s in ("GC=F", "XAUUSD", "XAUUSD=X"):
        return 0.1, "pips"  # Standard MT5 Gold: $0.10 = 1 pip ($5.00 = 50 pips)
    if s in ("SI=F", "XAGUSD"):
        return 0.01, "pips"
    if "JPY" in s:
        return 0.01, "pips"
    if s.endswith("=X") or market == "forex_trial":
        return 0.0001, "pips"
    return 0.0, "pts"


def fmt_move(diff: float, price: float, pip_size: float, unit: str, prefix: str) -> str:
    abs_diff = abs(diff)
    pct = (abs_diff / price * 100.0) if price > 0 else 0.0
    if pip_size > 0:
        pips = round(abs_diff / pip_size, 1)
        return f"{pips:g} {unit} ({pct:.2f}%)"
    return f"{prefix}{_r(abs_diff)} ({pct:.2f}%)"


def calculate_price_targets(
    scout: dict[str, Any],
    chartist: dict[str, Any],
    risk_plan: dict[str, Any],
    direction: str,
    prefix: str = "$",
    market: str = "us_scalp",
) -> dict[str, Any]:
    """Calculate exact predicted prices for SL, TP1, TP2, TP3 + live momentum & ETA."""
    symbol = str(scout.get("symbol", ""))
    is_trial_fx = market == "forex_trial"
    pip_size, unit = pip_spec(symbol, market)

    price = float(scout.get("last_price", 0.0))
    rvol = float(scout.get("rvol", 1.0))
    hod = float(scout.get("hod", price))
    vwap = float(chartist.get("vwap", price))
    ta = chartist.get("ta_details", {})
    ema9 = float(ta.get("ema9", price))
    atr = max(float(ta.get("atr14", price * 0.002)), price * 0.0005)

    # 1. Measure real recent 5m momentum (last 5 candles range + volume pulse)
    candles = chartist.get("candles") or []
    recent5 = candles[-5:] if len(candles) >= 5 else candles
    recent_ranges = [max(float(c["h"]) - float(c["l"]), 0.0) for c in recent5]
    recent_5m_range = (sum(recent_ranges) / len(recent_ranges)) if recent_ranges else atr
    recent_5m_range = max(recent_5m_range, price * 0.0003)

    recent_vols = [float(c.get("v", 0)) for c in candles[-3:]] if candles else []
    earlier_vols = [float(c.get("v", 0)) for c in candles[-15:-3]] if len(candles) > 3 else recent_vols
    avg_recent_v = (sum(recent_vols) / len(recent_vols)) if recent_vols else 0.0
    avg_earlier_v = (sum(earlier_vols) / len(earlier_vols)) if earlier_vols else max(avg_recent_v, 1.0)
    vol_pulse = round(avg_recent_v / avg_earlier_v, 2) if avg_earlier_v > 0 else 1.0

    if rvol >= 1.5 and vol_pulse >= 1.1 and recent_5m_range >= atr * 0.9:
        momentum_state = "STRONG"
        momentum_note = f"Strong (RVOL {rvol}x, 5m avg {fmt_move(recent_5m_range, price, pip_size, unit, prefix)})"
    elif rvol >= 1.0 and vol_pulse >= 0.75 and recent_5m_range >= atr * 0.65:
        momentum_state = "MODERATE"
        momentum_note = f"Moderate (RVOL {rvol}x, 5m avg {fmt_move(recent_5m_range, price, pip_size, unit, prefix)})"
    else:
        momentum_state = "WEAK / SLOW"
        momentum_note = f"Slow (RVOL {rvol}x, vol {vol_pulse}x, 5m avg {fmt_move(recent_5m_range, price, pip_size, unit, prefix)})"

    recent_pips_per_5m = max((recent_5m_range / pip_size) if pip_size > 0 else 15.0, 5.0)

    # 2. Exact predicted price targets + pips
    if is_trial_fx:
        pips_mode = True
        sl_pips = 40 if momentum_state == "WEAK / SLOW" else 50
        tp1_pips, tp2_pips, tp3_pips = 50, 100, 150
        scalp_risk = sl_pips * pip_size if pip_size > 0 else price * 0.0015

        sign = -1.0 if direction == "SELL" else 1.0
        hard_sl = _r(price - sign * scalp_risk)
        tp1 = _r(price + sign * tp1_pips * pip_size)
        tp2 = _r(price + sign * tp2_pips * pip_size)
        tp3 = _r(price + sign * tp3_pips * pip_size)
        trail_level = _r(min(ema9, vwap) if direction == "SELL" else max(ema9, vwap))

        tp1_move = f"+{tp1_pips} pips"
        tp2_move = f"+{tp2_pips} pips"
        tp3_move = f"+{tp3_pips} pips"
        sl_move = f"-{sl_pips} pips"
        pips_summary = f"TP1 {prefix}{tp1} (+{tp1_pips}p) | TP2 {prefix}{tp2} (+{tp2_pips}p) | TP3 {prefix}{tp3} (+{tp3_pips}p) | SL {prefix}{hard_sl} (-{sl_pips}p)"

        eff_pips_5m = recent_pips_per_5m * (0.65 if momentum_state == "STRONG" else (0.5 if momentum_state == "MODERATE" else 0.35))
        tp1_bars = max(1, round(tp1_pips / eff_pips_5m))
        tp2_bars = max(tp1_bars + 1, round(tp2_pips / eff_pips_5m))
        tp3_bars = max(tp2_bars + 1, round(tp3_pips / eff_pips_5m))
    else:
        pips_mode = False
        hard_sl = float(risk_plan.get("stop_loss", price * 0.99)) if risk_plan.get("valid") else _r(price * 0.99)
        scalp_risk = max(price - hard_sl, price * 0.004)
        tp1_mult = 1.0 if momentum_state == "WEAK / SLOW" else 1.2
        raw_tp1 = _r(price + scalp_risk * tp1_mult)
        tp1 = _r(hod) if (hod > price and raw_tp1 > hod and (hod - price) >= scalp_risk * 0.6 and momentum_state != "STRONG") else raw_tp1
        tp2 = float(risk_plan.get("take_profit", price + scalp_risk * 2.0)) if risk_plan.get("valid") else _r(price + scalp_risk * 2.0)
        tp3 = _r(price + scalp_risk * 3.0)
        trail_level = _r(max(ema9, vwap))

        tp1_move = fmt_move(tp1 - price, price, pip_size, unit, prefix)
        tp2_move = fmt_move(tp2 - price, price, pip_size, unit, prefix)
        tp3_move = fmt_move(tp3 - price, price, pip_size, unit, prefix)
        sl_move = fmt_move(hard_sl - price, price, pip_size, unit, prefix)
        pips_summary = f"TP1 {prefix}{tp1} (+{tp1_move}) | TP2 {prefix}{tp2} (+{tp2_move})"

        eff_5m_speed = max(recent_5m_range * (0.65 if momentum_state == "STRONG" else (0.5 if momentum_state == "MODERATE" else 0.35)), price * 0.00015)
        tp1_bars = max(1, round(abs(tp1 - price) / eff_5m_speed))
        tp2_bars = max(tp1_bars + 1, round(abs(tp2 - price) / eff_5m_speed))
        tp3_bars = max(tp2_bars + 1, round(abs(tp3 - price) / eff_5m_speed))

    tp1_min_lo, tp1_min_hi = max(5, tp1_bars * 5), max(10, int(tp1_bars * 8))
    tp2_min_lo, tp2_min_hi = max(tp1_min_lo + 5, tp2_bars * 5), max(tp1_min_hi + 10, int(tp2_bars * 8))
    tp3_min_lo, tp3_min_hi = max(tp2_min_lo + 10, tp3_bars * 5), max(tp2_min_hi + 15, int(tp3_bars * 9))

    return {
        "pips_mode": pips_mode,
        "pip_size": pip_size,
        "unit": unit,
        "momentum_state": momentum_state,
        "momentum_note": momentum_note,
        "recent_5m_range": recent_5m_range,
        "recent_pips_per_5m": recent_pips_per_5m,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "hard_sl": hard_sl,
        "trail_level": trail_level,
        "tp1_move": tp1_move,
        "tp2_move": tp2_move,
        "tp3_move": tp3_move,
        "sl_move": sl_move,
        "pips_summary": pips_summary,
        "hold_window": f"{tp1_min_lo}–{tp2_min_lo} min ({momentum_state})",
        "time_budget": {
            "entry_wait": "1–5 min" if momentum_state == "STRONG" else "5–10 min",
            "tp1_eta": f"{tp1_min_lo}–{tp1_min_hi} min",
            "tp2_eta": f"{tp2_min_lo}–{tp2_min_hi} min",
            "tp3_eta": f"{tp3_min_lo}–{tp3_min_hi} min",
            "sl_time_stop": "Instant SL • 15m flat",
        },
    }
