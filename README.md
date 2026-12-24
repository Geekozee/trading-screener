# Trading Screener — 7-Agent Shariah AI Market Screener

An open-source, local-first **7-Agent AI Trading Screener** (Human-in-the-Loop, RM0 market data stack) built with Python, FastAPI, SQLite, and vanilla HTML/CSS/JS.

Built to screen **US Stocks (Shariah-focused)**, **Bursa Malaysia (SC Malaysia SAC Shariah)**, and **Crypto Spot**—plus an isolated, clearly labeled **Forex & Gold (Non-Syariah Trial)** tab strictly for indicator testing and observation.

## 7 Specialist AI Agents
1. **Scout (`agents/scout.py`)** — Multi-market 5m scanner with Min/Max price filtering and Relative Volume (RVOL).
2. **Chartist (`agents/chartist.py`)** — Full Technical Analysis (`VWAP`, `EMA 9/20/50`, `RSI 14`, `MACD`, `ATR 14`, Support/Resistance, Candlestick Patterns) + AI-drawn Supply/Demand Zones, Wick Rejections (`REJ ↑/↓`), Break Points (`BREAK ↑/↓`), and Trendlines.
3. **Shariah & Fundamental Officer (`agents/fundamental.py`)** — SC Malaysia SAC & AAOIFI Shariah pre-screening plus Valuation & Financial Health metrics (`Market Cap`, `P/E`, `P/B`, `Margin`, `ROE`, `Debt/MCap`, `FCF`).
4. **News Sentinel (`agents/sentinel.py`)** — Scans latest headlines and flags high-volatility catalysts.
5. **Risk Officer (`agents/risk_officer.py`)** — Position sizing, brokerage fee drag check, and local SQLite Paper Trading Journal (`journal.db`).
6. **Tactician Pricer (`agents/tactician_pricer.py`)** — Live 5m momentum check and exact predicted price targets (`SL`, `TP1`, `TP2`, `TP3`) with momentum-calibrated ETAs.
7. **Tactician Strategist (`agents/tactician.py`)** — Dual `BUY % | SELL %` probability split, definitive directional verdict, tight 5–10m entry timing, and pull-out/breakeven rules.

## Key Features
- **5-Second Live Price Ticker** (`/api/quotes`) auto-updating Entry, SL, TP1, TP2, and TP3 in real time.
- **Clean Minimalist Cockpit UI** — compact click-to-expand watchlist tiles + Performance Stat card.
- **Telegram Bot Alerts (`agents/telegram_bot.py`)** — 1-click briefings and single-setup alerts.

## Quick Start
```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python server.py
```
Then open **http://127.0.0.1:8055** (or double-click `start.bat` on Windows).

## Contributing & Add-Ons Welcome!
This project is open to **suggestions, new indicators, strategy modules, UI improvements, and add-ons**:
- **Have an idea or bug fix?** Open an **Issue** to discuss it.
- **Built an improvement or new agent?** Fork the repo and submit a **Pull Request (PR)**—all constructive contributions are welcome!

## Disclaimer
For educational, research, and paper-trading purposes only—not financial advice. Always double-check Shariah compliance tags against official lists (SC Malaysia SAC / Zoya / Moomoo Shariah) before placing real trades.
