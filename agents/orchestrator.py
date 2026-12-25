"""
Orchestrator — Coordinates the 5 AI Trading Desk Agents in parallel:
1. Scout (Market Scanner — 5m candles, RVOL, HOD/LOD)
2. Chartist (Full Technical Analysis — VWAP, EMA9/20/50, RSI, MACD, ATR, S/R)
3. Fundamental & Shariah Officer (AAOIFI/SC Shariah Pre-Screen + Full FA Metrics)
4. News Sentinel (Catalyst & Event Risk Checker)
5. Risk Officer (Position Sizer, SL/TP 1:2 & Fee Impact)
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any

from agents.scout import WATCHLISTS, scan_ticker
from agents.chartist import analyze_technicals
from agents.fundamental import analyze_fundamentals_and_shariah
from agents.sentinel import check_news_catalyst
from agents.risk_officer import build_trade_plan
from agents.tactician import predict_entry_and_pullout
from agents.strategy_managers import run_strategy_managers
from agents.market_regime import get_market_regime
from agents.risk_analytics import build_failure_case


GRADE_RANK = {"A+": 0, "B": 1, "WATCH": 2, "SKIP": 3, "BLOCKED": 4}


def _run_pipeline_for_symbol(
    symbol: str,
    market: str,
    budget: float,
    shariah_only: bool = True,
    min_price: float | None = None,
    max_price: float | None = None,
    regime: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    # Step 1: Scout fetches market data & volume
    scout_res = scan_ticker(symbol, market=market)
    resolved_sym = scout_res.get("symbol", symbol)

    # Fast price range filter right after Scout (saves heavy FA/News calls!)
    if scout_res.get("ok"):
        price = float(scout_res.get("last_price", 0.0))
        if min_price is not None and price < min_price:
            return None
        if max_price is not None and price > max_price:
            return None

    # Step 2: Chartist runs full Technical Analysis + VWAP Pullback
    chart_res = analyze_technicals(scout_res)

    # Step 3: Fundamental & Shariah Officer runs Shariah + FA screening
    fund_res = analyze_fundamentals_and_shariah(resolved_sym, market=market)

    # Step 4: News Sentinel checks catalyst risk
    news_res = check_news_catalyst(resolved_sym)

    # Step 5: Risk Officer builds position sizing & SL/TP plan
    if scout_res.get("ok"):
        risk_plan = build_trade_plan(
            entry_price=scout_res["last_price"],
            vwap=chart_res["vwap"],
            hod=scout_res["hod"],
            budget=budget,
            market=market,
        )
    else:
        risk_plan = {"valid": False, "risk_note": "Tiada data harga."}

    # Strip pandas DataFrames before returning JSON
    clean_scout = {k: v for k, v in scout_res.items() if k not in ("session_df", "full_df")}

    final_grade = chart_res["grade"]

    # Strict Shariah Guardrail: block NON-SHARIAH counters on Shariah tabs (never blocks explicit forex_trial observation tab)
    if market != "forex_trial" and shariah_only and fund_res.get("shariah_status") in ("NON-SHARIAH", "NON-SYARIAH TRIAL"):
        final_grade = "BLOCKED"
        chart_res["setup_name"] = "NON-SHARIAH (Dihalang)"
        chart_res["chartist_note"] = f"DIHALANG OLEH SHARIAH OFFICER: {fund_res.get('shariah_note', '')}"
    elif final_grade == "A+" and news_res["risk_level"] == "HIGH":
        final_grade = "B"
        chart_res["chartist_note"] += " (Nota Sentinel: News berisiko tinggi — kecilkan saiz atau skip!)"

    # Step 6: Tactician generates exact Entry & Pull-Out timing plan
    prefix = WATCHLISTS.get(market, WATCHLISTS["us_scalp"])["symbol_prefix"]
    tactician_res = predict_entry_and_pullout(
        scout=clean_scout,
        chartist=chart_res,
        fundamental=fund_res,
        sentinel=news_res,
        risk_plan=risk_plan,
        final_grade=final_grade,
        prefix=prefix,
        market=market,
    )

    # Step 7: 4 Strategy Managers (Scalp / Day / Swing / Position) + Council
    try:
        strategy_res = (
            run_strategy_managers(
                symbol=resolved_sym,
                market=market,
                scout=clean_scout,
                chartist=chart_res,
                fundamental=fund_res,
                sentinel=news_res,
                budget=budget,
                shariah_only=shariah_only,
            )
            if clean_scout.get("ok")
            else None
        )
    except Exception as exc:  # a manager failure must never break the scan
        strategy_res = {"managers": [], "council": {"label": "ERROR", "note": str(exc)}}

    # Step 8: "What Could Make This Trade Lose?" Devil's Advocate Card
    failure_case = (
        build_failure_case(
            scout=clean_scout,
            chartist=chart_res,
            fundamental=fund_res,
            sentinel=news_res,
            risk_plan=risk_plan,
            strategy=strategy_res,
            regime=regime,
        )
        if clean_scout.get("ok")
        else {"risk_level": "MODERATE", "reasons": ["No live price data."]}
    )

    return {
        "symbol": resolved_sym,
        "display_name": clean_scout.get("display_name", resolved_sym),
        "ok": clean_scout.get("ok", False),
        "grade": final_grade,
        "scout": clean_scout,
        "chartist": chart_res,
        "fundamental": fund_res,
        "sentinel": news_res,
        "risk_plan": risk_plan,
        "tactician": tactician_res,
        "strategy": strategy_res,
        "failure_case": failure_case,
    }


def _style_picks(results: list[dict[str, Any]], top_n: int = 3) -> dict[str, list[dict[str, Any]]]:
    """Top picks per trading style, ranked by each manager's own conviction."""
    picks: dict[str, list[dict[str, Any]]] = {"scalp": [], "day": [], "swing": [], "position": []}
    for r in results:
        strat = r.get("strategy") or {}
        for m in strat.get("managers", []):
            if m.get("stance") == "BUY" and m.get("key") in picks:
                picks[m["key"]].append(
                    {
                        "symbol": r["symbol"],
                        "name": r.get("display_name", r["symbol"]),
                        "confidence": m.get("confidence", 0),
                        "headline": m.get("headline", ""),
                        "entry": (m.get("plan") or {}).get("entry"),
                        "sl": (m.get("plan") or {}).get("sl"),
                        "tp1": (m.get("plan") or {}).get("tp1"),
                    }
                )
    for k in picks:
        picks[k].sort(key=lambda x: -x["confidence"])
        picks[k] = picks[k][:top_n]
    return picks


def run_desk_scan(
    market: str = "us_scalp",
    custom_tickers: list[str] | None = None,
    budget: float = 1000.0,
    shariah_only: bool = True,
    min_price: float | None = None,
    max_price: float | None = None,
) -> dict[str, Any]:
    """Run all 5 agents across the selected watchlist in parallel."""
    preset = WATCHLISTS.get(market, WATCHLISTS["us_scalp"])
    tickers = list(preset["tickers"])
    if custom_tickers:
        for t in custom_tickers:
            cleaned = t.strip().upper()
            if cleaned and cleaned not in tickers:
                tickers.insert(0, cleaned)

    regime = get_market_regime(market)
    results: list[dict[str, Any]] = []
    filtered_out = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {
            pool.submit(
                _run_pipeline_for_symbol,
                sym,
                market,
                budget,
                shariah_only,
                min_price,
                max_price,
                regime,
            ): sym
            for sym in tickers
        }
        for fut in as_completed(futures):
            try:
                item = fut.result()
                if item is None:
                    filtered_out += 1
                else:
                    results.append(item)
            except Exception as exc:
                sym = futures[fut]
                results.append(
                    {
                        "symbol": sym,
                        "display_name": sym,
                        "ok": False,
                        "grade": "SKIP",
                        "scout": {"ok": False, "error": str(exc)},
                        "chartist": {"grade": "SKIP", "setup_name": "Error", "checklist": [], "ta_details": {}, "candles": []},
                        "fundamental": {"shariah_status": "REVIEW", "shariah_note": "-", "shariah_checks": [], "metrics": {}},
                        "sentinel": {"risk_level": "LOW", "catalyst_flag": "-", "headlines": []},
                        "risk_plan": {"valid": False},
                    }
                )

    results.sort(
        key=lambda r: (
            GRADE_RANK.get(r["grade"], 9),
            -(r["scout"].get("rvol", 0.0) if r["ok"] else -1.0),
        )
    )

    a_plus = [r["symbol"] for r in results if r["grade"] == "A+"]
    b_list = [r["symbol"] for r in results if r["grade"] == "B"]
    blocked = [r["symbol"] for r in results if r["grade"] == "BLOCKED"]
    shariah_pass = [r["symbol"] for r in results if r["fundamental"].get("shariah_status") == "SHARIAH PASS"]
    high_news = [r["symbol"] for r in results if r["sentinel"].get("risk_level") == "HIGH"]
    hot_list = [r["symbol"] for r in results if r["ok"] and r["scout"].get("activity") == "HOT"]
    enter_now = [r["symbol"] for r in results if r.get("tactician", {}).get("action_code") == "ENTER_NOW"]
    pull_out = [r["symbol"] for r in results if r.get("tactician", {}).get("action_code") == "PULL_OUT"]
    wait_pb = [r["symbol"] for r in results if r.get("tactician", {}).get("action_code") == "WAIT_PULLBACK"]

    price_tag = ""
    if min_price is not None or max_price is not None:
        lo = f"{preset['symbol_prefix']}{min_price:.2f}" if min_price is not None else "0"
        hi = f"{preset['symbol_prefix']}{max_price:.2f}" if max_price is not None else "∞"
        price_tag = f" [Julat {lo}–{hi}]"

    if not results and filtered_out > 0:
        ceo_summary = f"🔎 Tiada aset dalam julat harga{price_tag} daripada watchlist ni ({filtered_out} aset di luar julat). Cuba tukar tab ke Bursa MY atau masukkan custom ticker!"
    elif a_plus:
        ceo_summary = f"🔥 Jumpa {len(a_plus)} calon A+ Patuh Syariah{price_tag}: {', '.join(a_plus)}. Semak full TA + FA & chart Moomoo 5m sebelum Buy!"
    elif b_list:
        ceo_summary = f"👀 Tiada A+ tepat lagi{price_tag}, tapi {', '.join(b_list[:3])} patuh Syariah & uptrend — tunggu pullback rapat VWAP!"
    else:
        ceo_summary = f"🛡️ Tiada setup cantik dalam julat ni{price_tag} (banyak bawah VWAP / sideway). Ingat rule kita: NO TRADE pun WIN!"

    if blocked:
        ceo_summary += f" (⛔ {len(blocked)} saham non-Syariah dihalang: {', '.join(blocked)})"

    return {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "market": market,
        "market_label": preset["label"],
        "currency": preset["currency"],
        "symbol_prefix": preset["symbol_prefix"],
        "budget": budget,
        "shariah_only": shariah_only,
        "min_price": min_price,
        "max_price": max_price,
        "filtered_out": filtered_out,
        "agent_reports": {
            "scout": (
                f"Scan {len(tickers)} aset → {len(results)} dalam julat harga"
                + (f" ({filtered_out} ditapis keluar)." if filtered_out else ".")
                + f" Paling aktif: {', '.join(hot_list[:4]) if hot_list else 'Tiada lonjakan besar'}."
            ),
            "chartist": f"A+: {len(a_plus)} | B (Uptrend): {len(b_list)} | Skip/Blocked: {len(results) - len(a_plus) - len(b_list)}.",
            "fundamental": f"Syariah Pass: {len(shariah_pass)}/{len(results)}" + (f" • Blocked: {', '.join(blocked)}" if blocked else " • Tiada pelanggaran Syariah."),
            "sentinel": (
                f"Awas news berisiko tinggi pada: {', '.join(high_news)}."
                if high_news
                else "Tiada amaran news ekstrem dikesan."
            ),
            "strategy": " | ".join(
                f"{label}: {sum(1 for r in results if any(m.get('key') == key and m.get('stance') == 'BUY' for m in (r.get('strategy') or {}).get('managers', [])))} BUY"
                for key, label in (("scalp", "Scalp"), ("day", "Day"), ("swing", "Swing"), ("position", "Position"))
            ),
            "risk_officer": f"Semua pelan posisi dikira ikut bajet {preset['symbol_prefix']}{budget:,.0f} & had risk -1% (target 1:2).",
            "tactician": (
                f"Enter Now: {len(enter_now)} | Wait Pullback: {len(wait_pb)} | Amaran Pull-Out: {len(pull_out)}."
                + (f" 🔥 Sedia masuk: {', '.join(enter_now)}" if enter_now else "")
            ),
        },
        "ceo_summary": ceo_summary,
        "style_picks": _style_picks(results),
        "results": results,
    }
