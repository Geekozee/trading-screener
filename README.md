# Road to Pro Trader — 7-Agent Shariah AI Trading Desk

Local-first **7-Agent AI Trading Desk** (Human-in-the-Loop, RM0 data stack) built with Python, FastAPI, SQLite, and vanilla HTML/CSS/JS.

## 7 Specialist AI Agents
1. **Scout (`agents/scout.py`)** — Multi-market 5m scanner (US Shariah, Bursa Malaysia SC Shariah, Crypto Spot, plus a clearly separated Forex & Gold Non-Syariah Trial tab) with Min/Max price filtering and Relative Volume (RVOL).
2. **Chartist (`agents/chartist.py`)** — Full Technical Analysis (`VWAP`, `EMA 9/20/50`, `RSI 14`, `MACD`, `ATR 14`, Support/Resistance, Candlestick Patterns) plus AI-drawn Supply/Demand Zones, Wick Rejections (`REJ ↑/↓`), Break Points (`BREAK ↑/↓`), and Trendlines.
3. **Shariah & Fundamental Officer (`agents/fundamental.py`)** — SC Malaysia SAC & AAOIFI Shariah pre-screening plus Valuation & Financial Health metrics (`Market Cap`, `P/E`, `P/B`, `Margin`, `ROE`, `Debt/MCap`, `FCF`).
4. **News Sentinel (`agents/sentinel.py`)** — Scans latest headlines and flags high-volatility catalysts.
5. **Risk Officer (`agents/risk_officer.py`)** — Position sizer, brokerage fee drag check, and local SQLite Paper Trading Journal (`journal.db`).
6. **Tactician Pricer (`agents/tactician_pricer.py`)** — Live 5m momentum check and exact predicted price targets (`SL`, `TP1`, `TP2`, `TP3`) with honest ETAs.
7. **Tactician Strategist (`agents/tactician.py`)** — Dual `BUY % | SELL %` split, definitive directional verdict, tight 5–10m entry timing, and pull-out discipline.

## Extra Features
- **5-Second Live Price Ticker** (`/api/quotes`) auto-updating Entry, SL, TP1, TP2, and TP3 in real time.
- **Telegram Bot Integration (`agents/telegram_bot.py`)** for instant briefings and single-setup alerts.

## Quick Start
```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python server.py
```
Then open **http://127.0.0.1:8055** (or double-click `start.bat` on Windows).
