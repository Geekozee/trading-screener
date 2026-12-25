"""
Historical Backtester + Walk-Forward Validator (100% Shariah Spot Long-Only, RM0)
Tests deterministic EMA/RSI/ATR spot entry & exit rules across 1-3 years of historical
OHLCV bars with realistic brokerage fees + slippage, compares against Buy-and-Hold,
and splits performance into In-Sample (70%) vs Out-of-Sample (30%) Walk-Forward windows.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from agents.data_cache import get_ohlcv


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


def _roundtrip_fee(market: str, position_cost: float) -> float:
    if market == "bursa":
        return max(6.0, position_cost * 0.0025)
    if market == "crypto":
        return position_cost * 0.002
    return 1.98  # US flat platform estimate


def _simulate_window(
    df: pd.DataFrame,
    market: str,
    style: str,
    capital: float,
    slippage_bps: float = 10.0,
    sl_mult_override: float | None = None,
    tp_mult_override: float | None = None,
    rsi_low_override: float | None = None,
    rsi_high_override: float | None = None,
) -> dict[str, Any]:
    """Run spot long-only simulation on a single OHLCV window."""
    if df is None or len(df) < 60:
        return {"ok": False, "error": "Insufficient bars for simulation."}

    close = df["Close"].astype(float)
    high = df["High"].astype(float)
    low = df["Low"].astype(float)

    ema9 = _ema(close, 9)
    ema20 = _ema(close, 20)
    ema50 = _ema(close, 50)
    sma200 = close.rolling(200).mean()
    rsi = _rsi(close, 14)
    atr = _atr(df, 14)

    # Style parameters (strictly spot long-only!)
    if style == "position":
        sl_mult, tp_mult, risk_pct, rsi_lo, rsi_hi = 3.0, 6.0, 0.02, 45.0, 68.0
    elif style == "day":
        sl_mult, tp_mult, risk_pct, rsi_lo, rsi_hi = 1.5, 3.0, 0.01, 50.0, 68.0
    else:  # swing (default on daily bars)
        sl_mult, tp_mult, risk_pct, rsi_lo, rsi_hi = 2.0, 4.0, 0.015, 45.0, 66.0

    if sl_mult_override is not None:
        sl_mult = float(sl_mult_override)
    if tp_mult_override is not None:
        tp_mult = float(tp_mult_override)
    if rsi_low_override is not None:
        rsi_lo = float(rsi_low_override)
    if rsi_high_override is not None:
        rsi_hi = float(rsi_high_override)

    slip = slippage_bps / 10000.0
    equity = capital
    peak = capital
    max_dd = 0.0
    eq_series: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []

    in_pos = False
    entry_price = sl = tp = shares = pos_cost = 0.0
    entry_date = ""
    be_armed = False
    init_risk = 0.0

    start_idx = 55 if style != "position" else min(205, max(55, len(df) - 30))

    for i in range(start_idx, len(df)):
        ts_str = df.index[i].strftime("%Y-%m-%d")
        c = float(close.iloc[i])
        h = float(high.iloc[i])
        l = float(low.iloc[i])
        a = float(atr.iloc[i])
        e9, e20, e50 = float(ema9.iloc[i]), float(ema20.iloc[i]), float(ema50.iloc[i])
        r = float(rsi.iloc[i])
        s200 = float(sma200.iloc[i]) if not math.isnan(float(sma200.iloc[i])) else e50

        if in_pos:
            # Conservative intrabar check: SL checked before TP if both hit same bar
            exit_px = None
            reason = ""
            if l <= sl:
                exit_px = sl * (1.0 - slip)
                reason = "TRAIL/BE" if be_armed else "SL"
            elif h >= tp:
                exit_px = tp * (1.0 - slip)
                reason = "TP"
            else:
                # Smart Exit: move SL to breakeven at +1R, then trail
                if not be_armed and h >= entry_price + init_risk:
                    be_armed = True
                    sl = max(sl, entry_price * 1.001)
                if be_armed:
                    sl = max(sl, h - 0.9 * init_risk)

            if exit_px is not None:
                fee = _roundtrip_fee(market, pos_cost)
                gross = (exit_px - entry_price) * shares
                net = gross - fee
                equity += net
                trades.append(
                    {
                        "entry_date": entry_date,
                        "exit_date": ts_str,
                        "entry": round(entry_price, 4),
                        "exit": round(exit_px, 4),
                        "reason": reason,
                        "net_pnl": round(net, 2),
                        "ret_pct": round((exit_px - entry_price) / entry_price * 100.0, 2),
                    }
                )
                in_pos = False
        else:
            if a <= 0 or c <= 0:
                continue
            # Spot long entry conditions by style
            if style == "position":
                cond = (c > s200) and (e20 > e50) and (rsi_lo <= r <= rsi_hi)
            elif style == "day":
                cond = (c > e9 > e20) and (rsi_lo <= r <= rsi_hi)
            else:  # swing
                cond = (c > e20 > e50) and (rsi_lo <= r <= rsi_hi) and ((c - e20) / a <= 1.5)

            if cond:
                entry_price = c * (1.0 + slip)
                init_risk = max(a * sl_mult, entry_price * 0.01)
                sl = entry_price - init_risk
                tp = entry_price + a * tp_mult
                # Size by risk, capped at 100% cash (spot only, zero leverage!)
                raw_shares = min((equity * risk_pct) / init_risk, (equity * 0.98) / entry_price)
                if market == "bursa":
                    lots = int(raw_shares // 100)
                    shares = float(lots * 100)
                elif market == "crypto":
                    shares = round(raw_shares, 5)
                else:
                    shares = float(int(math.floor(raw_shares)))
                pos_cost = shares * entry_price
                if shares > 0 and pos_cost >= 20:
                    in_pos = True
                    be_armed = False
                    entry_date = ts_str

        # Mark-to-market equity
        mtm = equity + ((c - entry_price) * shares if in_pos else 0.0)
        if mtm > peak:
            peak = mtm
        dd = ((peak - mtm) / peak * 100.0) if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        eq_series.append({"ts": ts_str, "equity": round(mtm, 2)})

    # Close open position at final bar for clean accounting
    if in_pos:
        last_c = float(close.iloc[-1]) * (1.0 - slip)
        fee = _roundtrip_fee(market, pos_cost)
        net = (last_c - entry_price) * shares - fee
        equity += net
        trades.append(
            {
                "entry_date": entry_date,
                "exit_date": df.index[-1].strftime("%Y-%m-%d"),
                "entry": round(entry_price, 4),
                "exit": round(last_c, 4),
                "reason": "EOD",
                "net_pnl": round(net, 2),
                "ret_pct": round((last_c - entry_price) / entry_price * 100.0, 2),
            }
        )

    # Buy & Hold baseline over the exact same active window
    bh_start = float(close.iloc[start_idx])
    bh_end = float(close.iloc[-1])
    bh_ret_pct = round(((bh_end - bh_start) / bh_start * 100.0), 2) if bh_start > 0 else 0.0

    # Metrics
    strat_ret_pct = round(((equity - capital) / capital * 100.0), 2)
    wins = [t for t in trades if t["net_pnl"] > 0]
    losses = [t for t in trades if t["net_pnl"] <= 0]
    win_rate = round((len(wins) / len(trades) * 100.0), 1) if trades else 0.0
    gross_win = sum(t["net_pnl"] for t in wins)
    gross_loss = abs(sum(t["net_pnl"] for t in losses))
    profit_factor = round(gross_win / gross_loss, 2) if gross_loss > 0 else (9.99 if gross_win > 0 else 0.0)

    # Daily Sharpe / Sortino from equity curve
    eq_vals = pd.Series([p["equity"] for p in eq_series], dtype=float)
    rets = eq_vals.pct_change().dropna()
    if len(rets) > 10 and rets.std() > 0:
        sharpe = round(float((rets.mean() / rets.std()) * math.sqrt(252)), 2)
        downside = rets[rets < 0]
        sortino = round(float((rets.mean() / downside.std()) * math.sqrt(252)), 2) if len(downside) > 2 and downside.std() > 0 else sharpe
    else:
        sharpe, sortino = 0.0, 0.0

    # Sample equity curve down to <= 60 points for compact JSON
    step = max(1, len(eq_series) // 60)
    sampled_curve = eq_series[::step]
    if eq_series and sampled_curve[-1] != eq_series[-1]:
        sampled_curve.append(eq_series[-1])

    return {
        "ok": True,
        "bars": len(df) - start_idx,
        "start_date": df.index[start_idx].strftime("%Y-%m-%d"),
        "end_date": df.index[-1].strftime("%Y-%m-%d"),
        "final_equity": round(equity, 2),
        "return_pct": strat_ret_pct,
        "buy_hold_pct": bh_ret_pct,
        "alpha_pct": round(strat_ret_pct - bh_ret_pct, 2),
        "trades_count": len(trades),
        "win_rate": win_rate,
        "profit_factor": profit_factor,
        "max_drawdown_pct": round(max_dd, 2),
        "sharpe": sharpe,
        "sortino": sortino,
        "recent_trades": trades[-8:],
        "equity_curve": sampled_curve,
    }


def run_backtest_with_walkforward(
    symbol: str,
    market: str = "us_scalp",
    style: str = "swing",
    period: str = "2y",
    capital: float = 1000.0,
) -> dict[str, Any]:
    """Run full-period backtest + 70/30 In-Sample vs Out-of-Sample Walk-Forward validation."""
    sym = symbol.strip().upper()
    if market == "bursa" and sym.isdigit():
        sym = f"{sym}.KL"

    df, source = get_ohlcv(sym, period=period, interval="1d")
    if df is None or len(df) < 120:
        return {
            "ok": False,
            "symbol": sym,
            "source": source,
            "error": f"Not enough historical daily bars for {sym} (need >= 120 bars).",
        }

    full = _simulate_window(df, market=market, style=style, capital=capital)

    # Walk-Forward split: 70% In-Sample, 30% Out-of-Sample (with 55-bar warmup overlap)
    split_idx = int(len(df) * 0.70)
    is_df = df.iloc[:split_idx].copy()
    oos_start = max(0, split_idx - 55)
    oos_df = df.iloc[oos_start:].copy()

    in_sample = _simulate_window(is_df, market=market, style=style, capital=capital)
    out_of_sample = _simulate_window(oos_df, market=market, style=style, capital=capital)

    # Honest Walk-Forward Stability Verdict
    oos_ret = out_of_sample.get("return_pct", 0.0) if out_of_sample.get("ok") else 0.0
    oos_pf = out_of_sample.get("profit_factor", 0.0) if out_of_sample.get("ok") else 0.0
    full_pf = full.get("profit_factor", 0.0)
    if full_pf >= 1.3 and oos_ret > 0 and oos_pf >= 1.1:
        verdict = "PASS"
        verdict_note = f"Positive Out-of-Sample edge ({oos_ret:+.1f}%, PF {oos_pf}) — strategy holds up after fees."
    elif oos_ret > 0 or full.get("return_pct", 0.0) > 0:
        verdict = "MARGINAL"
        verdict_note = f"Mixed stability (Full {full.get('return_pct', 0):+.1f}%, OOS {oos_ret:+.1f}%) — paper-test further before risking real capital."
    else:
        verdict = "FAIL"
        verdict_note = f"Negative expectancy after fees (Full {full.get('return_pct', 0):+.1f}%, OOS {oos_ret:+.1f}%) — do NOT trade this rule on {sym}."

    lookahead = check_lookahead_bias(df, style=style)

    return {
        "ok": True,
        "symbol": sym,
        "market": market,
        "style": style,
        "period": period,
        "capital": capital,
        "source": source,
        "verdict": verdict,
        "verdict_note": verdict_note,
        "lookahead_check": lookahead,
        "full": full,
        "walk_forward": {
            "in_sample": {
                "range": f"{in_sample.get('start_date', '')} → {in_sample.get('end_date', '')}",
                "return_pct": in_sample.get("return_pct", 0.0),
                "win_rate": in_sample.get("win_rate", 0.0),
                "profit_factor": in_sample.get("profit_factor", 0.0),
                "max_drawdown_pct": in_sample.get("max_drawdown_pct", 0.0),
                "trades": in_sample.get("trades_count", 0),
            },
            "out_of_sample": {
                "range": f"{out_of_sample.get('start_date', '')} → {out_of_sample.get('end_date', '')}",
                "return_pct": out_of_sample.get("return_pct", 0.0),
                "win_rate": out_of_sample.get("win_rate", 0.0),
                "profit_factor": out_of_sample.get("profit_factor", 0.0),
                "max_drawdown_pct": out_of_sample.get("max_drawdown_pct", 0.0),
                "trades": out_of_sample.get("trades_count", 0),
            },
        },
    }


def _entry_signal_series(df: pd.DataFrame, style: str) -> pd.Series:
    """Compute deterministic boolean entry signal series for lookahead-bias verification."""
    close = df["Close"].astype(float)
    ema9 = _ema(close, 9)
    ema20 = _ema(close, 20)
    ema50 = _ema(close, 50)
    sma200 = close.rolling(200).mean().fillna(ema50)
    rsi = _rsi(close, 14)
    atr = _atr(df, 14).replace(0, np.nan)
    if style == "position":
        return (close > sma200) & (ema20 > ema50) & (rsi >= 45) & (rsi <= 68)
    if style == "day":
        return (close > ema9) & (ema9 > ema20) & (rsi >= 50) & (rsi <= 68)
    return (close > ema20) & (ema20 > ema50) & (rsi >= 45) & (rsi <= 66) & (((close - ema20) / atr) <= 1.5)


def check_lookahead_bias(df: pd.DataFrame, style: str = "swing") -> dict[str, Any]:
    """Freqtrade-style causality check: verify truncated prefixes produce identical signals to full series."""
    if df is None or len(df) < 100:
        return {"passed": True, "checked_bars": 0, "mismatches": 0, "note": "Not enough bars for lookahead test."}
    full_sig = _entry_signal_series(df, style)
    checkpoints = [int(len(df) * 0.60), int(len(df) * 0.75), int(len(df) * 0.90)]
    mismatches = 0
    for cp in checkpoints:
        if cp < 60 or cp >= len(df):
            continue
        sub_sig = _entry_signal_series(df.iloc[: cp + 1], style)
        if bool(sub_sig.iloc[-1]) != bool(full_sig.iloc[cp]):
            mismatches += 1
    passed = mismatches == 0
    return {
        "passed": passed,
        "checked_bars": len(checkpoints),
        "mismatches": mismatches,
        "note": "Zero lookahead bias verified across truncated bar prefixes." if passed else f"WARNING: {mismatches} lookahead signal mismatch(es) detected!",
    }


def run_hyperopt(
    symbol: str,
    market: str = "us_scalp",
    style: str = "swing",
    period: str = "2y",
    capital: float = 1000.0,
) -> dict[str, Any]:
    """RM0 Zero-Credit Hyperopt: optimize SL/TP/RSI on In-Sample (70%) and validate Out-of-Sample (30%)."""
    sym = symbol.strip().upper()
    if market == "bursa" and sym.isdigit():
        sym = f"{sym}.KL"

    df, source = get_ohlcv(sym, period=period, interval="1d")
    if df is None or len(df) < 120:
        return {"ok": False, "symbol": sym, "source": source, "error": f"Need >= 120 daily bars for {sym}."}

    split_idx = int(len(df) * 0.70)
    is_df = df.iloc[:split_idx].copy()
    oos_df = df.iloc[max(0, split_idx - 55) :].copy()

    # Baseline (default params)
    base_is = _simulate_window(is_df, market=market, style=style, capital=capital)
    base_oos = _simulate_window(oos_df, market=market, style=style, capital=capital)

    # Compact, disciplined spot grid (27 combinations — runs in <0.5s, 0 AI credits)
    sl_grid = [1.5, 2.0, 2.5]
    tp_grid = [3.0, 4.0, 5.5]
    rsi_grid = [(42, 65), (45, 68), (50, 72)]

    best_score = -1e9
    best_params = {"sl_mult": 2.0, "tp_mult": 4.0, "rsi_low": 45, "rsi_high": 66}
    best_is = base_is
    evaluated = 0

    for sl_m in sl_grid:
        for tp_m in tp_grid:
            if tp_m <= sl_m * 1.3:
                continue
            for r_lo, r_hi in rsi_grid:
                res = _simulate_window(
                    is_df,
                    market=market,
                    style=style,
                    capital=capital,
                    sl_mult_override=sl_m,
                    tp_mult_override=tp_m,
                    rsi_low_override=r_lo,
                    rsi_high_override=r_hi,
                )
                evaluated += 1
                if not res.get("ok") or res.get("trades_count", 0) < 3:
                    continue
                pf = min(float(res.get("profit_factor", 0.0)), 3.0)
                ret = float(res.get("return_pct", 0.0))
                dd = float(res.get("max_drawdown_pct", 0.0))
                score = ret * max(0.5, pf) - dd * 1.2
                if score > best_score:
                    best_score = score
                    best_params = {"sl_mult": sl_m, "tp_mult": tp_m, "rsi_low": r_lo, "rsi_high": r_hi}
                    best_is = res

    best_oos = _simulate_window(
        oos_df,
        market=market,
        style=style,
        capital=capital,
        sl_mult_override=best_params["sl_mult"],
        tp_mult_override=best_params["tp_mult"],
        rsi_low_override=best_params["rsi_low"],
        rsi_high_override=best_params["rsi_high"],
    )

    oos_ret = float(best_oos.get("return_pct", 0.0))
    base_oos_ret = float(base_oos.get("return_pct", 0.0))
    improved = oos_ret > base_oos_ret and oos_ret > 0

    return {
        "ok": True,
        "symbol": sym,
        "market": market,
        "style": style,
        "source": source,
        "evaluated_combos": evaluated,
        "best_params": best_params,
        "improved_oos": improved,
        "verdict_note": (
            f"Hyperopt beat baseline Out-of-Sample ({oos_ret:+.1f}% vs {base_oos_ret:+.1f}%)!"
            if improved
            else f"Baseline held better or OOS weak (Opt {oos_ret:+.1f}% vs Base {base_oos_ret:+.1f}%) — stick to defaults to avoid overfitting."
        ),
        "in_sample": {
            "return_pct": best_is.get("return_pct", 0.0),
            "win_rate": best_is.get("win_rate", 0.0),
            "profit_factor": best_is.get("profit_factor", 0.0),
            "max_drawdown_pct": best_is.get("max_drawdown_pct", 0.0),
            "trades": best_is.get("trades_count", 0),
        },
        "out_of_sample": {
            "return_pct": best_oos.get("return_pct", 0.0),
            "win_rate": best_oos.get("win_rate", 0.0),
            "profit_factor": best_oos.get("profit_factor", 0.0),
            "max_drawdown_pct": best_oos.get("max_drawdown_pct", 0.0),
            "trades": best_oos.get("trades_count", 0),
        },
        "baseline_oos_return_pct": base_oos_ret,
    }


def sweep_watchlist_backtest(
    market: str = "us_scalp",
    style: str = "swing",
    period: str = "2y",
    capital: float = 1000.0,
) -> dict[str, Any]:
    """
    Sweep every ticker in a market watchlist in parallel and rank by Out-of-Sample
    Walk-Forward performance (PASS -> MARGINAL -> FAIL) so the user only trades
    rules & assets with proven positive expectancy after fees.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from agents.scout import WATCHLISTS

    preset = WATCHLISTS.get(market, WATCHLISTS["us_scalp"])
    tickers = list(preset["tickers"])
    rows: list[dict[str, Any]] = []

    def _one(sym: str) -> dict[str, Any] | None:
        r = run_backtest_with_walkforward(
            symbol=sym, market=market, style=style, period=period, capital=capital
        )
        if not r.get("ok"):
            return None
        f = r["full"]
        oos = r["walk_forward"]["out_of_sample"]
        return {
            "symbol": r["symbol"],
            "verdict": r["verdict"],
            "full_ret_pct": f["return_pct"],
            "buy_hold_pct": f["buy_hold_pct"],
            "oos_ret_pct": oos["return_pct"],
            "oos_pf": oos["profit_factor"],
            "win_rate": f["win_rate"],
            "profit_factor": f["profit_factor"],
            "max_dd_pct": f["max_drawdown_pct"],
            "sharpe": f["sharpe"],
            "trades": f["trades_count"],
        }

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_one, s) for s in tickers]
        for fut in as_completed(futs):
            try:
                item = fut.result()
                if item:
                    rows.append(item)
            except Exception:
                pass

    rank_map = {"PASS": 0, "MARGINAL": 1, "FAIL": 2}
    rows.sort(key=lambda x: (rank_map.get(x["verdict"], 9), -x["oos_ret_pct"], -x["profit_factor"]))

    passed = [r for r in rows if r["verdict"] == "PASS"]
    marginal = [r for r in rows if r["verdict"] == "MARGINAL"]
    failed = [r for r in rows if r["verdict"] == "FAIL"]

    return {
        "ok": True,
        "market": market,
        "market_label": preset["label"],
        "style": style,
        "period": period,
        "tested": len(rows),
        "pass_count": len(passed),
        "marginal_count": len(marginal),
        "fail_count": len(failed),
        "rows": rows,
    }
