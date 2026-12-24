"""
Agent 3: News Sentinel — Catalyst & Event Risk Checker
Pulls latest headlines from yfinance and flags high-volatility catalysts
(earnings, downgrades, offerings, regulatory/macro shocks) so the trader
doesn't walk blindly into a news trap.
"""

from __future__ import annotations

from typing import Any
import yfinance as yf


HIGH_RISK_KEYWORDS = [
    "earnings",
    "guidance",
    "offering",
    "sec ",
    "lawsuit",
    "probe",
    "downgrade",
    "plunge",
    "crash",
    "halted",
    "recall",
    "bankruptcy",
    "tariff",
    "fomc",
    "cpi",
    "layoff",
]

POSITIVE_KEYWORDS = [
    "upgrade",
    "beats",
    "record",
    "surge",
    "partnership",
    "deal",
    "approval",
    "rally",
    "buyback",
]


def _extract_headline(item: dict[str, Any]) -> dict[str, str]:
    """Support both legacy yfinance news dicts and new nested content schema."""
    content = item.get("content") if isinstance(item.get("content"), dict) else item
    title = str(content.get("title") or "").strip()

    provider = content.get("provider")
    if isinstance(provider, dict):
        publisher = str(provider.get("displayName") or "Market News")
    else:
        publisher = str(content.get("publisher") or "Market News")

    url_obj = content.get("canonicalUrl") or content.get("clickThroughUrl")
    if isinstance(url_obj, dict):
        link = str(url_obj.get("url") or "")
    else:
        link = str(content.get("link") or "")

    return {
        "title": title,
        "publisher": publisher,
        "link": link,
    }


def check_news_catalyst(symbol: str) -> dict[str, Any]:
    """Fetch top 3 recent headlines and score event/news risk."""
    try:
        ticker = yf.Ticker(symbol)
        raw_news = ticker.news or []
        headlines = []
        for item in raw_news[:5]:
            parsed = _extract_headline(item)
            if parsed["title"]:
                headlines.append(parsed)
            if len(headlines) >= 3:
                break

        if not headlines:
            return {
                "risk_level": "LOW",
                "catalyst_flag": "Tiada berita panas dikesan — fokus teknikal chart.",
                "headlines": [],
            }

        combined = " ".join(h["title"].lower() for h in headlines)
        high_hits = [kw for kw in HIGH_RISK_KEYWORDS if kw in combined]
        pos_hits = [kw for kw in POSITIVE_KEYWORDS if kw in combined]

        if len(high_hits) >= 2 or any(k in high_hits for k in ("earnings", "offering", "halted", "lawsuit", "crash")):
            risk_level = "HIGH"
            flag = f"AWAS News Risiko Tinggi ({', '.join(high_hits[:2])}) — volatiliti boleh menggila!"
        elif high_hits:
            risk_level = "MEDIUM"
            flag = f"Ada berita sensitif ({high_hits[0]}) — jaga Stop Loss ketat."
        elif pos_hits:
            risk_level = "LOW"
            flag = f"Sentimen berita positif ({pos_hits[0]}) — menyokong momentum buyer."
        else:
            risk_level = "LOW"
            flag = "Berita normal — tiada kejutan besar dikesan."

        return {
            "risk_level": risk_level,
            "catalyst_flag": flag,
            "headlines": headlines,
        }

    except Exception:
        return {
            "risk_level": "LOW",
            "catalyst_flag": "Tidak dapat tarik berita sekarang (sambung fokus chart).",
            "headlines": [],
        }
