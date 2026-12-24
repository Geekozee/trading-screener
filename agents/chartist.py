"""
Agent 2: Chartist — Full Technical Analysis & VWAP Pullback Scorer
Computes:
- Intraday VWAP + EMA9 / EMA20 / EMA50
- Momentum: RSI (14), MACD (12, 26, 9) & Histogram
- Volatility & Structure: ATR (14), Support / Resistance, Candlestick Pattern
- 4-Rule VWAP Pullback Setup Grade (A+ / B / WATCH / SKIP)
"""

from __future__ import annotations

from typing import Any
import math
import pandas as pd


def _safe(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def _compute_rsi(series: pd.Series, period: int = 14) -> float:
    if len(series) < period + 1:
        return 50.0
    delta = series.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    last_loss = _safe(avg_loss.iloc[-1], 0.0)
    last_gain = _safe(avg_gain.iloc[-1], 0.0)
    if last_loss == 0:
        return 100.0 if last_gain > 0 else 50.0
    rs = last_gain / last_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 1)


def _compute_macd(series: pd.Series) -> tuple[float, float, float]:
    if len(series) < 26:
        return 0.0, 0.0, 0.0
    ema12 = series.ewm(span=12, adjust=False).mean()
    ema26 = series.ewm(span=26, adjust=False).mean()
    macd_line = ema12 - ema26
    signal_line = macd_line.ewm(span=9, adjust=False).mean()
    hist = macd_line - signal_line
    return (
        round(_safe(macd_line.iloc[-1]), 4),
        round(_safe(signal_line.iloc[-1]), 4),
        round(_safe(hist.iloc[-1]), 4),
    )


def _compute_atr(df: pd.DataFrame, period: int = 14) -> float:
    if len(df) < 2:
        return 0.0
    prev_close = df["Close"].shift(1)
    tr = pd.concat(
        [
            df["High"] - df["Low"],
            (df["High"] - prev_close).abs(),
            (df["Low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = tr.rolling(window=min(period, len(df))).mean()
    return round(_safe(atr.iloc[-1]), 4)


def _detect_candle_pattern(df: pd.DataFrame) -> str:
    if len(df) < 2:
        return "Normal"
    cur = df.iloc[-1]
    prev = df.iloc[-2]
    o, h, l, c = _safe(cur["Open"]), _safe(cur["High"]), _safe(cur["Low"]), _safe(cur["Close"])
    po, pc = _safe(prev["Open"]), _safe(prev["Close"])
    rng = max(h - l, 1e-6)
    body = abs(c - o)
    lower_wick = min(o, c) - l
    upper_wick = h - max(o, c)

    if c > o and pc < po and c >= po and o <= pc and body > abs(pc - po) * 0.9:
        return "Bullish Engulfing (Buyer Kuat)"
    if c < o and pc > po and c <= po and o >= pc and body > abs(pc - po) * 0.9:
        return "Bearish Engulfing (Seller Kuat)"
    if lower_wick >= rng * 0.5 and body <= rng * 0.35:
        return "Hammer / Pin Bar (Buyer Tolak Naik)"
    if upper_wick >= rng * 0.5 and body <= rng * 0.35:
        return "Shooting Star (Seller Tekan Turun)"
    if body <= rng * 0.12:
        return "Doji (Market Keliru / Indecision)"
    if c > o and body >= rng * 0.65:
        return "Marubozu Hijau (Momentum Kuat)"
    if c < o and body >= rng * 0.65:
        return "Marubozu Merah (Tekanan Jual)"
    return "Candle Hijau Stabil" if c >= o else "Candle Merah Pullback"


def analyze_technicals(scout_data: dict[str, Any]) -> dict[str, Any]:
    """Compute intraday VWAP, full TA indicators (RSI, MACD, EMA, ATR, S/R), and VWAP Pullback score."""
    if not scout_data.get("ok"):
        return {
            "grade": "SKIP",
            "setup_name": "Tiada Data",
            "vwap": 0.0,
            "ema9": 0.0,
            "ema20": 0.0,
            "ema50": 0.0,
            "dist_from_vwap_pct": 0.0,
            "is_choppy": False,
            "checklist": [],
            "ta_details": {},
            "chartist_note": scout_data.get("error", "Data tidak tersedia."),
            "candles": [],
        }

    df: pd.DataFrame = scout_data["session_df"].copy()
    full_df: pd.DataFrame = scout_data.get("full_df", df).copy()

    # Intraday VWAP (resets at session open)
    tp = (df["High"] + df["Low"] + df["Close"]) / 3.0
    vol = df["Volume"].fillna(0).clip(lower=0)
    cum_vol = vol.cumsum()
    vwap_series = (tp * vol).cumsum() / cum_vol.replace(0, pd.NA)
    vwap_series = vwap_series.bfill().fillna(df["Close"])
    df["VWAP"] = vwap_series

    # Full-history EMAs, RSI, MACD, ATR for accurate warm-up
    ema9_s = full_df["Close"].ewm(span=9, adjust=False).mean()
    ema20_s = full_df["Close"].ewm(span=20, adjust=False).mean()
    ema50_s = full_df["Close"].ewm(span=50, adjust=False).mean()

    last = df.iloc[-1]
    prev = df.iloc[-2] if len(df) >= 2 else last

    close = _safe(last["Close"])
    open_p = _safe(last["Open"])
    high = _safe(last["High"])
    low = _safe(last["Low"])
    vwap = _safe(last["VWAP"], close)
    ema9 = _safe(ema9_s.iloc[-1], close)
    ema20 = _safe(ema20_s.iloc[-1], close)
    ema50 = _safe(ema50_s.iloc[-1], close)
    last_vol = _safe(last["Volume"])
    prev_vol = _safe(prev["Volume"])

    rsi14 = _compute_rsi(full_df["Close"], 14)
    macd_val, macd_sig, macd_hist = _compute_macd(full_df["Close"])
    atr14 = _compute_atr(full_df, 14)
    atr_pct = round((atr14 / close * 100.0), 2) if close > 0 else 0.0
    pattern = _detect_candle_pattern(df)

    # Support & Resistance levels (recent swing + session HOD/LOD)
    recent_20 = full_df.tail(24)
    support_lvl = round(min(_safe(recent_20["Low"].min(), close), vwap), 4)
    resistance_lvl = round(max(_safe(recent_20["High"].max(), close), scout_data.get("hod", close)), 4)

    dist_vwap_pct = ((close - vwap) / vwap * 100.0) if vwap > 0 else 0.0

    # RSI interpretation
    if rsi14 >= 70:
        rsi_label = "Overbought (>70 — elak FOMO, tunggu rehat)"
    elif rsi14 <= 30:
        rsi_label = "Oversold (<30 — seller terlalu kuat / potensi lantun)"
    elif rsi14 >= 50:
        rsi_label = "Bullish Sihat (50–70 — buyer kawal)"
    else:
        rsi_label = "Lemah (<50 — momentum buyer belum kuat)"

    # MACD interpretation
    if macd_val > macd_sig and macd_hist > 0:
        macd_label = "Bullish (MACD atas Signal)"
    elif macd_val < macd_sig and macd_hist < 0:
        macd_label = "Bearish (MACD bawah Signal)"
    else:
        macd_label = "Neutral / Hampir Crossover"

    # EMA structure interpretation
    if close > ema9 > ema20 > ema50:
        ema_structure = "Strong Uptrend (EMA9 > EMA20 > EMA50)"
    elif close > ema20 and ema9 >= ema20:
        ema_structure = "Uptrend Jangka Pendek (EMA9 > EMA20)"
    elif close < ema9 < ema20:
        ema_structure = "Downtrend (Bawah EMA9 & EMA20)"
    else:
        ema_structure = "Campur / Konsolidasi"

    # Detect VWAP chop
    recent = df.tail(12)
    above_flags = (recent["Close"] > recent["VWAP"]).astype(int).tolist()
    vwap_crosses = sum(
        1 for i in range(1, len(above_flags)) if above_flags[i] != above_flags[i - 1]
    )
    is_choppy = vwap_crosses >= 4

    # Pullback check
    recent4 = df.tail(4)
    touched_vwap_zone = False
    for _, row in recent4.iterrows():
        r_low = _safe(row["Low"])
        r_vwap = _safe(row["VWAP"], close)
        if r_vwap > 0 and ((r_low - r_vwap) / r_vwap * 100.0) <= 0.85:
            touched_vwap_zone = True
            break

    rule1_above_vwap = close > vwap
    rule2_pullback_zone = rule1_above_vwap and (dist_vwap_pct <= 1.4 or touched_vwap_zone)

    is_green = close > open_p
    candle_range = max(high - low, 1e-6)
    lower_wick_ratio = (min(open_p, close) - low) / candle_range
    bounce_candle = is_green or (lower_wick_ratio >= 0.45)
    vol_confirm = last_vol >= prev_vol * 0.9 if prev_vol > 0 else True
    rule3_trigger = bounce_candle and vol_confirm

    rule4_clean_trend = (ema9 >= ema20 * 0.999) and (not is_choppy)

    checklist = [
        {
            "rule": "1. Harga Atas VWAP",
            "passed": rule1_above_vwap,
            "detail": f"{dist_vwap_pct:+.2f}% dari VWAP ({vwap:.2f})",
        },
        {
            "rule": "2. Zon Pullback Cantik",
            "passed": rule2_pullback_zone,
            "detail": "Dekat VWAP (risiko SL nipis)" if rule2_pullback_zone else (
                "Terlalu jauh atas VWAP — tunggu rehat dulu" if rule1_above_vwap else "Bawah VWAP"
            ),
        },
        {
            "rule": "3. Candle Hijau + Volume",
            "passed": rule3_trigger,
            "detail": (
                f"{pattern} & volume sokong"
                if rule3_trigger
                else f"{pattern} — belum confirm buyer / volume lemah"
            ),
        },
        {
            "rule": "4. Trend Bersih (Tak Chop)",
            "passed": rule4_clean_trend,
            "detail": (
                ema_structure
                if rule4_clean_trend
                else (
                    f"Sideway/Chop ({vwap_crosses}x potong VWAP) — bahaya fakeout!"
                    if is_choppy
                    else "Momentum pendek belum cantik (EMA9 < EMA20)"
                )
            ),
        },
    ]

    passed_count = sum(1 for item in checklist if item["passed"])

    if not rule1_above_vwap:
        grade = "SKIP"
        setup_name = "Bawah VWAP (Seller Pegang)"
        note = f"Harga bawah VWAP & RSI {rsi14}. Ikut rule besi kita — JANGAN buy atau tangkap pisau jatuh."
    elif is_choppy:
        grade = "SKIP"
        setup_name = "Market Chop / Sideway"
        note = f"Harga potong VWAP {vwap_crosses}x dalam 12 candle. Tinggi risiko kena sapu SL."
    elif passed_count == 4 and rsi14 < 74:
        grade = "A+"
        setup_name = "VWAP Pullback Bounce"
        note = f"Setup A+! Atas VWAP, pullback kemas, RSI {rsi14}, MACD {macd_label.split()[0]} & {pattern}."
    elif rule1_above_vwap and rule4_clean_trend and not rule2_pullback_zone:
        grade = "B"
        setup_name = "Uptrend — Tunggu Pullback"
        note = f"Trend padu (RSI {rsi14}) tapi harga dah lari {dist_vwap_pct:+.2f}% atas VWAP. Tunggu pullback rapat VWAP."
    elif rule1_above_vwap and passed_count >= 2:
        grade = "WATCH"
        setup_name = "Atas VWAP — Tunggu Confirm"
        note = f"Ada potensi (RSI {rsi14}), tunggu 1 candle 5m hijau tutup mantap + volume naik dulu."
    else:
        grade = "SKIP"
        setup_name = "Setup Lemah"
        note = "Belum cukup syarat teknikal. Fokus saham lain yang lebih bersih."

    chart_df = df.tail(42).copy()
    chart_df["EMA9_BAR"] = full_df["Close"].ewm(span=9, adjust=False).mean().reindex(chart_df.index).ffill().bfill()

    candles = []
    for idx, row in chart_df.iterrows():
        candles.append(
            {
                "t": idx.strftime("%H:%M"),
                "o": round(_safe(row["Open"]), 4),
                "h": round(_safe(row["High"]), 4),
                "l": round(_safe(row["Low"]), 4),
                "c": round(_safe(row["Close"]), 4),
                "v": int(_safe(row["Volume"])),
                "vwap": round(_safe(row["VWAP"]), 4),
                "ema9": round(_safe(row["EMA9_BAR"], _safe(row["Close"])), 4),
            }
        )

    # --- AI Chart Annotations: Supply/Demand Zones, Wick Rejections, Breakouts & Trendline ---
    annotations = _build_chart_annotations(candles, atr14, vwap)

    ta_details = {
        "rsi14": rsi14,
        "rsi_label": rsi_label,
        "macd": macd_val,
        "macd_signal": macd_sig,
        "macd_hist": macd_hist,
        "macd_label": macd_label,
        "ema9": round(ema9, 4),
        "ema20": round(ema20, 4),
        "ema50": round(ema50, 4),
        "ema_structure": ema_structure,
        "atr14": atr14,
        "atr_pct": atr_pct,
        "support": support_lvl,
        "resistance": resistance_lvl,
        "pattern": pattern,
    }

    return {
        "grade": grade,
        "setup_name": setup_name,
        "passed_count": passed_count,
        "vwap": round(vwap, 4),
        "ema9": round(ema9, 4),
        "ema20": round(ema20, 4),
        "ema50": round(ema50, 4),
        "dist_from_vwap_pct": round(dist_vwap_pct, 2),
        "vwap_crosses": vwap_crosses,
        "is_choppy": is_choppy,
        "checklist": checklist,
        "ta_details": ta_details,
        "chartist_note": note,
        "candles": candles,
        "annotations": annotations,
    }


def _build_chart_annotations(candles: list[dict[str, Any]], atr: float, vwap: float) -> dict[str, Any]:
    """Detect Support/Resistance zones, wick rejections, break points (BOS), and active trendline."""
    n = len(candles)
    if n < 6:
        return {"resistance_zone": None, "support_zone": None, "markers": [], "trendline": None, "summary": ""}

    highs = [c["h"] for c in candles]
    lows = [c["l"] for c in candles]
    max_h = max(highs)
    min_l = min(lows)
    band = max(atr * 0.45, (max_h - min_l) * 0.06, 1e-4)

    # Supply / Resistance Zone near swing high
    res_high = round(max_h, 4)
    res_low = round(max(max_h - band, min_l), 4)

    # Demand / Support Zone near recent swing lows (last 20 bars)
    recent_lows = sorted(lows[-min(20, n):])
    sup_anchor = recent_lows[min(1, len(recent_lows) - 1)]
    sup_low = round(sup_anchor, 4)
    sup_high = round(min(sup_anchor + band, max_h), 4)

    markers: list[dict[str, Any]] = []
    # 1. Detect Wick Rejections (shadow rejections at Resistance or Support)
    for i in range(2, n):
        c = candles[i]
        rng = max(c["h"] - c["l"], 1e-6)
        upper_wick = c["h"] - max(c["o"], c["c"])
        lower_wick = min(c["o"], c["c"]) - c["l"]

        if upper_wick >= rng * 0.42 and c["h"] >= res_low:
            markers.append({"idx": i, "type": "REJ_TOP", "price": c["h"], "label": "REJ ↓"})
        elif lower_wick >= rng * 0.42 and (c["l"] <= sup_high or abs(c["l"] - c["vwap"]) <= band):
            markers.append({"idx": i, "type": "REJ_BOT", "price": c["l"], "label": "REJ ↑"})

    # Keep only the 3 most recent rejection markers so chart stays clean
    markers = markers[-3:]

    # 2. Detect Break Point (Break of Structure / Breakout) in the last 12 candles
    for i in range(max(6, n - 12), n):
        prev_high = max(c["h"] for c in candles[max(0, i - 8):i])
        prev_low = min(c["l"] for c in candles[max(0, i - 8):i])
        if candles[i]["c"] > prev_high:
            markers.append({"idx": i, "type": "BOS_UP", "price": candles[i]["h"], "label": "BREAK ↑"})
            break
        if candles[i]["c"] < prev_low:
            markers.append({"idx": i, "type": "BOS_DOWN", "price": candles[i]["l"], "label": "BREAK ↓"})
            break

    # 3. Detect short-term trendline connecting two swing lows (uptrend) or two swing highs (downtrend)
    mid = n // 2
    last_close = candles[-1]["c"]
    trendline = None
    if last_close >= vwap:
        # Connect lowest low in first half to lowest low in second half (Higher Low uptrend line)
        i1 = min(range(0, mid), key=lambda k: candles[k]["l"])
        i2 = min(range(mid, n - 1), key=lambda k: candles[k]["l"]) if n - 1 > mid else n - 1
        if candles[i2]["l"] >= candles[i1]["l"] * 0.999:
            trendline = {
                "x1": i1,
                "y1": candles[i1]["l"],
                "x2": i2,
                "y2": candles[i2]["l"],
                "dir": "UP",
            }
    else:
        # Connect highest high in first half to highest high in second half (Lower High downtrend line)
        i1 = max(range(0, mid), key=lambda k: candles[k]["h"])
        i2 = max(range(mid, n - 1), key=lambda k: candles[k]["h"]) if n - 1 > mid else n - 1
        if candles[i2]["h"] <= candles[i1]["h"] * 1.001:
            trendline = {
                "x1": i1,
                "y1": candles[i1]["h"],
                "x2": i2,
                "y2": candles[i2]["h"],
                "dir": "DOWN",
            }

    rej_top = sum(1 for m in markers if m["type"] == "REJ_TOP")
    rej_bot = sum(1 for m in markers if m["type"] == "REJ_BOT")
    bos = next((m["label"] for m in markers if m["type"].startswith("BOS")), None)
    summary_parts = [f"Res Zone {res_low}–{res_high}", f"Sup Zone {sup_low}–{sup_high}"]
    if rej_top:
        summary_parts.append(f"{rej_top}x Top Rejection")
    if rej_bot:
        summary_parts.append(f"{rej_bot}x Bottom Rejection")
    if bos:
        summary_parts.append(f"Signal: {bos}")

    return {
        "resistance_zone": {"low": res_low, "high": res_high},
        "support_zone": {"low": sup_low, "high": sup_high},
        "markers": markers,
        "trendline": trendline,
        "summary": " • ".join(summary_parts),
    }
