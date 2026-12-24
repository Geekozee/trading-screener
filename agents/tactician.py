"""
Agent 7: Tactician Strategist (Entry, Pull-Out & Decision Agent)
Works paired with Agent 6 (Tactician Pricer):
- Agent 6 Pricer: calculates live momentum, exact predicted prices for 50/100/150 pips & SL
- Agent 7 Strategist: decides BUY/SELL/WAIT, confidence %, entry timing & pull-out discipline
"""

from __future__ import annotations

from typing import Any
from agents.tactician_pricer import _r, calculate_price_targets


def predict_entry_and_pullout(
    scout: dict[str, Any],
    chartist: dict[str, Any],
    fundamental: dict[str, Any],
    sentinel: dict[str, Any],
    risk_plan: dict[str, Any],
    final_grade: str,
    prefix: str = "$",
    market: str = "us_scalp",
) -> dict[str, Any]:
    """Combine Agent 6 (Pricer) + Agent 7 (Strategist) into a unified tactical verdict."""
    if not scout.get("ok"):
        return {
            "direction": "NEUTRAL",
            "pips_mode": market == "forex_trial",
            "action_code": "STAY_OUT",
            "action_label": "NO DATA",
            "confidence_pct": 0,
            "momentum_state": "-",
            "momentum_note": "",
            "entry_zone": "-",
            "entry_trigger": "No data.",
            "hold_window": "-",
            "time_budget": {},
            "tp1": 0.0,
            "tp2": 0.0,
            "tp3": 0.0,
            "hard_sl": 0.0,
            "trail_level": 0.0,
            "pips_summary": "-",
            "tp1_move": "-",
            "tp2_move": "-",
            "tp3_move": "-",
            "sl_move": "-",
            "pullout_signals": [],
            "tactician_note": "No data.",
        }

    is_trial_fx = market == "forex_trial"
    price = float(scout.get("last_price", 0.0))
    rvol = float(scout.get("rvol", 1.0))
    hod = float(scout.get("hod", price))
    lod = float(scout.get("lod", price))
    vwap = float(chartist.get("vwap", price))
    ta = chartist.get("ta_details", {})
    rsi = float(ta.get("rsi14", 50.0))
    macd_hist = float(ta.get("macd_hist", 0.0))
    macd_label = str(ta.get("macd_label", ""))
    ema9 = float(ta.get("ema9", price))
    ema20 = float(ta.get("ema20", price))
    pattern = str(ta.get("pattern", ""))
    dist_vwap = float(chartist.get("dist_from_vwap_pct", 0.0))
    is_choppy = bool(chartist.get("is_choppy", False))
    news_risk = str(sentinel.get("risk_level", "LOW"))
    shariah_status = str(fundamental.get("shariah_status", "REVIEW"))

    # 1. Shariah Block check (Shariah tabs only)
    if not is_trial_fx and (final_grade == "BLOCKED" or shariah_status == "NON-SHARIAH"):
        return {
            "direction": "AVOID",
            "pips_mode": False,
            "action_code": "STAY_OUT",
            "action_label": "BLOCKED",
            "confidence_pct": 0,
            "momentum_state": "-",
            "momentum_note": "",
            "entry_zone": "BLOCKED",
            "entry_trigger": "Failed Shariah check.",
            "hold_window": "-",
            "time_budget": {},
            "tp1": 0.0,
            "tp2": 0.0,
            "tp3": 0.0,
            "hard_sl": 0.0,
            "trail_level": 0.0,
            "pips_summary": "BLOCKED",
            "tp1_move": "-",
            "tp2_move": "-",
            "tp3_move": "-",
            "sl_move": "-",
            "pullout_signals": ["Non-Shariah — skip."],
            "tactician_note": "Shariah guardrail active.",
        }

    # 2. Compute Dual BUY % vs SELL % Probability FIRST (always sums to 100%, 12%–88%)
    bull_score = 50.0
    bull_score += 14.0 if price > vwap else -14.0
    bull_score += 10.0 if ema9 > ema20 else (-10.0 if ema9 < ema20 else 0.0)
    if rsi >= 55:
        bull_score += min(10.0, (rsi - 50.0) * 0.45)
    elif rsi <= 45:
        bull_score -= min(10.0, (50.0 - rsi) * 0.45)
    if rsi >= 74:
        bull_score -= 14.0  # overbought pullback pressure favors SELL
    elif rsi <= 26:
        bull_score += 14.0  # oversold bounce pressure favors BUY

    if "Bullish" in macd_label and macd_hist > 0:
        bull_score += 9.0
    elif "Bearish" in macd_label and macd_hist < 0:
        bull_score -= 9.0

    if "Shooting Star" in pattern or "Bearish" in pattern:
        bull_score -= 8.0
    elif "Hammer" in pattern or "Bullish" in pattern:
        bull_score += 8.0

    if is_choppy:
        bull_score = 50.0 + (bull_score - 50.0) * 0.45

    buy_prob = max(12, min(88, int(round(bull_score))))
    sell_prob = 100 - buy_prob

    # 3. Definitive 7-Agent Verdict STRICTLY follows whichever side wins (>=55%) — NEVER prints "BUY 30%"!
    if is_choppy or (46 <= buy_prob <= 54):
        direction = "WAIT"
        pricer_dir = "BUY" if buy_prob >= 50 else "SELL"
    elif buy_prob >= 55:
        direction = "BUY"
        pricer_dir = "BUY"
    else:
        direction = "SELL" if is_trial_fx else "AVOID"
        pricer_dir = "SELL"

    confidence_pct = buy_prob if pricer_dir == "BUY" else sell_prob

    # 4. Delegate Exact Price + Pips + Momentum math to Agent 6 (Tactician Pricer)
    priced = calculate_price_targets(
        scout=scout,
        chartist=chartist,
        risk_plan=risk_plan,
        direction=pricer_dir,
        prefix=prefix,
        market=market,
    )

    momentum_state = priced["momentum_state"]
    pips_mode = priced["pips_mode"]
    recent_5m_range = priced["recent_5m_range"]
    recent_pips_per_5m = priced["recent_pips_per_5m"]
    time_budget = priced["time_budget"]

    # 5. Strategist Entry & Pull-Out Verdict (tight 5-10 min window)
    is_overbought = (direction == "BUY") and (rsi >= 72.0 or dist_vwap >= 2.2 or "Shooting Star" in pattern)
    is_oversold = (direction == "SELL") and (rsi <= 28.0 or dist_vwap <= -2.2 or "Hammer" in pattern)

    if is_choppy or direction == "WAIT":
        action_code = "STAY_OUT"
        action_label = "SIDEWAYS • WAIT"
        entry_zone = f"Wait break > {prefix}{_r(hod)} or < {prefix}{_r(lod)}"
        entry_trigger = "50/50 sideways — wait clear direction."
        note = "Avoid fakeouts until BUY or SELL takes ≥55%."
    elif direction == "AVOID":
        action_code = "STAY_OUT"
        action_label = "BELOW VWAP • SKIP"
        entry_zone = f"Wait > {prefix}{_r(vwap)}"
        entry_trigger = "Below VWAP — no spot entry."
        note = "Sellers in control."
    elif is_overbought or is_oversold:
        action_code = "PULL_OUT"
        action_label = f"PULL OUT / TP ({direction})"
        entry_zone = f"Wait pullback to {prefix}{_r(ema9)}"
        entry_trigger = f"Stretched RSI {rsi} — lock profit."
        note = "Take profit or trail EMA9."
    elif direction == "BUY":
        if pips_mode:
            dip_lo = max(5, min(15, int(round(recent_pips_per_5m * 0.35))))
            dip_hi = max(12, min(25, int(round(recent_pips_per_5m * 0.7))))
            if final_grade == "A+" or (confidence_pct >= 72 and rvol >= 1.0):
                action_code = "ENTER_NOW"
                action_label = "BUY NOW"
                entry_zone = f"Market / -{dip_lo}p dip (1–5m)"
                entry_trigger = "BUY active now at market."
                note = f"TP1 {prefix}{priced['tp1']} (+50p) • TP2 {prefix}{priced['tp2']} (+100p)."
            else:
                action_code = "WAIT_PULLBACK"
                action_label = "BUY • WAIT DIP"
                entry_zone = f"-{dip_lo} to -{dip_hi}p dip (5–10m)"
                entry_trigger = "Wait 5–10m dip + green candle."
                note = "Close to live market price."
        else:
            tight_lo = _r(max(price - recent_5m_range * 0.7, price * 0.995))
            tight_hi = _r(min(price + recent_5m_range * 0.25, price * 1.002))
            if final_grade == "A+" or (confidence_pct >= 72 and rvol >= 1.0):
                action_code = "ENTER_NOW"
                action_label = "BUY NOW"
                entry_zone = f"{prefix}{tight_lo}–{prefix}{tight_hi} (1–5m)"
                entry_trigger = "BUY active above VWAP."
                note = f"Target +{priced['tp1_move']}."
            else:
                action_code = "WAIT_PULLBACK"
                action_label = "BUY • WAIT DIP"
                entry_zone = f"{prefix}{tight_lo}–{prefix}{_r(price)} (5–10m)"
                entry_trigger = "Wait green bounce candle."
                note = "Tight 5–10m pullback zone."
    else:  # SELL on forex_trial
        dip_lo = max(5, min(15, int(round(recent_pips_per_5m * 0.35))))
        dip_hi = max(12, min(25, int(round(recent_pips_per_5m * 0.7))))
        if confidence_pct >= 68 and rvol >= 0.9:
            action_code = "ENTER_NOW"
            action_label = "SELL NOW"
            entry_zone = f"Market / +{dip_lo}p bounce (1–5m)"
            entry_trigger = "SELL active now at market."
            note = f"TP1 {prefix}{priced['tp1']} (+50p) • TP2 {prefix}{priced['tp2']} (+100p)."
        else:
            action_code = "WAIT_PULLBACK"
            action_label = "SELL • WAIT RETEST"
            entry_zone = f"+{dip_lo} to +{dip_hi}p bounce (5–10m)"
            entry_trigger = "Wait 5–10m retest + red candle."
            note = "Close to live market price."

    pullout_signals = [
        f"TP1 {prefix}{priced['tp1']} ({priced['tp1_move']} • {time_budget['tp1_eta']}): Lock 50% & move SL to Entry (BE).",
        f"TP2 {prefix}{priced['tp2']} ({priced['tp2_move']} • {time_budget['tp2_eta']}): Main profit exit.",
        f"TP3 {prefix}{priced['tp3']} ({priced['tp3_move']} • {time_budget['tp3_eta']}): Runner exit.",
        f"SL {prefix}{priced['hard_sl']} ({priced['sl_move']} • {time_budget['sl_time_stop']}): Cut immediately.",
    ]

    return {
        "direction": direction,
        "buy_prob": buy_prob,
        "sell_prob": sell_prob,
        "pips_mode": pips_mode,
        "action_code": action_code,
        "action_label": action_label,
        "confidence_pct": confidence_pct,
        "momentum_state": momentum_state,
        "momentum_note": priced["momentum_note"],
        "entry_zone": entry_zone,
        "entry_trigger": entry_trigger,
        "hold_window": priced["hold_window"],
        "time_budget": time_budget,
        "tp1": priced["tp1"],
        "tp2": priced["tp2"],
        "tp3": priced["tp3"],
        "hard_sl": priced["hard_sl"],
        "trail_level": priced["trail_level"],
        "pips_summary": priced["pips_summary"],
        "tp1_move": priced["tp1_move"],
        "tp2_move": priced["tp2_move"],
        "tp3_move": priced["tp3_move"],
        "sl_move": priced["sl_move"],
        "pullout_signals": pullout_signals,
        "tactician_note": note,
    }
