"""
Smart Free Data Fallback + Local SQLite OHLCV Cache (RM0, Zero Extra Deps)
Stores historical OHLCV bars in D:\ocenz-flora\road-to-pro-trader\cache\ohlcv_cache.db.
Fallback chain:
  - Crypto Spot (*-USD): yfinance -> Binance Public Spot API -> OKX Public API -> Local Cache
  - US / Bursa Equities: yfinance -> Local Cache
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import json
import sqlite3
import time
import urllib.request

import pandas as pd
import yfinance as yf


CACHE_DIR = Path(__file__).resolve().parent.parent / "cache"
CACHE_DB = CACHE_DIR / "ohlcv_cache.db"

_TTL_BY_INTERVAL = {
    "1d": 6 * 3600,
    "1h": 900,
    "5m": 180,
}


def _init_cache_db() -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(CACHE_DB, timeout=15) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ohlcv_meta (
                cache_key TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                interval TEXT NOT NULL,
                source TEXT NOT NULL,
                fetched_at REAL NOT NULL,
                bar_count INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ohlcv_bars (
                cache_key TEXT NOT NULL,
                ts TEXT NOT NULL,
                open REAL NOT NULL,
                high REAL NOT NULL,
                low REAL NOT NULL,
                close REAL NOT NULL,
                volume REAL NOT NULL,
                PRIMARY KEY (cache_key, ts)
            )
            """
        )
        conn.commit()


def _normalize_df(df: pd.DataFrame | None) -> pd.DataFrame | None:
    if df is None or df.empty:
        return None
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    needed = ["Open", "High", "Low", "Close"]
    if not all(c in df.columns for c in needed):
        return None
    out = df.copy()
    if "Volume" not in out.columns:
        out["Volume"] = 0.0
    out = out[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=needed)
    if out.empty:
        return None
    idx = pd.to_datetime(out.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    out.index = idx
    out = out[~out.index.duplicated(keep="last")].sort_index()
    return out


def _fetch_yfinance(symbol: str, period: str, interval: str) -> pd.DataFrame | None:
    try:
        df = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=True)
        return _normalize_df(df)
    except Exception:
        return None


def _fetch_binance_spot(symbol: str, interval: str = "1d", limit: int = 500) -> pd.DataFrame | None:
    """Free public Binance spot klines fallback for *-USD crypto pairs (no API key needed)."""
    sym = symbol.strip().upper()
    if not sym.endswith("-USD"):
        return None
    pair = sym.replace("-USD", "USDT")
    iv_map = {"1d": "1d", "1h": "1h", "5m": "5m"}
    b_iv = iv_map.get(interval, "1d")
    url = f"https://api.binance.com/api/v3/klines?symbol={pair}&interval={b_iv}&limit={min(limit, 1000)}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "RoadToProTrader/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            rows = json.loads(resp.read().decode("utf-8"))
        if not isinstance(rows, list) or not rows:
            return None
        recs = []
        for r in rows:
            ts = datetime.fromtimestamp(int(r[0]) / 1000.0, tz=timezone.utc).replace(tzinfo=None)
            recs.append(
                {
                    "ts": ts,
                    "Open": float(r[1]),
                    "High": float(r[2]),
                    "Low": float(r[3]),
                    "Close": float(r[4]),
                    "Volume": float(r[5]),
                }
            )
        df = pd.DataFrame(recs).set_index("ts")
        return _normalize_df(df)
    except Exception:
        return None


def _fetch_okx_spot(symbol: str, interval: str = "1d", limit: int = 300) -> pd.DataFrame | None:
    """Free public OKX spot candles fallback for *-USD crypto pairs (no API key needed)."""
    sym = symbol.strip().upper()
    if not sym.endswith("-USD"):
        return None
    inst = sym.replace("-USD", "-USDT")
    iv_map = {"1d": "1D", "1h": "1H", "5m": "5m"}
    o_iv = iv_map.get(interval, "1D")
    url = f"https://www.okx.com/api/v5/market/candles?instId={inst}&bar={o_iv}&limit={min(limit, 300)}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "RoadToProTrader/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        rows = body.get("data") or []
        if not rows:
            return None
        recs = []
        for r in rows:
            ts = datetime.fromtimestamp(int(r[0]) / 1000.0, tz=timezone.utc).replace(tzinfo=None)
            recs.append(
                {
                    "ts": ts,
                    "Open": float(r[1]),
                    "High": float(r[2]),
                    "Low": float(r[3]),
                    "Close": float(r[4]),
                    "Volume": float(r[5]),
                }
            )
        df = pd.DataFrame(recs).set_index("ts")
        return _normalize_df(df)
    except Exception:
        return None


def _load_cache(cache_key: str) -> tuple[pd.DataFrame | None, dict[str, Any] | None]:
    _init_cache_db()
    with sqlite3.connect(CACHE_DB, timeout=15) as conn:
        conn.row_factory = sqlite3.Row
        meta = conn.execute("SELECT * FROM ohlcv_meta WHERE cache_key = ?", (cache_key,)).fetchone()
        if not meta:
            return None, None
        rows = conn.execute(
            "SELECT ts, open, high, low, close, volume FROM ohlcv_bars WHERE cache_key = ? ORDER BY ts ASC",
            (cache_key,),
        ).fetchall()
        if not rows:
            return None, dict(meta)
        df = pd.DataFrame(
            [
                {
                    "ts": pd.to_datetime(r["ts"]),
                    "Open": float(r["open"]),
                    "High": float(r["high"]),
                    "Low": float(r["low"]),
                    "Close": float(r["close"]),
                    "Volume": float(r["volume"]),
                }
                for r in rows
            ]
        ).set_index("ts")
        return df, dict(meta)


def _save_cache(cache_key: str, symbol: str, interval: str, source: str, df: pd.DataFrame) -> None:
    _init_cache_db()
    now = time.time()
    records = [
        (
            cache_key,
            ts.strftime("%Y-%m-%d %H:%M:%S"),
            float(row["Open"]),
            float(row["High"]),
            float(row["Low"]),
            float(row["Close"]),
            float(row["Volume"]),
        )
        for ts, row in df.iterrows()
    ]
    with sqlite3.connect(CACHE_DB, timeout=15) as conn:
        conn.execute("DELETE FROM ohlcv_bars WHERE cache_key = ?", (cache_key,))
        conn.executemany(
            "INSERT OR REPLACE INTO ohlcv_bars (cache_key, ts, open, high, low, close, volume) VALUES (?, ?, ?, ?, ?, ?, ?)",
            records,
        )
        conn.execute(
            "INSERT OR REPLACE INTO ohlcv_meta (cache_key, symbol, interval, source, fetched_at, bar_count) VALUES (?, ?, ?, ?, ?, ?)",
            (cache_key, symbol, interval, source, now, len(records)),
        )
        conn.commit()


def get_ohlcv(
    symbol: str,
    period: str = "2y",
    interval: str = "1d",
    force_refresh: bool = False,
) -> tuple[pd.DataFrame | None, str]:
    """Fetch OHLCV with local SQLite cache + free multi-source fallback. Returns (df, source)."""
    sym = symbol.strip().upper()
    cache_key = f"{sym}|{period}|{interval}"
    ttl = _TTL_BY_INTERVAL.get(interval, 3600)

    cached_df, meta = _load_cache(cache_key)
    if not force_refresh and cached_df is not None and meta:
        if (time.time() - float(meta["fetched_at"])) < ttl:
            return cached_df, f"cache ({meta['source']})"

    # Primary: yfinance
    df = _fetch_yfinance(sym, period=period, interval=interval)
    source = "yfinance"

    # Free Crypto fallbacks: Binance Spot -> OKX Spot
    if df is None and sym.endswith("-USD"):
        limit = 730 if period in ("2y", "3y") else 365
        df = _fetch_binance_spot(sym, interval=interval, limit=limit)
        source = "binance_spot"
    if df is None and sym.endswith("-USD"):
        df = _fetch_okx_spot(sym, interval=interval, limit=300)
        source = "okx_spot"

    if df is not None and not df.empty:
        try:
            _save_cache(cache_key, sym, interval, source, df)
        except Exception:
            pass
        return df, source

    # Stale cache fallback if network/rate-limit failed
    if cached_df is not None and not cached_df.empty:
        return cached_df, "stale_cache"

    return None, "unavailable"


def get_cache_stats() -> dict[str, Any]:
    """Return local cache summary for UI diagnostics."""
    _init_cache_db()
    with sqlite3.connect(CACHE_DB, timeout=15) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT symbol, interval, source, bar_count, fetched_at FROM ohlcv_meta ORDER BY fetched_at DESC").fetchall()
    size_kb = round(CACHE_DB.stat().st_size / 1024.0, 1) if CACHE_DB.exists() else 0.0
    return {
        "db_path": str(CACHE_DB),
        "size_kb": size_kb,
        "cached_series": len(rows),
        "total_bars": sum(int(r["bar_count"]) for r in rows),
        "recent": [
            {
                "symbol": r["symbol"],
                "interval": r["interval"],
                "source": r["source"],
                "bars": r["bar_count"],
            }
            for r in rows[:8]
        ],
    }
