"""
Risk Analytics — RM0 Deterministic Risk Layer (Shariah Spot Long-Only)
1. 30-Day Return Correlation Guardrail: prevents the Auto Paper-Bot from stacking
   highly correlated positions (e.g., 5 altcoins moving in lockstep with BTC).
2. Failure-Case / Devil's Advocate Card ("What Could Make This Trade Lose?"):
   surfaces honest, data-backed failure triggers alongside every signal to kill FOMO.
"""

from __future__ import annotations

import math
import sqlite3
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from agents.data_cache import get_ohlcv


DB_PATH = Path(__file__).resolve().parent.parent / "journal.db"
_RET_CACHE: dict[str, tuple[float, pd.Series | None]] = {}
_TTL_SEC = 6 * 3600  # 6-hour cache for daily return series


def _f(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val)
        return default if (math.isnan(v) or math.isinf(v)) else v
    except Exception:
        return default


def _daily_returns(symbol: str) -> pd.Series | None:
    sym = symbol.strip().upper()
    now = time.time()
    hit = _RET_CACHE.get(sym)
    if hit and (now - hit[0]) < _TTL_SEC:
        return hit[1]
    try:
        df, _ = get_ohlcv(sym, period="1y", interval="1d")
        if df is None or df.empty or len(df) < 20:
            _RET_CACHE[sym] = (now, None)
            return None
        close = df["Close"].dropna()
        ret = close.pct_change().dropna().tail(252)
        ret.index = pd.to_datetime(ret.index).normalize()
        ret = ret[~ret.index.duplicated(keep="last")]
        _RET_CACHE[sym] = (now, ret if len(ret) >= 15 else None)
        return _RET_CACHE[sym][1]
    except Exception:
        _RET_CACHE[sym] = (now, None)
        return None


def pairwise_correlation(sym_a: str, sym_b: str) -> float | None:
    """Compute 30-day daily-return Pearson correlation between two symbols."""
    if sym_a.strip().upper() == sym_b.strip().upper():
        return 1.0
    ra = _daily_returns(sym_a)
    rb = _daily_returns(sym_b)
    if ra is None or rb is None:
        return None
    joined = pd.concat([ra.tail(35), rb.tail(35)], axis=1, join="inner").dropna()
    if len(joined) < 12:
        return None
    c = joined.iloc[:, 0].corr(joined.iloc[:, 1])
    if c is None or math.isnan(float(c)) or math.isinf(float(c)):
        return None
    return round(float(c), 2)


def check_correlation_with_open(
    candidate: str,
    open_symbols: list[str],
    threshold: float = 0.80,
) -> dict[str, Any]:
    """Check if candidate is too correlated with any currently open position."""
    if not open_symbols:
        return {"blocked": False, "max_corr": 0.0, "conflict_symbol": None}

    max_corr = -1.0
    conflict: str | None = None
    for sym in open_symbols:
        c = pairwise_correlation(candidate, sym)
        if c is not None and c > max_corr:
            max_corr = c
            conflict = sym

    if max_corr < 0:
        return {"blocked": False, "max_corr": 0.0, "conflict_symbol": None}

    return {
        "blocked": max_corr >= threshold,
        "max_corr": round(max_corr, 2),
        "conflict_symbol": conflict,
    }


def portfolio_correlation_summary(open_symbols: list[str]) -> dict[str, Any]:
    """Compute average pairwise correlation across currently open bot positions."""
    uniq = list(dict.fromkeys(s.strip().upper() for s in open_symbols if s))
    if len(uniq) < 2:
        return {"avg_corr": 0.0, "max_corr": 0.0, "max_pair": None, "status": "DIVERSIFIED"}

    vals: list[float] = []
    max_c = -1.0
    max_pair: str | None = None
    for i in range(len(uniq)):
        for j in range(i + 1, len(uniq)):
            c = pairwise_correlation(uniq[i], uniq[j])
            if c is not None:
                vals.append(c)
                if c > max_c:
                    max_c = c
                    max_pair = f"{uniq[i]}/{uniq[j]}"

    if not vals:
        return {"avg_corr": 0.0, "max_corr": 0.0, "max_pair": None, "status": "DIVERSIFIED"}

    avg_c = round(sum(vals) / len(vals), 2)
    max_c = round(max_c, 2)
    if max_c >= 0.80 or avg_c >= 0.70:
        status = "CONCENTRATED"
    elif avg_c >= 0.50:
        status = "MODERATE"
    else:
        status = "DIVERSIFIED"

    return {
        "avg_corr": avg_c,
        "max_corr": max_c,
        "max_pair": max_pair,
        "status": status,
    }


def build_failure_case(
    scout: dict[str, Any],
    chartist: dict[str, Any],
    fundamental: dict[str, Any],
    sentinel: dict[str, Any],
    risk_plan: dict[str, Any],
    strategy: dict[str, Any] | None,
    regime: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build a crisp 3-4 bullet 'What Could Make This Trade Lose?' risk breakdown."""
    risks: list[tuple[int, str]] = []  # (severity 1-3, message)
    ta = (chartist or {}).get("ta_details") or {}
    metrics = (fundamental or {}).get("metrics") or {}

    # 1. Market Regime headwind
    if regime:
        posture = str(regime.get("posture", ""))
        if posture == "DEFENSIVE":
            risks.append((3, f"Market regime DEFENSIVE ({regime.get('benchmark', '')}) — long setups get chopped easily."))
        elif posture == "CAUTION":
            risks.append((2, f"Market regime CAUTION ({regime.get('benchmark', '')}) — cut size to 50%, avoid chasing."))

    # 2. Shariah / Fundamental risk
    sh = str((fundamental or {}).get("shariah_status", ""))
    if sh in ("NON-SHARIAH", "NON-SYARIAH TRIAL"):
        risks.append((3, "Non-Shariah asset — strictly skip for Halal trading."))
    elif sh == "REVIEW":
        risks.append((2, "Shariah status is REVIEW — manually verify on Zoya / SC list before buying."))

    margin_str = str(metrics.get("profit_margin", ""))
    if margin_str.startswith("-"):
        risks.append((2, f"Unprofitable company (margin {margin_str}) — scalp/short-term only, risky to hold."))

    # 3. Technical overextension & chop
    dist_vwap = _f((chartist or {}).get("dist_from_vwap_pct"))
    rsi = _f(ta.get("rsi14"), 50.0)
    if dist_vwap > 1.8:
        risks.append((2, f"Extended +{dist_vwap:.1f}% above VWAP — high risk of mean-reversion pullback."))
    elif dist_vwap < 0:
        risks.append((2, f"Trading below VWAP ({dist_vwap:+.1f}%) — sellers still control intraday flow."))
    if rsi >= 72:
        risks.append((2, f"Overbought 5m RSI ({rsi:.0f}) — late buyers often get trapped on dip."))

    # 4. Volume & Fee drag
    rvol = _f((scout or {}).get("rvol"), 1.0)
    if rvol < 0.8:
        risks.append((2, f"Thin volume (RVOL {rvol}x) — wider spreads & higher slippage risk."))

    fee_drag = _f((risk_plan or {}).get("fee_drag_pct"))
    if fee_drag >= 20.0:
        risks.append((2, f"Brokerage fees eat {fee_drag:.0f}% of target profit — raise size or skip thin scalp."))

    # 5. News catalyst risk
    if str((sentinel or {}).get("risk_level", "LOW")) == "HIGH":
        risks.append((3, "High-impact news/earnings catalyst — sudden spike can blow past Stop Loss."))

    # 6. Higher-timeframe conflict from the 4 Strategy Managers
    if strategy and strategy.get("managers"):
        by_key = {m.get("key"): m.get("stance") for m in strategy["managers"]}
        short_buy = by_key.get("scalp") == "BUY" or by_key.get("day") == "BUY"
        htf_avoid = by_key.get("swing") in ("AVOID", "SELL") or by_key.get("position") in ("AVOID", "SELL")
        if short_buy and htf_avoid:
            risks.append((2, "Counter-trend trade: Swing/Position managers are AVOID — take quick profits, don't bag-hold."))

    # Sort by severity desc and keep top 3-4 sharpest warnings
    risks.sort(key=lambda x: -x[0])
    top = [msg for _, msg in risks[:4]]
    max_sev = risks[0][0] if risks else 1
    total_sev = sum(s for s, _ in risks[:4])

    if max_sev >= 3 or total_sev >= 7:
        level = "HIGH"
    elif total_sev >= 4:
        level = "MODERATE"
    else:
        level = "LOW"

    if not top:
        top = ["No major structural red flags detected — still respect your hard Stop Loss."]

    return {
        "risk_level": level,
        "reasons": top,
    }


# ============================================================================
# Risk X-Ray: Top 5 Drawdown Episodes, VaR/CVaR (95%/99%), Sharpe/Sortino,
# Per-Holding Volatility Contribution & Markdown Report Export
# ============================================================================
def _drawdown_episodes(eq: pd.Series, top_n: int = 5) -> tuple[list[dict[str, Any]], bool]:
    """Identify the top N deepest peak-to-trough drawdown episodes."""
    if eq is None or len(eq) < 5:
        return [], False
    cum_max = eq.cummax()
    dd = (eq - cum_max) / cum_max.replace(0, np.nan)

    episodes: list[dict[str, Any]] = []
    in_dd = False
    peak_idx = 0
    trough_idx = 0
    min_dd = 0.0

    for i in range(len(eq)):
        val_dd = float(dd.iloc[i])
        if not in_dd:
            if val_dd < -0.005:
                in_dd = True
                peak_idx = max(0, i - 1)
                trough_idx = i
                min_dd = val_dd
        else:
            if val_dd < min_dd:
                min_dd = val_dd
                trough_idx = i
            if val_dd >= -0.0005:
                episodes.append(
                    {
                        "peak_date": eq.index[peak_idx].strftime("%Y-%m-%d"),
                        "trough_date": eq.index[trough_idx].strftime("%Y-%m-%d"),
                        "recovery_date": eq.index[i].strftime("%Y-%m-%d"),
                        "depth_pct": round(min_dd * 100.0, 2),
                        "duration_bars": int(i - peak_idx),
                        "open": False,
                    }
                )
                in_dd = False
                min_dd = 0.0

    currently_open = False
    if in_dd:
        currently_open = True
        episodes.append(
            {
                "peak_date": eq.index[peak_idx].strftime("%Y-%m-%d"),
                "trough_date": eq.index[trough_idx].strftime("%Y-%m-%d"),
                "recovery_date": "UNRECOVERED",
                "depth_pct": round(min_dd * 100.0, 2),
                "duration_bars": int(len(eq) - 1 - peak_idx),
                "open": True,
            }
        )

    episodes.sort(key=lambda e: e["depth_pct"])  # deepest (most negative) first
    return episodes[:top_n], currently_open


def _load_open_holdings_from_db() -> list[dict[str, Any]]:
    """Read open holdings from Auto Paper-Bot (fallback to manual open trades)."""
    if not DB_PATH.exists():
        return []
    try:
        with sqlite3.connect(DB_PATH, timeout=10) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT symbol, position_cost FROM bot_trades WHERE status = 'OPEN'"
            ).fetchall()
            if not rows:
                rows = conn.execute(
                    "SELECT symbol, budget AS position_cost FROM trades WHERE status = 'OPEN'"
                ).fetchall()
        merged: dict[str, float] = {}
        for r in rows:
            s = str(r["symbol"]).strip().upper()
            merged[s] = merged.get(s, 0.0) + max(float(r["position_cost"] or 0.0), 1.0)
        return [{"symbol": k, "value": v} for k, v in merged.items()]
    except Exception:
        return []


def run_risk_xray(symbols: list[str] | None = None) -> dict[str, Any]:
    """
    Run full Risk X-Ray on either user-specified symbols (equal-weighted)
    or current open positions in journal.db (value-weighted).
    """
    if symbols:
        clean = [s.strip().upper() for s in symbols if s.strip()]
        holdings = [{"symbol": s, "value": 100.0} for s in dict.fromkeys(clean)]
        source_label = "Custom Portfolio"
    else:
        holdings = _load_open_holdings_from_db()
        source_label = "Active Open Positions (journal.db)"
        if not holdings:
            holdings = [
                {"symbol": "NVDA", "value": 100.0},
                {"symbol": "AAPL", "value": 100.0},
                {"symbol": "MSFT", "value": 100.0},
            ]
            source_label = "Sample Shariah Core (No open positions)"

    series_map: dict[str, pd.Series] = {}
    weights_raw: dict[str, float] = {}
    for h in holdings:
        r = _daily_returns(h["symbol"])
        if r is not None and len(r) >= 20:
            series_map[h["symbol"]] = r
            weights_raw[h["symbol"]] = float(h["value"])

    if not series_map:
        return {"ok": False, "error": "Could not load historical returns for any holding."}

    ret_df = pd.concat(series_map, axis=1, join="inner").dropna()
    if len(ret_df) < 20:
        # Outer fallback with forward-fill 0 for mixed-calendar assets (e.g. US + Crypto)
        ret_df = pd.concat(series_map, axis=1, join="outer").fillna(0.0).tail(252)

    cols = list(ret_df.columns)
    total_val = sum(weights_raw[c] for c in cols) or 1.0
    w = np.array([weights_raw[c] / total_val for c in cols], dtype=float)

    port_ret = pd.Series(ret_df.values @ w, index=ret_df.index, dtype=float)
    eq = (1.0 + port_ret).cumprod()

    # Tail risk: Historical VaR & Expected Shortfall (CVaR)
    var_95 = round(float(np.percentile(port_ret, 5)) * 100.0, 2)
    var_99 = round(float(np.percentile(port_ret, 1)) * 100.0, 2)
    tail_95 = port_ret[port_ret <= np.percentile(port_ret, 5)]
    tail_99 = port_ret[port_ret <= np.percentile(port_ret, 1)]
    cvar_95 = round(float(tail_95.mean()) * 100.0, 2) if len(tail_95) else var_95
    cvar_99 = round(float(tail_99.mean()) * 100.0, 2) if len(tail_99) else var_99

    ann_vol = round(float(port_ret.std() * math.sqrt(252) * 100.0), 2)
    ann_ret = round(float(port_ret.mean() * 252 * 100.0), 2)
    sharpe = round(float((port_ret.mean() / port_ret.std()) * math.sqrt(252)), 2) if port_ret.std() > 0 else 0.0
    dn = port_ret[port_ret < 0]
    sortino = round(float((port_ret.mean() / dn.std()) * math.sqrt(252)), 2) if len(dn) > 2 and dn.std() > 0 else sharpe

    episodes, open_dd = _drawdown_episodes(eq, top_n=5)
    max_dd = episodes[0]["depth_pct"] if episodes else 0.0

    # Per-Holding Volatility Contribution: w_i * Cov(r_i, r_p) / Var(r_p)
    port_var = float(port_ret.var())
    contrib: list[dict[str, Any]] = []
    for idx, sym in enumerate(cols):
        cov_ip = float(np.cov(ret_df[sym].values, port_ret.values)[0, 1]) if len(port_ret) > 2 else 0.0
        pct_contrib = round((w[idx] * cov_ip / port_var) * 100.0, 1) if port_var > 0 else round(w[idx] * 100.0, 1)
        asset_vol = round(float(ret_df[sym].std() * math.sqrt(252) * 100.0), 1)
        contrib.append(
            {
                "symbol": sym,
                "weight_pct": round(w[idx] * 100.0, 1),
                "vol_contrib_pct": pct_contrib,
                "ann_vol_pct": asset_vol,
            }
        )
    contrib.sort(key=lambda x: -x["vol_contrib_pct"])

    corr_summary = portfolio_correlation_summary(cols)

    # Career-ready Markdown Risk Report
    md_lines = [
        f"# Portfolio Risk X-Ray — {source_label}",
        f"- **Window:** {ret_df.index[0].strftime('%Y-%m-%d')} → {ret_df.index[-1].strftime('%Y-%m-%d')} ({len(ret_df)} daily bars)",
        f"- **Annualized Return / Vol:** {ann_ret:+.1f}% / {ann_vol:.1f}% | **Sharpe:** {sharpe} | **Sortino:** {sortino}",
        f"- **Daily Tail Risk:** VaR(95%) `{var_95}%` | CVaR(95%) `{cvar_95}%` | VaR(99%) `{var_99}%` | CVaR(99%) `{cvar_99}%`",
        f"- **Max Drawdown:** `{max_dd}%` ({'OPEN DRAWDOWN' if open_dd else 'Recovered'}) | **Correlation:** `{corr_summary['status']}` (avg {corr_summary['avg_corr']})",
        "",
        "## Per-Holding Volatility Contribution",
        "| Asset | Weight % | Risk Contrib % | Ann Vol % |",
        "|---|---:|---:|---:|",
    ]
    for c in contrib:
        md_lines.append(f"| {c['symbol']} | {c['weight_pct']}% | {c['vol_contrib_pct']}% | {c['ann_vol_pct']}% |")
    if episodes:
        md_lines += ["", "## Top 5 Deepest Drawdown Episodes", "| Peak | Trough | Recovery | Depth | Bars |", "|---|---|---|---:|---:|"]
        for ep in episodes:
            md_lines.append(f"| {ep['peak_date']} | {ep['trough_date']} | {ep['recovery_date']} | {ep['depth_pct']}% | {ep['duration_bars']} |")

    return {
        "ok": True,
        "source_label": source_label,
        "bars": len(ret_df),
        "metrics": {
            "ann_return_pct": ann_ret,
            "ann_vol_pct": ann_vol,
            "sharpe": sharpe,
            "sortino": sortino,
            "var_95_pct": var_95,
            "cvar_95_pct": cvar_95,
            "var_99_pct": var_99,
            "cvar_99_pct": cvar_99,
            "max_drawdown_pct": max_dd,
            "open_drawdown": open_dd,
        },
        "correlation": corr_summary,
        "vol_contributions": contrib,
        "drawdown_episodes": episodes,
        "markdown_report": "\n".join(md_lines),
    }
