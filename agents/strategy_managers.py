"""
Strategy Managers — 4 specialist AI managers, one per trading approach.

Each manager looks at the SAME asset on its OWN timeframe and gives its OWN verdict,
entry / SL / TP plan, hold window and risk size:

  1. Scalp Manager     — 5m   — in & out within minutes  (risk 0.5%)
  2. Day Trade Manager — 1h   — same-session, flat by close (risk 1.0%)
  3. Swing Manager     — 1D   — hold days to weeks        (risk 1.5%)
  4. Position Manager  — 1D/1W — hold months, trend investing (risk 2.0%)

A small "Council" then compares the four verdicts (alignment + best-fit style).
Educational / paper-trading only — not financial advice.
"""

from __future__ import annotations

import math
import time
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf


# ----------------------------------------------------------------------------
# Data cache (daily 6h, hourly 5m) — keeps repeated scans / live refresh fast
# ----------------------------------------------------------------------------
_CACHE: dict[tuple[str, str], tuple[float, pd.DataFrame | None]] = {}
_TTL = {"1d": 6 * 3600, "1h": 300}


def _history(symbol: str, kind: str) -> pd.DataFrame | None:
    key = (symbol, kind)
    now = time.time()
    hit = _CACHE.get(key)
    if hit and now - hit[0] < _TTL[kind]:
        return hit[1]
    try:
        if kind == "1d":
            df = yf.Ticker(symbol).history(period="2y", interval="1d", auto_adjust=True)
        else:
            df = yf.Ticker(symbol).history(period="60d", interval="1h", auto_adjust=True)
        if df is not None and not df.empty:
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            df = df.dropna(subset=["Open", "High", "Low", "Close"]).copy()
        else:
            df = None
    except Exception:
        df = None
    _CACHE[key] = (now, df)
    return df


# ----------------------------------------------------------------------------
# Indicators
# ----------------------------------------------------------------------------
def _f(x: Any, default: float = 0.0) -> float:
    try:
        v = float(x)
        return default if (math.isnan(v) or math.isinf(v)) else v
    except Exception:
        return default


def _ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def _rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(50)


def _atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def _macd_hist(s: pd.Series) -> pd.Series:
    macd = _ema(s, 12) - _ema(s, 26)
    return macd - _ema(macd, 9)


# ----------------------------------------------------------------------------
# Generic scoring engine
# ----------------------------------------------------------------------------
def _chk(label: str, score: float, detail: str, w: float = 1.0) -> dict[str, Any]:
    score = max(-1.0, min(1.0, score))
    mark = "pass" if score > 0.25 else ("fail" if score < -0.25 else "neutral")
    return {"label": label, "score": round(score, 2), "mark": mark, "detail": detail, "w": w}


def _bias(checks: list[dict[str, Any]]) -> float:
    tw = sum(c["w"] for c in checks) or 1.0
    return sum(c["w"] * c["score"] for c in checks) / tw * 100.0


def _fmt(v: float) -> float:
    if v >= 100:
        return round(v, 2)
    if v >= 1:
        return round(v, 3)
    return round(v, 5)


STYLES: dict[str, dict[str, Any]] = {
    "scalp": {"name": "Scalp Manager", "icon": "⚡", "tf": "5m", "hold": "5–30 minit", "risk_pct": 0.5, "tp": (1.5, 2.5)},
    "day": {"name": "Day Trade Manager", "icon": "☀️", "tf": "1h", "hold": "1–6 jam • tutup sebelum session habis", "risk_pct": 1.0, "tp": (1.5, 3.0)},
    "swing": {"name": "Swing Manager", "icon": "🌊", "tf": "1D", "hold": "3–15 hari", "risk_pct": 1.5, "tp": (2.0, 3.5)},
    "position": {"name": "Position Manager", "icon": "🏔️", "tf": "1D / 1W", "hold": "2–12 bulan", "risk_pct": 2.0, "tp": (2.0, 4.0)},
}


def _finish(
    key: str,
    checks: list[dict[str, Any]],
    quality: list[tuple[float, str]],
    price: float,
    sl_dist: float,
    market: str,
    budget: float,
    blocked: bool,
    review_cap: bool,
    headline_hint: str = "",
) -> dict[str, Any]:
    st = STYLES[key]
    bias = _bias(checks)
    notes: list[str] = []
    for mult, why in quality:
        if mult < 1.0:
            bias *= mult
            notes.append(why)
    bias = round(bias, 1)
    is_fx = market == "forex_trial"

    if blocked:
        stance = "BLOCKED"
    elif bias >= 35:
        stance = "BUY"
    elif bias <= -35:
        stance = "SELL" if is_fx else "AVOID"
    else:
        stance = "WAIT"
    if review_cap and stance == "BUY":
        stance = "WAIT"
        notes.append("Status Syariah belum PASS — sahkan dulu sebelum hold lama.")

    conf = 0 if stance == "BLOCKED" else int(min(95, abs(bias)))
    out: dict[str, Any] = {
        "key": key,
        "name": st["name"],
        "icon": st["icon"],
        "timeframe": st["tf"],
        "hold": st["hold"],
        "stance": stance,
        "bias": bias,
        "confidence": conf,
        "checks": checks,
        "notes": notes,
        "plan": None,
        "trigger": "",
    }

    if stance in ("BUY", "SELL") and sl_dist > 0 and price > 0:
        d = 1 if stance == "BUY" else -1
        t1, t2 = st["tp"]
        sl = price - d * sl_dist
        tp1 = price + d * sl_dist * t1
        tp2 = price + d * sl_dist * t2
        risk_amt = budget * st["risk_pct"] / 100.0
        plan: dict[str, Any] = {
            "side": stance,
            "entry": _fmt(price),
            "sl": _fmt(max(sl, 0.0)),
            "tp1": _fmt(tp1),
            "tp2": _fmt(tp2),
            "sl_pct": round(sl_dist / price * 100, 2),
            "tp1_pct": round(sl_dist * t1 / price * 100, 2),
            "tp2_pct": round(sl_dist * t2 / price * 100, 2),
            "rr1": t1,
            "rr2": t2,
            "risk_pct": st["risk_pct"],
            "risk_amt": round(risk_amt, 2),
            "shares": None,
        }
        if not is_fx:
            shares = risk_amt / sl_dist
            shares = min(shares, budget / price)  # never more than cash budget (spot only)
            plan["shares"] = round(shares, 4) if price < 1000 and shares < 100 else int(shares)
            plan["position_cost"] = round(shares * price, 2)
        out["plan"] = plan
    elif stance in ("WAIT", "AVOID"):
        weakest = sorted((c for c in checks if c["score"] < 0.25), key=lambda c: -c["w"] * (0.25 - c["score"]))
        if weakest:
            out["trigger"] = f"Tunggu: {weakest[0]['label']} jadi hijau ({weakest[0]['detail']})."
        else:
            out["trigger"] = "Tunggu confirmation candle baru."

    verdict = {
        "BUY": f"BUY — setup {st['name'].split()[0].lower()} sejajar ({conf}%).",
        "SELL": f"SELL (trial) — tekanan jual jelas ({conf}%).",
        "AVOID": "AVOID — trend lawan arah beli (spot long sahaja).",
        "WAIT": "WAIT — belum ada edge jelas, jangan paksa entry.",
        "BLOCKED": "BLOCKED — Non-Syariah, jangan trade.",
    }[stance]
    out["headline"] = verdict + (f" {headline_hint}" if headline_hint and stance in ("BUY", "SELL") else "")
    return out


def _no_data(key: str, why: str) -> dict[str, Any]:
    st = STYLES[key]
    return {
        "key": key, "name": st["name"], "icon": st["icon"], "timeframe": st["tf"], "hold": st["hold"],
        "stance": "NO DATA", "bias": 0.0, "confidence": 0, "checks": [], "notes": [why],
        "plan": None, "trigger": "", "headline": f"NO DATA — {why}",
    }


# ----------------------------------------------------------------------------
# 1. Scalp Manager (5m)
# ----------------------------------------------------------------------------
def _scalp(price: float, scout: dict, chart: dict, news: dict, market: str, budget: float, blocked: bool) -> dict:
    ta = chart.get("ta_details", {}) or {}
    vwap = _f(chart.get("vwap"))
    ema9, ema20 = _f(ta.get("ema9")), _f(ta.get("ema20"))
    rsi = _f(ta.get("rsi14"), 50)
    hist = _f(ta.get("macd_hist"))
    atr = _f(ta.get("atr14"))
    rvol = _f(scout.get("rvol"), 1.0)
    if price <= 0 or atr <= 0 or vwap <= 0:
        return _no_data("scalp", "data 5m tak cukup.")

    dist = (price - vwap) / vwap * 100
    if 0 < dist <= 1.5:
        s_vwap = 1.0
    elif dist > 1.5:
        s_vwap = 0.3
    elif -1.5 <= dist < 0:
        s_vwap = -1.0 if market == "forex_trial" else -0.8
    else:
        s_vwap = -1.0
    s_ema = 1.0 if (ema9 > ema20 and price > ema9) else (-1.0 if (ema9 < ema20 and price < ema9) else 0.0)
    if 52 <= rsi <= 70:
        s_rsi = 1.0
    elif rsi > 75:
        s_rsi = -0.4
    elif rsi < 48:
        s_rsi = -1.0
    else:
        s_rsi = 0.0
    s_macd = 1.0 if hist > 0 else -1.0

    checks = [
        _chk("Harga vs VWAP", s_vwap, f"{dist:+.2f}% dari VWAP", 2.0),
        _chk("EMA9 > EMA20", s_ema, "momentum pendek " + ("naik" if s_ema > 0 else "turun" if s_ema < 0 else "campur"), 2.0),
        _chk("RSI 5m 52–70", s_rsi, f"RSI {rsi:.0f}", 1.0),
        _chk("MACD histogram", s_macd, "bullish" if hist > 0 else "bearish", 1.5),
    ]
    quality: list[tuple[float, str]] = []
    if rvol < 0.8:
        quality.append((0.6, f"Volume nipis (RVOL {rvol}x) — risiko slippage, scalp kurang selamat."))
    atr_pct = atr / price * 100
    if atr_pct < 0.12:
        quality.append((0.7, f"Range 5m terlalu kecil (ATR {atr_pct:.2f}%) — fee boleh telan untung."))
    if (news or {}).get("risk_level") == "HIGH":
        quality.append((0.7, "News berisiko tinggi — spike boleh sapu SL scalp."))

    return _finish("scalp", checks, quality, price, atr * 1.0, market, budget, blocked, False,
                   f"RVOL {rvol}x • SL 1×ATR(5m).")


# ----------------------------------------------------------------------------
# 2. Day Trade Manager (1h)
# ----------------------------------------------------------------------------
def _day(symbol: str, price: float, scout: dict, daily: pd.DataFrame | None, hourly: pd.DataFrame | None,
         news: dict, market: str, budget: float, blocked: bool) -> dict:
    if hourly is None or len(hourly) < 60 or price <= 0:
        return _no_data("day", "data 1h tak cukup.")
    c = hourly["Close"]
    e20, e50 = _ema(c, 20), _ema(c, 50)
    rsi = _f(_rsi(c).iloc[-1], 50)
    mh = _macd_hist(c)
    mh_now, mh_prev = _f(mh.iloc[-1]), _f(mh.iloc[-2])
    atr_h = _f(_atr(hourly).iloc[-1])
    if atr_h <= 0:
        return _no_data("day", "ATR 1h tak sah.")

    p20, p50 = _f(e20.iloc[-1]), _f(e50.iloc[-1])
    if price > p20 > p50:
        s_trend = 1.0
    elif price < p20 < p50:
        s_trend = -1.0
    elif price > p50:
        s_trend = 0.3
    else:
        s_trend = -0.4
    s_ema = 1.0 if p20 > p50 else -1.0
    if 50 <= rsi <= 68:
        s_rsi = 1.0
    elif rsi > 72:
        s_rsi = -0.4
    elif rsi < 42:
        s_rsi = -1.0
    else:
        s_rsi = -0.2
    if mh_now > 0 and mh_now >= mh_prev:
        s_macd = 1.0
    elif mh_now < 0 and mh_now <= mh_prev:
        s_macd = -1.0
    else:
        s_macd = 0.3 if mh_now > 0 else -0.3
    prev_close = _f(scout.get("prev_close"))
    sess_open = _f(scout.get("session_open"))
    if prev_close > 0 and sess_open > 0:
        s_gap = 1.0 if (price > prev_close and price > sess_open) else (-1.0 if (price < prev_close and price < sess_open) else 0.0)
        gap_detail = f"vs close semalam {((price / prev_close) - 1) * 100:+.2f}%"
    else:
        s_gap, gap_detail = 0.0, "tiada rujukan"

    checks = [
        _chk("Atas EMA20 & EMA50 (1h)", s_trend, f"EMA20 {p20:.4g} • EMA50 {p50:.4g}", 2.5),
        _chk("EMA20 > EMA50", s_ema, "trend jam " + ("naik" if s_ema > 0 else "turun"), 1.0),
        _chk("RSI 1h 50–68", s_rsi, f"RSI {rsi:.0f}", 1.0),
        _chk("MACD 1h makin kuat", s_macd, "hist " + ("naik" if mh_now >= mh_prev else "turun"), 1.5),
        _chk("Atas close semalam & open", s_gap, gap_detail, 1.0),
    ]

    quality: list[tuple[float, str]] = []
    if daily is not None and len(daily) > 20:
        atr_d = _f(_atr(daily).iloc[-1])
        today_rng = _f(scout.get("hod")) - _f(scout.get("lod"))
        if atr_d > 0 and today_rng / atr_d > 1.2:
            quality.append((0.6, f"Range hari ni dah {today_rng / atr_d:.1f}× ATR harian — tenaga intraday hampir habis."))
    if (news or {}).get("risk_level") == "HIGH":
        quality.append((0.75, "News berisiko tinggi — kecilkan saiz."))

    return _finish("day", checks, quality, price, atr_h * 1.5, market, budget, blocked, False,
                   "SL 1.5×ATR(1h).")


# ----------------------------------------------------------------------------
# 3. Swing Manager (1D)
# ----------------------------------------------------------------------------
def _swing(price: float, daily: pd.DataFrame | None, news: dict, market: str, budget: float, blocked: bool) -> dict:
    if daily is None or len(daily) < 60 or price <= 0:
        return _no_data("swing", "data harian tak cukup.")
    c = daily["Close"]
    e20, e50 = _ema(c, 20), _ema(c, 50)
    p20, p50 = _f(e20.iloc[-1]), _f(e50.iloc[-1])
    atr = _f(_atr(daily).iloc[-1])
    if atr <= 0:
        return _no_data("swing", "ATR harian tak sah.")
    rsi = _f(_rsi(c).iloc[-1], 50)
    mh = _macd_hist(c)
    mh_now, mh_prev = _f(mh.iloc[-1]), _f(mh.iloc[-2])

    if price > p20 > p50:
        trend = 1.0
    elif price < p20 < p50:
        trend = -1.0
    elif price > p50:
        trend = 0.3
    else:
        trend = -0.4

    z = (price - p20) / atr
    if trend > 0:
        s_pb = 1.0 if z <= 1.2 else (0.3 if z <= 2.5 else -0.5)
        pb_detail = f"{z:+.1f} ATR dari EMA20" + (" — zon beli dip" if z <= 1.2 else " — dah extended")
    elif trend < 0:
        s_pb = -1.0
        pb_detail = f"{z:+.1f} ATR dari EMA20 (bawah trend)"
    else:
        s_pb, pb_detail = 0.0, f"{z:+.1f} ATR dari EMA20"

    if 45 <= rsi <= 65:
        s_rsi = 1.0
    elif 65 < rsi <= 72:
        s_rsi = 0.3
    elif rsi > 72:
        s_rsi = -0.6
    elif rsi < 40:
        s_rsi = -1.0
    else:
        s_rsi = -0.3

    s_macd = 1.0 if (mh_now > 0 and mh_now >= mh_prev) else (-1.0 if (mh_now < 0 and mh_now <= mh_prev) else (0.3 if mh_now > 0 else -0.3))

    hi20 = _f(daily["High"].iloc[-21:-1].max())
    lo20 = _f(daily["Low"].iloc[-21:-1].min())
    vol = daily["Volume"]
    vol_ratio = _f(vol.iloc[-3:].mean() / vol.iloc[-21:-1].mean(), 1.0) if _f(vol.iloc[-21:-1].mean()) > 0 else 1.0
    if hi20 > 0 and price >= hi20 * 0.98:
        s_brk = 1.0 if (vol_ratio >= 1.1 or _f(vol.iloc[-1]) == 0) else 0.4
        brk_detail = f"dekat/atas high 20 hari ({hi20:.4g})"
    elif lo20 > 0 and price <= lo20 * 1.02:
        s_brk = -1.0
        brk_detail = f"dekat/bawah low 20 hari ({lo20:.4g})"
    else:
        s_brk, brk_detail = 0.0, f"dalam range {lo20:.4g}–{hi20:.4g}"

    checks = [
        _chk("Trend: Harga > EMA20 > EMA50", trend, f"EMA20 {p20:.4g} • EMA50 {p50:.4g}", 2.5),
        _chk("Timing pullback", s_pb, pb_detail, 1.5),
        _chk("RSI harian 45–65", s_rsi, f"RSI {rsi:.0f}", 1.0),
        _chk("MACD harian", s_macd, "hist " + ("naik" if mh_now >= mh_prev else "turun"), 1.5),
        _chk("Breakout 20 hari", s_brk, brk_detail, 1.5),
    ]
    quality: list[tuple[float, str]] = []
    if (news or {}).get("risk_level") == "HIGH":
        quality.append((0.85, "News berisiko tinggi — gap risk bila hold overnight."))

    low10 = _f(daily["Low"].iloc[-10:].min())
    swing_sl = price - low10 + 0.25 * atr
    dist = swing_sl if (1.0 * atr <= swing_sl <= 4.0 * atr) else 2.5 * atr
    return _finish("swing", checks, quality, price, dist, market, budget, blocked, False,
                   "SL bawah swing-low 10 hari.")


# ----------------------------------------------------------------------------
# 4. Position Manager (1D / 1W)
# ----------------------------------------------------------------------------
def _position(price: float, daily: pd.DataFrame | None, fund: dict, market: str, budget: float,
              blocked: bool, shariah_status: str) -> dict:
    if daily is None or len(daily) < 210 or price <= 0:
        return _no_data("position", "perlu sekurang-kurangnya ~1 tahun data harian.")
    c = daily["Close"]
    sma50, sma200 = c.rolling(50).mean(), c.rolling(200).mean()
    p50, p200 = _f(sma50.iloc[-1]), _f(sma200.iloc[-1])
    p200_prev = _f(sma200.iloc[-21])
    atr = _f(_atr(daily).iloc[-1])
    if p200 <= 0 or atr <= 0:
        return _no_data("position", "SMA200 tak sah.")

    if price > p200 and p200 > p200_prev:
        s_200 = 1.0
    elif price > p200:
        s_200 = 0.4
    else:
        s_200 = -1.0
    s_cross = 1.0 if p50 > p200 else -1.0
    ret6m = _f(c.iloc[-1] / c.iloc[-127] - 1) if len(c) > 127 else 0.0
    if ret6m > 0.10:
        s_mom = 1.0
    elif ret6m > 0:
        s_mom = 0.3
    elif ret6m > -0.10:
        s_mom = -0.4
    else:
        s_mom = -1.0
    hi52 = _f(daily["High"].iloc[-252:].max())
    off_high = (hi52 - price) / hi52 if hi52 > 0 else 0.0
    if off_high <= 0.15:
        s_52 = 1.0
    elif off_high <= 0.30:
        s_52 = 0.2
    else:
        s_52 = -0.7

    wk = c.resample("W").last().dropna()
    wrsi = _f(_rsi(wk).iloc[-1], 50) if len(wk) > 20 else 50.0
    if 50 <= wrsi <= 70:
        s_w = 1.0
    elif wrsi > 75:
        s_w = -0.4
    elif wrsi < 45:
        s_w = -1.0
    else:
        s_w = 0.0

    checks = [
        _chk("Harga > SMA200 (naik)", s_200, f"SMA200 {p200:.4g} ({(price / p200 - 1) * 100:+.1f}%)", 3.0),
        _chk("SMA50 > SMA200", s_cross, "golden cross" if p50 > p200 else "death cross", 2.0),
        _chk("Momentum 6 bulan", s_mom, f"{ret6m * 100:+.1f}%", 1.5),
        _chk("Dekat 52-minggu high", s_52, f"{off_high * 100:.0f}% bawah high 52w", 1.0),
        _chk("RSI mingguan 50–70", s_w, f"RSI(1W) {wrsi:.0f}", 1.0),
    ]
    if market in ("us_scalp", "bursa"):
        fa = str((fund or {}).get("fa_rating", ""))
        if fa.startswith("STRONG"):
            s_fa, fa_d = 1.0, "FA kukuh"
        elif fa.startswith("MODERATE"):
            s_fa, fa_d = 0.0, "FA sederhana"
        else:
            s_fa, fa_d = -0.7, "FA lemah / spekulatif"
        checks.append(_chk("Kualiti fundamental", s_fa, fa_d, 2.0))

    quality: list[tuple[float, str]] = []
    if market == "forex_trial":
        quality.append((0.8, "FX/komoditi trial — bukan aset 'hold lama' ikut disiplin Syariah."))

    dist = max(price - p200 * 0.97, 3.0 * atr)
    dist = min(dist, price * 0.18)
    dist = max(dist, price * 0.04)
    review_cap = shariah_status not in ("SHARIAH PASS", "NON-SYARIAH TRIAL")
    return _finish("position", checks, quality, price, dist, market, budget, blocked, review_cap,
                   "SL bawah SMA200 (maks −18%).")


# ----------------------------------------------------------------------------
# Public entry point
# ----------------------------------------------------------------------------
def run_strategy_managers(
    symbol: str,
    market: str,
    scout: dict[str, Any],
    chartist: dict[str, Any],
    fundamental: dict[str, Any],
    sentinel: dict[str, Any],
    budget: float,
    shariah_only: bool = True,
) -> dict[str, Any]:
    """Run all 4 managers on one symbol and build a Council summary."""
    price = _f(scout.get("last_price"))
    status = str((fundamental or {}).get("shariah_status", "REVIEW"))
    blocked = bool(
        market != "forex_trial" and shariah_only and status in ("NON-SHARIAH", "NON-SYARIAH TRIAL")
    )

    daily = _history(symbol, "1d")
    hourly = _history(symbol, "1h")

    managers = []
    for fn in (
        lambda: _scalp(price, scout, chartist, sentinel, market, budget, blocked),
        lambda: _day(symbol, price, scout, daily, hourly, sentinel, market, budget, blocked),
        lambda: _swing(price, daily, sentinel, market, budget, blocked),
        lambda: _position(price, daily, fundamental, market, budget, blocked, status),
    ):
        try:
            managers.append(fn())
        except Exception as exc:  # never break a scan because of one manager
            managers.append(_no_data("scalp", f"ralat: {exc}"))

    # fix key/name if an exception fallback was used
    for idx, key in enumerate(("scalp", "day", "swing", "position")):
        if managers[idx].get("key") != key:
            managers[idx] = _no_data(key, "ralat dalaman manager.")

    active = [m for m in managers if m["stance"] in ("BUY", "SELL", "WAIT", "AVOID")]
    buys = [m for m in managers if m["stance"] == "BUY"]
    sells = [m for m in managers if m["stance"] == "SELL"]
    best = max(buys + sells, key=lambda m: abs(m["bias"]), default=None)

    if blocked:
        label, note = "BLOCKED", "Non-Syariah — semua manager dihalang."
    elif len(buys) == 4:
        label, note = "ALIGNED BUY", "Keempat-empat timeframe sepakat beli — setup berkualiti tinggi."
    elif len(buys) >= 3:
        label, note = "STRONG BUY", f"{len(buys)}/4 manager setuju beli."
    elif len(buys) == 2:
        label, note = "MIXED (Lean Buy)", "2/4 setuju — pilih gaya yang sejajar dengan masa kau."
    elif len(sells) >= 3:
        label, note = "STRONG SELL", f"{len(sells)}/4 manager tekan jual (trial FX/komoditi)."
    elif len(buys) == 1:
        label, note = "SINGLE-STYLE", f"Hanya {buys[0]['name']} nampak edge — trade pendek, jangan hold lama."
    elif active and all(m["stance"] in ("AVOID", "SELL") for m in active):
        label, note = "AVOID", "Semua timeframe lawan arah beli."
    else:
        label, note = "NEUTRAL", "Tiada konsensus — tunggu."

    return {
        "managers": managers,
        "council": {
            "label": label,
            "note": note,
            "buy_votes": len(buys),
            "sell_votes": len(sells),
            "best_style": best["key"] if best else None,
            "best_style_name": best["name"] if best else None,
        },
    }
