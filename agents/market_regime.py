"""
Market Regime & Exposure Coach (Shariah-Compliant Spot Long-Only)
Measures the overall "market weather" using benchmark indices before opening new long trades:
  - US Shariah  -> SPY + QQQ
  - Bursa MY    -> ^KLSE (FBM KLCI)
  - Crypto Spot -> BTC-USD
Outputs a clear posture (RISK-ON 100% / CAUTION 50% / DEFENSIVE 0%) so both the
user and the Auto Paper-Bot avoid forcing long entries into a choppy or bear regime.
"""

from __future__ import annotations

import math
import time
from typing import Any

import pandas as pd
import yfinance as yf


BENCHMARKS: dict[str, dict[str, Any]] = {
    "us_scalp": {"symbol": "SPY", "secondary": "QQQ", "label": "US Market (SPY / QQQ)"},
    "bursa": {"symbol": "^KLSE", "secondary": None, "label": "Bursa MY (FBM KLCI)"},
    "crypto": {"symbol": "BTC-USD", "secondary": None, "label": "Crypto Spot (BTC)"},
    "forex_trial": {"symbol": "GC=F", "secondary": None, "label": "Macro Gold (Trial)"},
}

_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_TTL_SEC = 300  # 5-minute cache


def _f(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val)
        return default if (math.isnan(v) or math.isinf(v)) else v
    except Exception:
        return default


def _analyze_benchmark(symbol: str) -> dict[str, Any] | None:
    try:
        df = yf.Ticker(symbol).history(period="1y", interval="1d", auto_adjust=True)
        if df is None or df.empty or len(df) < 55:
            return None
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        close = df["Close"].dropna()
        if len(close) < 55:
            return None

        price = _f(close.iloc[-1])
        prev = _f(close.iloc[-2], price)
        ema20 = _f(close.ewm(span=20, adjust=False).mean().iloc[-1])
        ema50 = _f(close.ewm(span=50, adjust=False).mean().iloc[-1])
        sma200 = _f(close.rolling(200).mean().iloc[-1]) if len(close) >= 200 else ema50

        # 14-day realized annualized-ish daily volatility (ATR % proxy)
        ret_pct = close.pct_change().dropna().tail(14)
        daily_vol_pct = round(_f(ret_pct.std()) * 100.0, 2) if len(ret_pct) >= 5 else 0.0
        chg_1d = round(((price - prev) / prev * 100.0), 2) if prev > 0 else 0.0
        chg_5d = round(((price / _f(close.iloc[-6], price) - 1.0) * 100.0), 2) if len(close) >= 6 else 0.0

        score = 0
        if price > ema20:
            score += 25
        if price > ema50:
            score += 25
        if ema20 > ema50:
            score += 20
        if price > sma200:
            score += 20
        if chg_5d > 0:
            score += 10

        return {
            "symbol": symbol,
            "price": round(price, 2),
            "chg_1d": chg_1d,
            "chg_5d": chg_5d,
            "ema20": round(ema20, 2),
            "ema50": round(ema50, 2),
            "sma200": round(sma200, 2),
            "daily_vol_pct": daily_vol_pct,
            "score": score,
        }
    except Exception:
        return None


def get_market_regime(market: str = "us_scalp") -> dict[str, Any]:
    """Return cached Market Regime & Exposure Coach posture for a market."""
    key = market if market in BENCHMARKS else "us_scalp"
    now = time.time()
    hit = _CACHE.get(key)
    if hit and (now - hit[0]) < _TTL_SEC:
        return hit[1]

    cfg = BENCHMARKS[key]
    primary = _analyze_benchmark(cfg["symbol"])
    secondary = _analyze_benchmark(cfg["secondary"]) if cfg.get("secondary") else None

    if not primary:
        res = {
            "market": key,
            "label": cfg["label"],
            "benchmark": cfg["symbol"],
            "posture": "CAUTION",
            "exposure_cap_pct": 50,
            "size_multiplier": 0.5,
            "allow_new_buys": True,
            "score": 50,
            "summary": "Benchmark data unavailable — defaulting to 50% cautious sizing.",
            "metrics": {},
        }
        _CACHE[key] = (now, res)
        return res

    score = primary["score"]
    if secondary:
        score = int(round((primary["score"] + secondary["score"]) / 2.0))

    # High volatility penalty (e.g. >2.5% daily stdev on equities, >5% on crypto)
    vol_limit = 5.0 if key == "crypto" else 2.2
    high_vol = primary["daily_vol_pct"] >= vol_limit
    if high_vol:
        score = max(0, score - 15)

    if score >= 70:
        posture = "RISK-ON"
        exposure_cap = 100
        size_mult = 1.0
        allow_buys = True
        summary = f"{cfg['symbol']} above key EMAs ({primary['chg_5d']:+.1f}% 5d) — full spot sizing OK."
    elif score >= 40:
        posture = "CAUTION"
        exposure_cap = 50
        size_mult = 0.5
        allow_buys = True
        summary = f"{cfg['symbol']} mixed/choppy ({primary['chg_5d']:+.1f}% 5d) — cut size to 50%, A+ setups only."
    else:
        posture = "DEFENSIVE"
        exposure_cap = 0
        size_mult = 0.0
        allow_buys = False
        summary = f"{cfg['symbol']} in downtrend ({primary['chg_5d']:+.1f}% 5d) — preserve cash, pause new spot buys."

    if high_vol:
        summary += f" (High vol: {primary['daily_vol_pct']}%/d)"

    res = {
        "market": key,
        "label": cfg["label"],
        "benchmark": cfg["symbol"],
        "posture": posture,
        "exposure_cap_pct": exposure_cap,
        "size_multiplier": size_mult,
        "allow_new_buys": allow_buys,
        "score": score,
        "summary": summary,
        "metrics": primary,
    }
    _CACHE[key] = (now, res)
    return res
