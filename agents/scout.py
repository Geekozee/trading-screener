"""
Agent 1: Scout — Shariah-Focused Multi-Platform Market Scanner
Fetches live/recent 5-minute intraday candles via yfinance across 3 platforms:
1. US Stocks (Shariah-focused high-liquidity watchlist)
2. Bursa Malaysia (SC Malaysia SAC Shariah-compliant blue-chips/tech)
3. Crypto Spot (Regulated utility coins — spot only, no leverage/interest)
"""

from __future__ import annotations

from typing import Any
import math
import yfinance as yf
import pandas as pd


WATCHLISTS: dict[str, dict[str, Any]] = {
    "us_scalp": {
        "label": "US Stocks (Shariah Focus)",
        "currency": "USD",
        "symbol_prefix": "$",
        "tickers": [
            # Large-cap Shariah-focus liquid names ($40+)
            "NVDA", "AAPL", "AMD", "TSLA", "MSFT", "AVGO", "MU", "INTC",
            # Lower-priced liquid movers (~$1 - $40). Shariah Officer still gates each one.
            "PLTR", "SNAP", "RIVN", "LCID", "NIO", "PLUG", "NOK", "ERIC",
            "SOUN", "RKLB", "JOBY", "ACHR", "QS", "BB", "CHPT", "UUUU",
        ],
    },
    "bursa": {
        "label": "Bursa Malaysia (SC Shariah)",
        "currency": "MYR",
        "symbol_prefix": "RM",
        "tickers": [
            # RM0.30 - RM1.50 Shariah high-liquidity sweet spot
            "5296.KL",
            "7153.KL",
            "5236.KL",
            "5168.KL",
            "0249.KL",
            "7113.KL",
            "5248.KL",
            "0083.KL",
            "5148.KL",
            "0259.KL",
            "0172.KL",
            "7106.KL",
            # RM1.50+ Shariah blue-chips
            "5258.KL",
            "0166.KL",
            "5183.KL",
            "5347.KL",
            "5225.KL",
            # More liquid Bursa names (tech / construction / consumer / telco)
            "0097.KL",
            "0128.KL",
            "5292.KL",
            "7084.KL",
            "5398.KL",
        ],
    },
    "crypto": {
        "label": "Crypto Spot (Utility Only)",
        "currency": "USD",
        "symbol_prefix": "$",
        "tickers": [
            "BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD", "ADA-USD", "LINK-USD",
            "BNB-USD", "AVAX-USD", "DOT-USD", "LTC-USD", "TRX-USD", "ATOM-USD", "NEAR-USD",
            "XLM-USD", "ALGO-USD", "HBAR-USD", "ICP-USD", "FIL-USD", "BCH-USD", "ETC-USD",
        ],
    },
    "forex_trial": {
        "label": "Forex & Gold (NON-SYARIAH • Trial Only)",
        "currency": "USD",
        "symbol_prefix": "$",
        "tickers": [
            "GC=F", "SI=F", "EURUSD=X", "GBPUSD=X", "USDJPY=X", "AUDUSD=X",
            "USDCHF=X", "USDCAD=X", "NZDUSD=X", "EURJPY=X", "GBPJPY=X", "EURGBP=X", "AUDJPY=X",
            "USDMYR=X", "USDSGD=X", "HG=F", "PL=F", "CL=F", "BZ=F", "NG=F",
        ],
    },
}

BURSA_NAMES: dict[str, str] = {
    "GC=F": "Gold / USD (XAUUSD)",
    "SI=F": "Silver / USD (XAGUSD)",
    "EURUSD=X": "EUR / USD",
    "GBPUSD=X": "GBP / USD",
    "USDJPY=X": "USD / JPY",
    "AUDUSD=X": "AUD / USD",
    "5296.KL": "MR D.I.Y.",
    "7153.KL": "Kossan Rubber",
    "5236.KL": "Matrix Concepts",
    "5168.KL": "Hartalega",
    "0249.KL": "LGMS (Cybersec)",
    "7113.KL": "Top Glove",
    "5248.KL": "Bermaz Auto",
    "0083.KL": "Notion VTec",
    "5148.KL": "UEM Sunrise",
    "0259.KL": "SNS Network",
    "0172.KL": "OCK Group",
    "7106.KL": "Supermax",
    "5258.KL": "Bank Islam (BIMB)",
    "0166.KL": "Inari Amertron",
    "5183.KL": "Petronas Chem",
    "5347.KL": "Tenaga Nasional",
    "5225.KL": "IHH Healthcare",
    "5681.KL": "Petronas Dagangan",
    "5285.KL": "SD Guthrie",
    "0097.KL": "ViTrox",
    "0128.KL": "Frontken",
    "5292.KL": "UWC Berhad",
    "7084.KL": "QL Resources",
    "5398.KL": "Gamuda",
    "USDCHF=X": "USD / CHF",
    "USDCAD=X": "USD / CAD",
    "NZDUSD=X": "NZD / USD",
    "EURJPY=X": "EUR / JPY",
    "GBPJPY=X": "GBP / JPY",
    "EURGBP=X": "EUR / GBP",
    "AUDJPY=X": "AUD / JPY",
    "USDMYR=X": "USD / MYR",
    "USDSGD=X": "USD / SGD",
    "HG=F": "Copper Futures",
    "PL=F": "Platinum Futures",
    "CL=F": "WTI Crude Oil",
    "BZ=F": "Brent Crude Oil",
    "NG=F": "Natural Gas",
}

TV_SYMBOL_MAP: dict[str, str] = {
    "5296.KL": "MYX:MRDIY",
    "7153.KL": "MYX:KOSSAN",
    "5236.KL": "MYX:MATRIX",
    "5168.KL": "MYX:HARTA",
    "0249.KL": "MYX:LGMS",
    "7113.KL": "MYX:TOPGLOV",
    "5248.KL": "MYX:BAUTO",
    "0083.KL": "MYX:NOTION",
    "5148.KL": "MYX:UEMS",
    "0259.KL": "MYX:SNS",
    "0172.KL": "MYX:OCK",
    "7106.KL": "MYX:SUPERMX",
    "5258.KL": "MYX:BIMB",
    "0166.KL": "MYX:INARI",
    "5183.KL": "MYX:PCHEM",
    "5347.KL": "MYX:TENAGA",
    "5225.KL": "MYX:IHH",
    "5681.KL": "MYX:PETDAG",
    "5285.KL": "MYX:SDG",
    "BTC-USD": "BINANCE:BTCUSDT",
    "ETH-USD": "BINANCE:ETHUSDT",
    "SOL-USD": "BINANCE:SOLUSDT",
    "XRP-USD": "BINANCE:XRPUSDT",
    "ADA-USD": "BINANCE:ADAUSDT",
    "LINK-USD": "BINANCE:LINKUSDT",
    "GC=F": "OANDA:XAUUSD",
    "XAUUSD": "OANDA:XAUUSD",
    "SI=F": "OANDA:XAGUSD",
    "EURUSD=X": "OANDA:EURUSD",
    "GBPUSD=X": "OANDA:GBPUSD",
    "USDJPY=X": "OANDA:USDJPY",
    "AUDUSD=X": "OANDA:AUDUSD",
    "USDCHF=X": "OANDA:USDCHF",
    "USDCAD=X": "OANDA:USDCAD",
    "NZDUSD=X": "OANDA:NZDUSD",
    "EURJPY=X": "OANDA:EURJPY",
    "GBPJPY=X": "OANDA:GBPJPY",
    "EURGBP=X": "OANDA:EURGBP",
    "AUDJPY=X": "OANDA:AUDJPY",
    "USDMYR=X": "FX_IDC:USDMYR",
    "USDSGD=X": "OANDA:USDSGD",
    "HG=F": "COMEX:HG1!",
    "PL=F": "NYMEX:PL1!",
    "CL=F": "NYMEX:CL1!",
    "BZ=F": "NYMEX:BB1!",
    "NG=F": "NYMEX:NG1!",
}


def resolve_tv_symbol(symbol: str) -> str:
    s = symbol.strip().upper()
    if s in TV_SYMBOL_MAP:
        return TV_SYMBOL_MAP[s]
    if s.endswith("-USD"):
        return f"BINANCE:{s.replace('-USD', 'USDT')}"
    if s.endswith(".KL"):
        return f"MYX:{s.replace('.KL', '')}"
    return s


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def scan_ticker(symbol: str, market: str = "us_scalp") -> dict[str, Any]:
    """Scan a single ticker using 5m intraday candles from the latest trading session."""
    clean_symbol = symbol.strip().upper()
    if market == "bursa" and not clean_symbol.endswith(".KL") and clean_symbol.isdigit():
        clean_symbol = f"{clean_symbol}.KL"

    try:
        ticker = yf.Ticker(clean_symbol)
        df = ticker.history(period="5d", interval="5m", prepost=False)

        if df is None or df.empty:
            df = ticker.history(period="5d", interval="15m", prepost=False)
        if df is None or df.empty:
            return {
                "symbol": clean_symbol,
                "ok": False,
                "error": "Tiada data intraday dari Yahoo Finance buat masa ni.",
            }

        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)

        df = df.dropna(subset=["Open", "High", "Low", "Close"]).copy()
        if df.empty:
            return {
                "symbol": clean_symbol,
                "ok": False,
                "error": "Data candle kosong.",
            }

        dates = df.index.date
        unique_dates = sorted(set(dates))
        latest_date = unique_dates[-1]
        session_df = df[dates == latest_date].copy()

        if len(session_df) < 2 and len(unique_dates) >= 2:
            latest_date = unique_dates[-2]
            session_df = df[dates == latest_date].copy()

        prev_dates = [d for d in unique_dates if d < latest_date]
        if prev_dates:
            prev_close = _safe_float(df[dates == prev_dates[-1]]["Close"].iloc[-1])
        else:
            prev_close = _safe_float(session_df["Open"].iloc[0])

        last_price = _safe_float(session_df["Close"].iloc[-1])
        session_open = _safe_float(session_df["Open"].iloc[0])
        hod = _safe_float(session_df["High"].max())
        lod = _safe_float(session_df["Low"].min())
        total_vol = int(_safe_float(session_df["Volume"].sum()))

        change_pct = ((last_price - prev_close) / prev_close * 100.0) if prev_close > 0 else 0.0

        baseline_vol = _safe_float(df["Volume"].mean(), 1.0)
        recent_vol = _safe_float(session_df["Volume"].tail(6).mean(), 0.0)
        session_avg_vol = _safe_float(session_df["Volume"].mean(), 0.0)
        rvol = round((recent_vol / baseline_vol), 2) if baseline_vol > 0 else 1.0
        session_rvol = round((session_avg_vol / baseline_vol), 2) if baseline_vol > 0 else 1.0

        if rvol >= 1.5 or abs(change_pct) >= 3.0:
            activity = "HOT"
            scout_note = f"Volume rancak (RVOL {rvol}x), gerak {change_pct:+.2f}% — ngam untuk scalp!"
        elif rvol >= 0.9 or abs(change_pct) >= 1.2:
            activity = "ACTIVE"
            scout_note = f"Aktiviti stabil (RVOL {rvol}x), gerak {change_pct:+.2f}%."
        else:
            activity = "QUIET"
            scout_note = f"Volume agak slow (RVOL {rvol}x) — elak paksa entry."

        display_name = BURSA_NAMES.get(clean_symbol, clean_symbol)

        return {
            "symbol": clean_symbol,
            "display_name": display_name,
            "tv_symbol": resolve_tv_symbol(clean_symbol),
            "market": market,
            "ok": True,
            "session_date": str(latest_date),
            "last_bar_time": session_df.index[-1].strftime("%Y-%m-%d %H:%M"),
            "last_price": round(last_price, 4),
            "prev_close": round(prev_close, 4),
            "session_open": round(session_open, 4),
            "hod": round(hod, 4),
            "lod": round(lod, 4),
            "change_pct": round(change_pct, 2),
            "total_volume": total_vol,
            "rvol": rvol,
            "session_rvol": session_rvol,
            "activity": activity,
            "scout_note": scout_note,
            "session_df": session_df,
            "full_df": df,  # 5-day 5m df for deeper EMA50/RSI/MACD accuracy
        }

    except Exception as exc:
        return {
            "symbol": clean_symbol,
            "ok": False,
            "error": f"Gagal tarik data: {exc}",
        }
