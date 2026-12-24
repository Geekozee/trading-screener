"""
Agent 5: Fundamental & Shariah Officer
Performs:
1. Shariah Pre-Screening (AAOIFI / SC Malaysia SAC style):
   - Business activity filter (blocks conventional banks, insurance, gambling,
     alcohol, tobacco, pork, adult, weapons, conventional credit/brokerage).
   - Financial ratio check: Debt / Market Cap < 30% and Cash / Market Cap < 30%.
   - Explicit whitelist for known SC-certified Islamic Finance counters (e.g. BIMB 5258.KL).
2. Full Fundamental Analysis:
   - Valuation: Market Cap, Trailing P/E, Forward P/E, P/B, 52W Range
   - Growth & Profitability: Revenue Growth YoY, Profit Margin, ROE, EPS
   - Financial Health: Debt/Equity, Current Ratio, Free Cash Flow
"""

from __future__ import annotations

from typing import Any
import math
import yfinance as yf


# Known SC Malaysia SAC Shariah-compliant Bursa counters (Islamic finance & verified liquid Shariah stocks)
# Note: SC Malaysia SAC excludes Islamic financing (Sukuk/Murabahah) & Islamic deposits from the 33% asset ratio.
ISLAMIC_FINANCE_WHITELIST = {
    "5258.KL",  # Bank Islam Malaysia Berhad (BIMB)
    "6139.KL",  # Syarikat Takaful Malaysia Keluarga Berhad
}

SC_MALAYSIA_SHARIAH_VERIFIED = {
    "5258.KL",  # Bank Islam
    "6139.KL",  # Takaful Malaysia
    "5296.KL",  # MR D.I.Y.
    "7153.KL",  # Kossan Rubber
    "5236.KL",  # Matrix Concepts
    "5168.KL",  # Hartalega
    "0249.KL",  # LGMS
    "7113.KL",  # Top Glove
    "5248.KL",  # Bermaz Auto
    "0083.KL",  # Notion VTec
    "5148.KL",  # UEM Sunrise
    "0259.KL",  # SNS Network
    "0172.KL",  # OCK Group
    "7106.KL",  # Supermax
    "0166.KL",  # Inari Amertron
    "5183.KL",  # Petronas Chemicals
    "5347.KL",  # Tenaga Nasional
    "5225.KL",  # IHH Healthcare
    "5681.KL",  # Petronas Dagangan
    "5285.KL",  # SD Guthrie
}

# Known non-Shariah industries / sectors (conventional finance & haram activities)
BLOCKED_INDUSTRY_KEYWORDS = [
    "banks -",
    "banks—",
    "banking",
    "insurance",
    "credit services",
    "mortgage",
    "capital markets",
    "asset management",
    "financial data",
    "gambling",
    "casino",
    "resorts & casinos",
    "beverages - brewers",
    "beverages - wineries",
    "distilleries",
    "alcohol",
    "tobacco",
    "aerospace & defense",
    "adult",
    "pork",
]

# Known SC-regulated / major utility crypto assets (Spot only!)
SHARIAH_REVIEWED_CRYPTO = {"BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD", "LINK-USD", "ADA-USD", "AVAX-USD", "DOT-USD", "LTC-USD", "ATOM-USD", "NEAR-USD", "XLM-USD", "ALGO-USD", "HBAR-USD"}
MEME_OR_HIGH_GHARAR_CRYPTO = {"DOGE-USD", "SHIB-USD", "PEPE-USD", "WIF-USD", "FLOKI-USD"}


def _num(val: Any) -> float | None:
    try:
        if val is None:
            return None
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return None


def _fmt_cap(val: float | None, prefix: str = "$") -> str:
    if val is None or val <= 0:
        return "N/A"
    if val >= 1e12:
        return f"{prefix}{val / 1e12:.2f}T"
    if val >= 1e9:
        return f"{prefix}{val / 1e9:.2f}B"
    if val >= 1e6:
        return f"{prefix}{val / 1e6:.1f}M"
    return f"{prefix}{val:,.0f}"


def _fmt_pct(val: float | None) -> str:
    if val is None:
        return "N/A"
    return f"{val * 100:.1f}%"


def _fmt_ratio(val: float | None, suffix: str = "x") -> str:
    if val is None:
        return "N/A"
    return f"{val:.2f}{suffix}"


def analyze_fundamentals_and_shariah(symbol: str, market: str = "us_scalp") -> dict[str, Any]:
    """Run Shariah pre-screening and pull full fundamental metrics from yfinance."""
    sym = symbol.strip().upper()
    prefix = "RM" if market == "bursa" or sym.endswith(".KL") else "$"

    # Forex & Gold Trial Tab (explicitly labeled NON-SYARIAH TRIAL ONLY — observation only!)
    if market == "forex_trial" or sym in ("GC=F", "SI=F", "XAUUSD", "XAUUSD=X") or sym.endswith("=X"):
        return _analyze_forex_trial_shariah(sym)

    # Crypto path (no corporate balance sheet — evaluate Spot-only & utility status)
    if market == "crypto" or sym.endswith("-USD"):
        return _analyze_crypto_shariah(sym)

    try:
        info = yf.Ticker(sym).info or {}
    except Exception:
        info = {}

    company_name = str(info.get("shortName") or info.get("longName") or sym)
    sector = str(info.get("sector") or "N/A")
    industry = str(info.get("industry") or "N/A")

    mcap = _num(info.get("marketCap"))
    total_debt = _num(info.get("totalDebt"))
    total_cash = _num(info.get("totalCash"))
    pe_trailing = _num(info.get("trailingPE"))
    pe_forward = _num(info.get("forwardPE"))
    pb_ratio = _num(info.get("priceToBook"))
    eps = _num(info.get("trailingEps"))
    rev_growth = _num(info.get("revenueGrowth"))
    profit_margin = _num(info.get("profitMargins"))
    roe = _num(info.get("returnOnEquity"))
    debt_to_equity = _num(info.get("debtToEquity"))
    current_ratio = _num(info.get("currentRatio"))
    fcf = _num(info.get("freeCashflow"))
    w52_high = _num(info.get("fiftyTwoWeekHigh"))
    w52_low = _num(info.get("fiftyTwoWeekLow"))

    # --- 1. SHARIAH PRE-SCREEN (SC Malaysia SAC for .KL / AAOIFI for US) ---
    is_bursa = market == "bursa" or sym.endswith(".KL")
    is_islamic_whitelist = sym in ISLAMIC_FINANCE_WHITELIST
    is_sc_verified = sym in SC_MALAYSIA_SHARIAH_VERIFIED
    sec_ind_text = f"{sector} {industry}".lower()
    blocked_hit = None
    if not is_islamic_whitelist:
        for kw in BLOCKED_INDUSTRY_KEYWORDS:
            if kw in sec_ind_text:
                blocked_hit = kw
                break

    debt_mcap_pct = round((total_debt / mcap) * 100.0, 1) if (total_debt is not None and mcap and mcap > 0) else None
    cash_mcap_pct = round((total_cash / mcap) * 100.0, 1) if (total_cash is not None and mcap and mcap > 0) else None

    shariah_checks = []
    if is_islamic_whitelist:
        shariah_checks.append(
            {"label": "Aktiviti Perniagaan", "passed": True, "detail": "Institusi Kewangan Islam (Senarai SAC SC Malaysia)"}
        )
    elif blocked_hit:
        shariah_checks.append(
            {"label": "Aktiviti Perniagaan", "passed": False, "detail": f"Sektor/Industri bukan patuh Syariah ({industry})"}
        )
    else:
        shariah_checks.append(
            {"label": "Aktiviti Perniagaan", "passed": True, "detail": f"Halal core sector ({sector} / {industry})"}
        )

    if is_sc_verified and blocked_hit is None:
        debt_ok = True
        cash_ok = True
        shariah_checks.append(
            {
                "label": "Standard SAC SC Malaysia",
                "passed": True,
                "detail": f"Kaunter tersenarai Patuh Syariah SC (Hutang/MCap kasar {debt_mcap_pct or 0}% — pembiayaan Islam dikecualikan SC)",
            }
        )
        shariah_checks.append(
            {
                "label": "Deposit & Tunai (SC)",
                "passed": True,
                "detail": f"Tunai/MCap kasar {cash_mcap_pct or 0}% (akaun/deposit Islam dikecualikan had 33% SC)",
            }
        )
    else:
        if debt_mcap_pct is not None:
            debt_ok = debt_mcap_pct < 33.0
            debt_detail = f"Hutang / Market Cap = {debt_mcap_pct}% (Had <33%)"
        else:
            debt_ok = None
            debt_detail = "Data hutang tiada — semak di Zoya / Moomoo Shariah"

        shariah_checks.append({"label": "Nisbah Hutang (<33%)", "passed": debt_ok, "detail": debt_detail})

        if cash_mcap_pct is not None:
            cash_ok = cash_mcap_pct < 33.0
            cash_detail = f"Tunai / Market Cap = {cash_mcap_pct}% (Had <33%)"
        else:
            cash_ok = None
            cash_detail = "Data tunai tiada — semak di Zoya / SC"

        shariah_checks.append({"label": "Nisbah Tunai/Faedah (<33%)", "passed": cash_ok, "detail": cash_detail})

    # Determine Shariah verdict
    if blocked_hit is not None:
        shariah_status = "NON-SHARIAH"
        shariah_note = f"BLOCKED: Aktiviti teras bukan patuh Syariah ({industry}). Jangan trade!"
    elif is_sc_verified:
        shariah_status = "SHARIAH PASS"
        shariah_note = "Patuh Syariah (SC Malaysia SAC). Tetap sahkan tag [S] di Moomoo / kemas kini SC Mei & Nov."
    elif (debt_ok is False or cash_ok is False) and not is_bursa:
        shariah_status = "NON-SHARIAH"
        shariah_note = "BLOCKED: Nisbah hutang/tunai faedah melebihi had AAOIFI (<33% Market Cap). Jangan trade!"
    elif (debt_ok is False or cash_ok is False) and is_bursa:
        shariah_status = "REVIEW"
        shariah_note = "Aktiviti halal, tapi hutang/tunai kasar >33% MCap. Untuk Bursa MY, SC kecualikan pembiayaan/deposit Islam — wajib semak tag [S] di Moomoo/SC!"
    elif debt_ok is True and cash_ok is True:
        shariah_status = "SHARIAH PASS"
        shariah_note = "Lulus pre-screen Syariah (AAOIFI/SC). Tetap sahkan tag Syariah di Moomoo / Zoya sebelum duit sebenar."
    else:
        shariah_status = "REVIEW"
        shariah_note = "Aktiviti bisnes ok, tapi nisbah kewangan tak lengkap — wajib semak di Zoya / Musaffa / Senarai SC dulu."

    # --- 2. FUNDAMENTAL QUALITY VERDICT ---
    fa_points = 0
    fa_notes = []

    if profit_margin is not None:
        if profit_margin >= 0.15:
            fa_points += 2
            fa_notes.append(f"Margin untung kuat ({profit_margin*100:.1f}%)")
        elif profit_margin > 0:
            fa_points += 1
            fa_notes.append(f"Syarikat untung ({profit_margin*100:.1f}%)")
        else:
            fa_notes.append(f"Syarikat masih rugi ({profit_margin*100:.1f}%) — scalp pendek je!")

    if rev_growth is not None:
        if rev_growth >= 0.15:
            fa_points += 2
            fa_notes.append(f"Jualan tumbuh laju (+{rev_growth*100:.1f}% YoY)")
        elif rev_growth > 0:
            fa_points += 1
        else:
            fa_notes.append(f"Jualan menyusut ({rev_growth*100:.1f}% YoY)")

    if pe_trailing is not None:
        if 0 < pe_trailing <= 25:
            fa_points += 1
            fa_notes.append(f"Valuasi P/E munasabah ({pe_trailing:.1f}x)")
        elif pe_trailing > 60:
            fa_notes.append(f"Valuasi P/E tinggi/mahal ({pe_trailing:.1f}x) — volatiliti laju")

    if current_ratio is not None and current_ratio >= 1.2:
        fa_points += 1

    if fa_points >= 4:
        fa_rating = "STRONG"
    elif fa_points >= 2:
        fa_rating = "MODERATE"
    else:
        fa_rating = "WEAK / SPECULATIVE"

    fa_summary = ". ".join(fa_notes) + "." if fa_notes else "Data fundamental terhad — fokus teknikal & risk ketat."

    return {
        "company_name": company_name,
        "sector": sector,
        "industry": industry,
        "shariah_status": shariah_status,
        "shariah_note": shariah_note,
        "shariah_checks": shariah_checks,
        "fa_rating": fa_rating,
        "fa_summary": fa_summary,
        "metrics": {
            "market_cap": _fmt_cap(mcap, prefix),
            "pe_trailing": _fmt_ratio(pe_trailing),
            "pe_forward": _fmt_ratio(pe_forward),
            "pb_ratio": _fmt_ratio(pb_ratio),
            "eps": f"{prefix}{eps:.2f}" if eps is not None else "N/A",
            "revenue_growth": _fmt_pct(rev_growth),
            "profit_margin": _fmt_pct(profit_margin),
            "roe": _fmt_pct(roe),
            "debt_to_equity": f"{debt_to_equity:.1f}%" if debt_to_equity is not None else "N/A",
            "debt_to_mcap": f"{debt_mcap_pct:.1f}%" if debt_mcap_pct is not None else "N/A",
            "current_ratio": _fmt_ratio(current_ratio),
            "free_cash_flow": _fmt_cap(fcf, prefix),
            "range_52w": (
                f"{prefix}{w52_low:.2f} – {prefix}{w52_high:.2f}"
                if (w52_low is not None and w52_high is not None)
                else "N/A"
            ),
        },
    }


def _analyze_forex_trial_shariah(sym: str) -> dict[str, Any]:
    """Explicit NON-SYARIAH Trial Only profile for Forex & Leveraged Gold observation."""
    try:
        info = yf.Ticker(sym).info or {}
    except Exception:
        info = {}
    w52_high = _num(info.get("fiftyTwoWeekHigh"))
    w52_low = _num(info.get("fiftyTwoWeekLow"))

    name_map = {
        "GC=F": "Gold / USD (XAUUSD)",
        "SI=F": "Silver / USD (XAGUSD)",
        "EURUSD=X": "EUR / USD",
        "GBPUSD=X": "GBP / USD",
        "USDJPY=X": "USD / JPY",
        "AUDUSD=X": "AUD / USD",
    }
    label = name_map.get(sym, sym)
    is_metal = sym in ("GC=F", "SI=F", "XAUUSD", "XAUUSD=X")

    return {
        "company_name": label,
        "sector": "Forex & Metals (NON-SYARIAH TRIAL)",
        "industry": "Precious Metal CFD/Futures" if is_metal else "Retail Spot Forex",
        "shariah_status": "NON-SYARIAH TRIAL",
        "shariah_note": "NON-SYARIAH (Trial Observation Only): Retail leveraged Forex & CFD Gold involve riba/swap and lack immediate spot qabd. Use this tab strictly for testing indicators & observing market movement — DO NOT enter with real money.",
        "shariah_checks": [
            {"label": "Status Syariah", "passed": False, "detail": "NON-SYARIAH — Tab percubaan / pemerhatian pergerakan market sahaja"},
            {"label": "Tujuan Tab Ini", "passed": True, "detail": "Uji ketepatan indicator & agent AI (bandingkan dengan MT5 / TradingView)"},
        ],
        "fa_rating": "MACRO / TRIAL ONLY",
        "fa_summary": "Driven by US Dollar (DXY), Fed interest rate expectations, CPI/NFP news, and global risk sentiment rather than company earnings.",
        "metrics": {
            "market_cap": "Macro Pair",
            "pe_trailing": "N/A (Macro)",
            "pe_forward": "N/A",
            "pb_ratio": "N/A",
            "eps": "N/A",
            "revenue_growth": "N/A",
            "profit_margin": "N/A",
            "roe": "N/A",
            "debt_to_equity": "Trial Only",
            "debt_to_mcap": "N/A",
            "current_ratio": "N/A",
            "free_cash_flow": "N/A",
            "range_52w": (
                f"{w52_low:,.4f} – {w52_high:,.4f}"
                if (w52_low is not None and w52_high is not None)
                else "N/A"
            ),
        },
    }


def _analyze_crypto_shariah(sym: str) -> dict[str, Any]:
    """Shariah & fundamental view for Spot Crypto assets."""
    try:
        info = yf.Ticker(sym).info or {}
    except Exception:
        info = {}

    mcap = _num(info.get("marketCap"))
    w52_high = _num(info.get("fiftyTwoWeekHigh"))
    w52_low = _num(info.get("fiftyTwoWeekLow"))

    if sym in MEME_OR_HIGH_GHARAR_CRYPTO:
        status = "NON-SHARIAH"
        note = "BLOCKED: Meme coin / spekulasi melampau (unsur gharar tinggi, tiada utiliti sebenar)."
        checks = [
            {"label": "Utiliti & Projek", "passed": False, "detail": "Meme coin — spekulasi semata-mata"},
            {"label": "Spot Only (Tanpa Leverage)", "passed": True, "detail": "Wajib beli spot, tiada futures/riba"},
        ]
    elif sym in SHARIAH_REVIEWED_CRYPTO:
        status = "SHARIAH PASS"
        note = "Aset digital utiliti utama (SC-recognized / major network). WAJIB SPOT SAHAJA — haram guna futures/leverage/margin/staking riba!"
        checks = [
            {"label": "Utiliti & Rangkaian", "passed": True, "detail": "Rangkaian utama dengan kes guna sebenar"},
            {"label": "Syarat Wajib", "passed": True, "detail": "SPOT SAHAJA (tiada leverage, futures atau faedah)"},
        ]
    else:
        status = "REVIEW"
        note = "Semak kertas putih & status Syariah (contoh: Sharlife / CryptoHalal / SC Malaysia) sebelum beli spot."
        checks = [
            {"label": "Status Utiliti", "passed": None, "detail": "Perlu semakan manual untuk elak projek riba/DeFi haram"},
            {"label": "Syarat Wajib", "passed": True, "detail": "SPOT SAHAJA (tiada leverage/futures)"},
        ]

    return {
        "company_name": str(info.get("name") or sym),
        "sector": "Digital Asset (Spot Only)",
        "industry": "Blockchain / Cryptocurrency",
        "shariah_status": status,
        "shariah_note": note,
        "shariah_checks": checks,
        "fa_rating": "UTILITY ASSET" if status == "SHARIAH PASS" else "SPECULATIVE",
        "fa_summary": "Aset kripto tiada P/E atau penyata untung syarikat — nilai bergantung pada kadar penggunaan rangkaian, kecairan & sentimen makro. Guna SPOT sahaja.",
        "metrics": {
            "market_cap": _fmt_cap(mcap, "$"),
            "pe_trailing": "N/A (Crypto)",
            "pe_forward": "N/A",
            "pb_ratio": "N/A",
            "eps": "N/A",
            "revenue_growth": "N/A",
            "profit_margin": "N/A",
            "roe": "N/A",
            "debt_to_equity": "0% (Spot)",
            "debt_to_mcap": "0%",
            "current_ratio": "N/A",
            "free_cash_flow": "N/A",
            "range_52w": (
                f"${w52_low:,.2f} – ${w52_high:,.2f}"
                if (w52_low is not None and w52_high is not None)
                else "N/A"
            ),
        },
    }
