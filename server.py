"""
Road to Pro Trader — Local FastAPI Server & 7-Agent + 4 Strategy Managers Shariah AI Trading Desk
Run: python server.py  (or double-click start.bat)
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional
import yfinance as yf
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

from agents.orchestrator import run_desk_scan
from agents.risk_officer import (
    build_trade_plan,
    close_trade,
    delete_trade,
    get_journal_stats,
    init_db,
    list_trades,
    log_trade,
)
from agents.scout import WATCHLISTS, BURSA_NAMES
from agents.telegram_bot import (
    detect_chat_id,
    format_scan_briefing,
    format_single_stock_alert,
    get_public_config,
    load_config,
    save_config,
    send_message,
)
from agents.auto_trader import BOT
from agents.market_regime import get_market_regime
from agents.backtester import run_backtest_with_walkforward, sweep_watchlist_backtest, run_hyperopt
from agents.risk_analytics import run_risk_xray
from agents.shadow_replay import run_shadow_replay
from agents.data_cache import get_cache_stats


BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"

app = FastAPI(title="Road to Pro Trader — 7-Agent + 4 Strategy Managers Shariah AI Trading Desk", version="2.0.0")
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

LAST_SCAN_CACHE: dict[str, Any] | None = None


class ScanRequest(BaseModel):
    market: str = "us_scalp"
    custom_tickers: list[str] = []
    budget: float = 1000.0
    shariah_only: bool = True
    min_price: Optional[float] = None
    max_price: Optional[float] = None


class RiskCalcRequest(BaseModel):
    entry_price: float
    vwap: float = 0.0
    hod: float = 0.0
    budget: float = 1000.0
    market: str = "us_scalp"
    max_risk_pct: float = 1.0


class LogTradeRequest(BaseModel):
    market: str = "us_scalp"
    symbol: str
    setup_grade: str = "A+"
    entry_price: float
    stop_loss: float
    take_profit: float
    shares: float
    notes: str = ""


class CloseTradeRequest(BaseModel):
    exit_price: float
    notes: Optional[str] = None


class TelegramConfigRequest(BaseModel):
    bot_token: str = ""
    chat_id: str = ""
    auto_send: bool = False


class TelegramDetectRequest(BaseModel):
    bot_token: str = ""


class TelegramSendStockRequest(BaseModel):
    symbol: str


class QuotesRequest(BaseModel):
    symbols: list[str]


class BotConfigRequest(BaseModel):
    market: Optional[str] = None
    style: Optional[str] = None
    starting_capital: Optional[float] = None
    min_confidence: Optional[int] = None
    max_positions: Optional[int] = None
    max_daily_loss_pct: Optional[float] = None
    interval_sec: Optional[int] = None
    shariah_only: Optional[bool] = None
    notify_telegram: Optional[bool] = None


class BotResetRequest(BaseModel):
    starting_capital: Optional[float] = None


class BacktestRequest(BaseModel):
    symbol: str
    market: str = "us_scalp"
    style: str = "swing"
    period: str = "2y"
    capital: float = 1000.0


class BacktestSweepRequest(BaseModel):
    market: str = "us_scalp"
    style: str = "swing"
    period: str = "2y"
    capital: float = 1000.0


class RiskXrayRequest(BaseModel):
    symbols: list[str] = []


def _fetch_fast_price(sym: str) -> tuple[str, float | None]:
    try:
        fi = yf.Ticker(sym).fast_info
        p = fi.get("lastPrice") or fi.get("regularMarketPrice")
        if p and float(p) > 0:
            return sym, round(float(p), 4)
    except Exception:
        pass
    try:
        h = yf.Ticker(sym).history(period="1d", interval="1m")
        if h is not None and not h.empty:
            return sym, round(float(h["Close"].iloc[-1]), 4)
    except Exception:
        pass
    return sym, None


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/watchlists")
def get_watchlists():
    return WATCHLISTS


@app.get("/api/search")
def api_search(q: str = ""):
    """Universal RM0 market search across US Stocks, Bursa MY (.KL), Crypto Spot & FX/Gold."""
    import json
    import urllib.parse
    import urllib.request

    query = q.strip()
    if len(query) < 1:
        return {"results": []}

    ql = query.lower()
    ql_norm = "".join(ch for ch in ql if ch.isalnum() or ch.isspace()).strip()
    results: list[dict[str, str]] = []
    seen: set[str] = set()

    # 1. Instant search across all built-in watchlists + Bursa display names
    short_labels = {
        "us_scalp": "US",
        "bursa": "BURSA",
        "crypto": "CRYPTO",
        "forex_trial": "FX/GOLD",
    }
    for mkt, preset in WATCHLISTS.items():
        for sym in preset["tickers"]:
            name = BURSA_NAMES.get(sym, sym)
            name_norm = "".join(ch for ch in name.lower() if ch.isalnum() or ch.isspace())
            if ql in sym.lower() or ql in name.lower() or (ql_norm and ql_norm in name_norm):
                if sym not in seen:
                    seen.add(sym)
                    results.append(
                        {
                            "symbol": sym,
                            "name": name,
                            "market": mkt,
                            "market_tag": short_labels.get(mkt, "US"),
                            "exchange": preset["currency"],
                        }
                    )

    # 2. Live free Yahoo Finance autocomplete fallback for ANY ticker/company globally
    if len(results) < 10 and len(query) >= 2:
        try:
            url = (
                "https://query2.finance.yahoo.com/v1/finance/search?"
                + urllib.parse.urlencode({"q": query, "quotesCount": 10, "newsCount": 0})
            )
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 RoadToProTrader/1.0"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for item in data.get("quotes") or []:
                sym = str(item.get("symbol") or "").strip().upper()
                if not sym or sym in seen:
                    continue
                qtype = str(item.get("quoteType") or "").upper()
                if qtype not in ("EQUITY", "CRYPTOCURRENCY", "CURRENCY", "FUTURE", "ETF"):
                    continue
                if sym.endswith(".KL"):
                    mkt = "bursa"
                elif qtype == "CRYPTOCURRENCY" or sym.endswith("-USD"):
                    mkt = "crypto"
                elif qtype in ("CURRENCY", "FUTURE") or sym.endswith("=X") or sym.endswith("=F"):
                    mkt = "forex_trial"
                else:
                    mkt = "us_scalp"
                name = str(item.get("shortname") or item.get("longname") or sym)
                exch = str(item.get("exchDisp") or item.get("exchange") or "")
                seen.add(sym)
                results.append(
                    {
                        "symbol": sym,
                        "name": name,
                        "market": mkt,
                        "market_tag": short_labels.get(mkt, "US"),
                        "exchange": exch,
                    }
                )
        except Exception:
            pass

    return {"results": results[:12]}


@app.get("/api/regime")
def api_regime(market: str = "us_scalp"):
    return get_market_regime(market)


@app.post("/api/quotes")
def api_quotes(req: QuotesRequest):
    syms = [s.strip().upper() for s in req.symbols if s.strip()][:20]
    quotes: dict[str, float] = {}
    if not syms:
        return {"quotes": quotes}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for sym, price in pool.map(_fetch_fast_price, syms):
            if price is not None:
                quotes[sym] = price
    return {"quotes": quotes}


@app.post("/api/scan")
def api_scan(req: ScanRequest):
    global LAST_SCAN_CACHE
    if req.budget <= 0:
        raise HTTPException(status_code=400, detail="Bajet mesti lebih dari 0.")
    data = run_desk_scan(
        market=req.market,
        custom_tickers=req.custom_tickers,
        budget=req.budget,
        shariah_only=req.shariah_only,
        min_price=req.min_price,
        max_price=req.max_price,
    )
    LAST_SCAN_CACHE = data

    # Auto-send briefing to Telegram if configured & enabled
    tg_cfg = load_config()
    tg_sent = False
    if tg_cfg["auto_send"] and tg_cfg["bot_token"] and tg_cfg["chat_id"]:
        try:
            send_message(format_scan_briefing(data))
            tg_sent = True
        except Exception:
            tg_sent = False

    data["telegram_auto_sent"] = tg_sent
    data["regime"] = get_market_regime(req.market)
    return data


@app.post("/api/risk-plan")
def api_risk_plan(req: RiskCalcRequest):
    return build_trade_plan(
        entry_price=req.entry_price,
        vwap=req.vwap,
        hod=req.hod,
        budget=req.budget,
        market=req.market,
        max_risk_pct=req.max_risk_pct,
    )


# --- Telegram Endpoints ---
@app.get("/api/telegram/config")
def api_tg_get_config():
    return get_public_config()


@app.post("/api/telegram/config")
def api_tg_save_config(req: TelegramConfigRequest):
    existing = load_config()
    token = req.bot_token.strip() or existing["bot_token"]
    chat_id = req.chat_id.strip() or existing["chat_id"]
    return save_config(token, chat_id, req.auto_send)


@app.post("/api/telegram/detect")
def api_tg_detect(req: TelegramDetectRequest):
    try:
        return detect_chat_id(req.bot_token)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/telegram/test")
def api_tg_test(req: TelegramConfigRequest):
    try:
        res = send_message(
            "✅ <b>Road to Pro Trader — AI Desk Connected!</b>\n\n"
            "5 Agent (Scout, Chartist, Shariah & FA, News Sentinel, Risk Officer) "
            "sedia hantar briefing terus ke Telegram kau! 📈🕌",
            bot_token=req.bot_token,
            chat_id=req.chat_id,
        )
        if not res.get("ok"):
            raise HTTPException(status_code=400, detail=res.get("error", "Gagal hantar mesej."))
        return {"ok": True}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/telegram/send-briefing")
def api_tg_send_briefing():
    if not LAST_SCAN_CACHE:
        raise HTTPException(status_code=400, detail="Scan market dulu sebelum hantar briefing ke Telegram.")
    try:
        res = send_message(format_scan_briefing(LAST_SCAN_CACHE))
        if not res.get("ok"):
            raise HTTPException(status_code=400, detail=res.get("error", "Gagal hantar."))
        return {"ok": True}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/telegram/send-stock")
def api_tg_send_stock(req: TelegramSendStockRequest):
    if not LAST_SCAN_CACHE:
        raise HTTPException(status_code=400, detail="Scan market dulu.")
    sym = req.symbol.strip().upper()
    match = next((r for r in LAST_SCAN_CACHE.get("results", []) if r.get("symbol") == sym), None)
    if not match:
        raise HTTPException(status_code=404, detail=f"{sym} tiada dalam hasil scan terkini.")
    try:
        prefix = LAST_SCAN_CACHE.get("symbol_prefix", "$")
        res = send_message(format_single_stock_alert(match, prefix=prefix))
        if not res.get("ok"):
            raise HTTPException(status_code=400, detail=res.get("error", "Gagal hantar."))
        return {"ok": True}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- Journal Endpoints ---
@app.get("/api/journal")
def api_journal():
    return {
        "stats": get_journal_stats(),
        "trades": list_trades(),
    }


@app.post("/api/journal")
def api_log_trade(req: LogTradeRequest):
    if req.entry_price <= 0 or req.shares <= 0:
        raise HTTPException(status_code=400, detail="Entry price dan shares mesti > 0.")
    trade = log_trade(req.model_dump())
    return {"trade": trade, "stats": get_journal_stats()}


@app.post("/api/journal/{trade_id}/close")
def api_close_trade(trade_id: int, req: CloseTradeRequest):
    if req.exit_price <= 0:
        raise HTTPException(status_code=400, detail="Exit price mesti > 0.")
    updated = close_trade(trade_id, req.exit_price, req.notes)
    if not updated:
        raise HTTPException(status_code=404, detail="Trade tidak dijumpai.")
    return {"trade": updated, "stats": get_journal_stats()}


@app.delete("/api/journal/{trade_id}")
def api_delete_trade(trade_id: int):
    ok = delete_trade(trade_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Trade tidak dijumpai.")
    return {"deleted": True, "stats": get_journal_stats()}


# --- 24/7 Auto Paper-Trader Bot Endpoints ---
@app.get("/api/bot/status")
def api_bot_status():
    return BOT.get_status()


@app.post("/api/bot/config")
def api_bot_config(req: BotConfigRequest):
    BOT.update_config(req.model_dump(exclude_none=True))
    return BOT.get_status()


@app.post("/api/bot/start")
def api_bot_start():
    return BOT.start()


@app.post("/api/bot/stop")
def api_bot_stop():
    return BOT.stop()


@app.post("/api/bot/step")
def api_bot_step():
    return BOT.run_cycle()


@app.post("/api/bot/close/{trade_id}")
def api_bot_close_one(trade_id: int):
    return BOT.close_position(trade_id, reason="MANUAL CLOSE")


@app.post("/api/bot/close-all")
def api_bot_close_all():
    return BOT.close_all_positions(reason="CLOSE ALL")


@app.post("/api/bot/reset")
def api_bot_reset(req: BotResetRequest):
    return BOT.reset(req.starting_capital)


# --- Quant & Risk Lab Endpoints (100% RM0, Shariah Spot Long-Only) ---
@app.post("/api/quant/backtest")
def api_quant_backtest(req: BacktestRequest):
    if not req.symbol.strip():
        raise HTTPException(status_code=400, detail="Symbol is required.")
    return run_backtest_with_walkforward(
        symbol=req.symbol,
        market=req.market,
        style=req.style,
        period=req.period,
        capital=max(100.0, req.capital),
    )


@app.post("/api/quant/backtest-sweep")
def api_quant_backtest_sweep(req: BacktestSweepRequest):
    return sweep_watchlist_backtest(
        market=req.market,
        style=req.style,
        period=req.period,
        capital=max(100.0, req.capital),
    )


@app.post("/api/quant/hyperopt")
def api_quant_hyperopt(req: BacktestRequest):
    if not req.symbol.strip():
        raise HTTPException(status_code=400, detail="Symbol is required.")
    return run_hyperopt(
        symbol=req.symbol,
        market=req.market,
        style=req.style,
        period=req.period,
        capital=max(100.0, req.capital),
    )


@app.post("/api/quant/risk-xray")
def api_quant_risk_xray(req: RiskXrayRequest):
    return run_risk_xray(symbols=req.symbols or None)


@app.get("/api/quant/shadow-replay")
def api_quant_shadow_replay(source: str = "all"):
    return run_shadow_replay(source=source)


@app.get("/api/quant/cache-stats")
def api_quant_cache_stats():
    return get_cache_stats()


if __name__ == "__main__":
    print("Road to Pro Trader Cockpit V2 running at http://127.0.0.1:8055")
    uvicorn.run("server:app", host="127.0.0.1", port=8055, reload=False)
