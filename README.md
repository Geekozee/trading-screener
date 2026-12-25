# Trading Screener — Shariah AI Market Desk & Quant Risk Lab

An open-source, local-first, **RM0** Shariah-compliant trading & portfolio risk workbench built with Python, FastAPI, SQLite, `pandas`, `numpy`, and vanilla HTML/CSS/JS — **zero paid APIs and zero LLM credit burn**.

Screens **US Stocks (Shariah-focused)**, **Bursa Malaysia (SC Malaysia SAC Shariah)**, and **Crypto Spot (Utility Only)** — plus an isolated **Forex & Gold (Non-Syariah Trial)** tab strictly for indicator observation.

## Screenshots

### AI Trading Desk, 4 Strategy Managers & Auto Paper-Bot
![AI Trading Desk Cockpit](assets/cockpit-overview.png)

### Quant & Risk Lab (VaR / CVaR Risk X-Ray, Drawdown Episodes & Shariah Guardrails)
![Quant and Risk Lab Risk X-Ray](assets/quant-risk-xray.png)

---

## Architecture

### 7 Core Specialist Agents
1. **Scout (`agents/scout.py`)** — Multi-market 5m scanner (~20+ active assets per market) with Min/Max price presets and Relative Volume (RVOL).
2. **Chartist (`agents/chartist.py`)** — Full Technical Analysis (`VWAP`, `EMA 9/20/50`, `RSI 14`, `MACD`, `ATR 14`, Support/Resistance, Candlestick Patterns) + AI-drawn Supply/Demand zones, wick rejections, and trendlines.
3. **Shariah & Fundamental Officer (`agents/fundamental.py`)** — SC Malaysia SAC & AAOIFI Shariah pre-screening plus Valuation & Financial Health metrics (`Market Cap`, `P/E`, `P/B`, `Margin`, `ROE`, `Debt/MCap`, `FCF`).
4. **News Sentinel (`agents/sentinel.py`)** — Scans latest headlines and flags high-volatility catalysts.
5. **Risk Officer (`agents/risk_officer.py`)** — Position sizing, brokerage fee drag check, and local SQLite Paper Trading Journal (`journal.db`).
6. **Tactician Pricer (`agents/tactician_pricer.py`)** — Live 5m momentum check and predicted price targets (`SL`, `TP1`, `TP2`, `TP3`) with momentum-calibrated ETAs.
7. **Tactician Strategist (`agents/tactician.py`)** — Dual `BUY % | SELL %` probability split, directional verdict, entry timing, and breakeven rules.

### 4 Strategy Managers + Council (`agents/strategy_managers.py`)
Every asset is evaluated independently across 4 timeframes with its own Entry/SL/TP plan and risk budget:
- **⚡ Scalp Manager (`5m`)** — 5–30 min hold, `0.5%` risk
- **☀️ Day Trade Manager (`1h`)** — 1–6 hr hold (flat by close), `1.0%` risk
- **🌊 Swing Manager (`1D`)** — 3–15 day hold, `1.5%` risk
- **🏔️ Position Manager (`1D / 1W`)** — 2–12 month trend investing, `2.0%` risk

### 24/7 Auto Paper-Trading Bot & Risk Guardrails (`agents/auto_trader.py`, `agents/market_regime.py`)
- **Market Regime & Exposure Coach:** Evaluates `SPY/QQQ`, `^KLSE`, and `BTC-USD` to set `RISK-ON 100%` / `CAUTION 50%` / `DEFENSIVE 0%` exposure caps.
- **Smart Exit Manager (Spot Long-Only):** Auto-moves SL to Breakeven at `+1R`, trails winners upward, and applies intraday Time-Stops.
- **30-Day Correlation Guardrail (`< 0.80`):** Prevents stacking correlated positions (e.g. multiple altcoins moving in lockstep).
- **Daily Loss Kill-Switch:** Auto-pauses new entries if daily drawdown hits the configured limit (default `-3%`).
- **Devil's Advocate ("Why This Could Fail"):** Flags regime headwinds, fee drag, thin volume, overextension, and higher-timeframe conflicts on every expanded card.

### Quant & Risk Lab (Pure Python, RM0)
- **Backtest + Walk-Forward & Watchlist Sweeper (`agents/backtester.py`):** 1–3y historical spot backtest with fees + slippage, Buy-and-Hold comparison, and 70/30 In-Sample vs Out-of-Sample stability check across single tickers or entire watchlists.
- **Risk X-Ray (`agents/risk_analytics.py`):** 95%/99% Historical VaR & CVaR, Sharpe/Sortino, Top 5 Drawdown Episodes, Per-Holding Volatility Contribution, and 1-click Markdown Risk Report export.
- **Shadow Account Replay (`agents/shadow_replay.py`):** Replays closed `journal.db` trades against strict SL/TP execution to quantify discipline gaps.
- **Local OHLCV Cache + Free Fallback (`agents/data_cache.py`):** Local SQLite cache (`cache/ohlcv_cache.db`) with `yfinance → Binance Spot → OKX Spot → stale cache` fallback.

---

## Quick Start
```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python server.py
```
Then open **http://127.0.0.1:8055** (or double-click `start.bat` on Windows).

---

## Contributing & Add-Ons Welcome
- **Idea or bug fix?** Open an **Issue**.
- **New indicator, Shariah screener source, or risk metric?** Fork and submit a **Pull Request**.

## Disclaimer
For educational, research, and paper-trading purposes only — **not financial advice**. Always verify Shariah compliance tags against official lists (SC Malaysia SAC / Zoya / Moomoo Shariah) before placing real trades.
