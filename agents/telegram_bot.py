"""
Telegram Bot Integration for Road to Pro Trader
Sends formatted CEO Briefings & individual Shariah-compliant Trade Setup Cards
directly to ocenz's Telegram chat using standard Bot API (zero extra deps).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
import html
import json
import urllib.request
import urllib.error


CONFIG_PATH = Path(__file__).resolve().parent.parent / "telegram_config.json"


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        return {"bot_token": "", "chat_id": "", "auto_send": False}
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return {
            "bot_token": str(data.get("bot_token", "")).strip(),
            "chat_id": str(data.get("chat_id", "")).strip(),
            "auto_send": bool(data.get("auto_send", False)),
        }
    except Exception:
        return {"bot_token": "", "chat_id": "", "auto_send": False}


def save_config(bot_token: str, chat_id: str, auto_send: bool = False) -> dict[str, Any]:
    cfg = {
        "bot_token": bot_token.strip(),
        "chat_id": chat_id.strip(),
        "auto_send": bool(auto_send),
    }
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return get_public_config()


def get_public_config() -> dict[str, Any]:
    cfg = load_config()
    token = cfg["bot_token"]
    masked = (f"{token[:8]}...{token[-4:]}" if len(token) > 14 else ("***" if token else ""))
    return {
        "configured": bool(token and cfg["chat_id"]),
        "has_token": bool(token),
        "token_masked": masked,
        "chat_id": cfg["chat_id"],
        "auto_send": cfg["auto_send"],
    }


def _tg_request(bot_token: str, method: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"https://api.telegram.org/bot{bot_token.strip()}/{method}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Telegram API error ({e.code}): {body[:200]}") from e
    except Exception as e:
        raise RuntimeError(f"Gagal hubungi Telegram: {e}") from e


def detect_chat_id(bot_token: str) -> dict[str, Any]:
    """Read getUpdates to auto-detect the user's chat_id after they send /start to their bot."""
    token = bot_token.strip() or load_config()["bot_token"]
    if not token:
        return {"ok": False, "error": "Masukkan Bot Token dari @BotFather dulu."}

    res = _tg_request(token, "getUpdates")
    updates = res.get("result", [])
    for upd in reversed(updates):
        msg = upd.get("message") or upd.get("edited_message") or upd.get("channel_post")
        if msg and msg.get("chat"):
            chat = msg["chat"]
            return {
                "ok": True,
                "chat_id": str(chat["id"]),
                "username": chat.get("username") or chat.get("first_name") or "User",
            }
    return {
        "ok": False,
        "error": "Tiada mesej dikesan. Buka bot kau di Telegram, tekan START atau hantar 'hi', lepas tu klik Auto-Detect sekali lagi.",
    }


def send_message(text_html: str, bot_token: str = "", chat_id: str = "") -> dict[str, Any]:
    cfg = load_config()
    token = bot_token.strip() or cfg["bot_token"]
    cid = chat_id.strip() or cfg["chat_id"]
    if not token or not cid:
        return {"ok": False, "error": "Telegram belum disambung. Masukkan Bot Token & Chat ID di tetapan Telegram."}

    res = _tg_request(
        token,
        "sendMessage",
        {
            "chat_id": cid,
            "text": text_html,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
    )
    return {"ok": bool(res.get("ok")), "result": res.get("result")}


def _fmt_num(val: Any) -> str:
    try:
        v = float(val)
        if v >= 100:
            return f"{v:.2f}"
        if v >= 1:
            return f"{v:.3f}"
        return f"{v:.5f}"
    except Exception:
        return "-"


def _format_strategy_picks_block(scan_data: dict[str, Any], prefix: str) -> list[str]:
    picks = scan_data.get("style_picks") or {}
    if not any(picks.get(k) for k in ("scalp", "day", "swing", "position")):
        return []
    meta = [
        ("scalp", "⚡ Scalp (5m)"),
        ("day", "☀️ Day (1h)"),
        ("swing", "🌊 Swing (1D)"),
        ("position", "🏔️ Position (1D/1W)"),
    ]
    out = ["🧭 <b>STRATEGY MANAGERS (Top BUY):</b>"]
    for key, label in meta:
        items = picks.get(key) or []
        if not items:
            out.append(f"• {label}: <i>Tiada setup BUY</i>")
            continue
        chips = []
        for it in items[:3]:
            sym = html.escape(str(it.get("symbol", "")))
            conf = int(it.get("confidence", 0))
            tp1 = _fmt_num(it.get("tp1"))
            sl = _fmt_num(it.get("sl"))
            chips.append(f"<b>{sym}</b> ({conf}% • SL {prefix}{sl} / TP1 {prefix}{tp1})")
        out.append(f"• {label}: " + ", ".join(chips))
    out.append("")
    return out


def _format_strategy_managers_item(strategy: dict[str, Any] | None, prefix: str) -> list[str]:
    if not strategy or not strategy.get("managers"):
        return []
    council = strategy.get("council") or {}
    c_label = html.escape(str(council.get("label", "-")))
    c_note = html.escape(str(council.get("note", "")))
    out = [
        f"🧭 <b>Strategy Managers — Council: {c_label}</b>",
        f"<i>{c_note}</i>",
    ]
    for m in strategy["managers"]:
        icon = html.escape(str(m.get("icon", "")))
        name = html.escape(str(m.get("name", "")).replace(" Manager", ""))
        tf = html.escape(str(m.get("timeframe", "")))
        stance = html.escape(str(m.get("stance", "-")))
        conf = int(m.get("confidence", 0))
        tag = f"<b>{stance}{f' {conf}%' if conf else ''}</b>"
        plan = m.get("plan")
        if plan:
            out.append(
                f"• {icon} {name} ({tf}): {tag} | E {prefix}{_fmt_num(plan.get('entry'))} • SL {prefix}{_fmt_num(plan.get('sl'))} • TP1 {prefix}{_fmt_num(plan.get('tp1'))} ({plan.get('rr1')}R)"
            )
        else:
            trig = html.escape(str(m.get("trigger") or m.get("headline") or "-"))
            out.append(f"• {icon} {name} ({tf}): {tag} — {trig[:90]}")
    out.append("")
    return out


def format_scan_briefing(scan_data: dict[str, Any]) -> str:
    """Format the 7-Agent + 4 Strategy Managers scan into a crisp, scannable Telegram briefing."""
    prefix = html.escape(str(scan_data.get("symbol_prefix", "$")))
    market_label = html.escape(str(scan_data.get("market_label", "Market")))
    scanned_at = html.escape(str(scan_data.get("scanned_at", "")))
    ceo_summary = html.escape(str(scan_data.get("ceo_summary", "")))

    lines = [
        f"📈 <b>ROAD TO PRO TRADER — AI DESK</b>",
        f"<i>{market_label} • {scanned_at}</i>",
        "",
        f"🎯 <b>CEO Briefing:</b> {ceo_summary}",
        "",
    ]

    lines.extend(_format_strategy_picks_block(scan_data, prefix))

    results = scan_data.get("results", [])
    top_picks = [r for r in results if r.get("ok") and r.get("grade") in ("A+", "B")][:5]

    if not top_picks:
        lines.append("🛡️ Tiada calon A+ / B yang patuh Syariah sekarang. Jaga modal — NO TRADE pun WIN!")
    else:
        lines.append("🔥 <b>CALON PATUH SYARIAH TERBAIK:</b>")
        for r in top_picks:
            sym = html.escape(str(r["symbol"]))
            grade = html.escape(str(r["grade"]))
            s = r.get("scout", {})
            c = r.get("chartist", {})
            ta = c.get("ta_details", {})
            f = r.get("fundamental", {})
            rp = r.get("risk_plan", {})
            n = r.get("sentinel", {})

            price = s.get("last_price", 0)
            chg = s.get("change_pct", 0)
            vwap = c.get("vwap", 0)
            rsi = ta.get("rsi14", "-")
            shariah = html.escape(str(f.get("shariah_status", "-")))
            fa_rating = html.escape(str(f.get("fa_rating", "-")))

            lines.append(
                f"\n• <b>{sym}</b> [{grade}] — {prefix}{price:.2f} ({chg:+.2f}%) | RVOL {s.get('rvol', 0)}x"
            )
            lines.append(
                f"  🕌 Syariah: <b>{shariah}</b> | FA: {fa_rating}"
            )
            lines.append(
                f"  📊 VWAP {prefix}{vwap:.2f} | RSI {rsi} | {html.escape(str(ta.get('macd_label', '-')))}"
            )
            if rp.get("valid"):
                lines.append(
                    f"  🎯 Plan: <b>{rp['shares']} sh</b> | SL {prefix}{rp['stop_loss']:.2f} | TP {prefix}{rp['take_profit']:.2f} (1:{rp['rr_ratio']})"
                )
            tac = r.get("tactician", {})
            if tac.get("action_label"):
                lines.append(
                    f"  ⏱️ Tactician ({tac.get('confidence_pct', 0)}%): <b>{html.escape(str(tac['action_label']))}</b> | Zon: {html.escape(str(tac.get('entry_zone', '-')))}"
                )
            strat = r.get("strategy") or {}
            if strat.get("managers"):
                co = html.escape(str((strat.get("council") or {}).get("label", "-")))
                brief_m = " • ".join(
                    f"{m.get('icon', '')}{str(m.get('key', ''))[:2].title()}:{m.get('stance', '-')}"
                    for m in strat["managers"]
                )
                lines.append(f"  🧭 Council [{co}]: {html.escape(brief_m)}")
            lines.append(
                f"  📰 News [{html.escape(str(n.get('risk_level', 'LOW')))}]: {html.escape(str(n.get('catalyst_flag', '-')))}"
            )

    lines.append("\n<i>⚠️ Semak chart 5m Moomoo & tag Syariah sebelum tekan Buy. Human-in-the-loop!</i>")
    return "\n".join(lines)


def format_single_stock_alert(item: dict[str, Any], prefix: str = "$") -> str:
    """Format one detailed stock analysis (TA + FA + Shariah + Risk Plan) for Telegram."""
    p = html.escape(prefix)
    sym = html.escape(str(item.get("symbol", "")))
    grade = html.escape(str(item.get("grade", "")))
    s = item.get("scout", {})
    c = item.get("chartist", {})
    ta = c.get("ta_details", {})
    f = item.get("fundamental", {})
    m = f.get("metrics", {})
    rp = item.get("risk_plan", {})
    n = item.get("sentinel", {})

    lines = [
        f"⚡ <b>SETUP ALERT: {sym} [{grade}]</b>",
        f"Harga: <b>{p}{s.get('last_price', 0):.2f}</b> ({s.get('change_pct', 0):+.2f}%) | RVOL {s.get('rvol', 0)}x",
        "",
        f"🕌 <b>Syariah:</b> {html.escape(str(f.get('shariah_status', '-')))}",
        f"<i>{html.escape(str(f.get('shariah_note', '')))}</i>",
        "",
        f"📊 <b>Technical Analysis (5m):</b>",
        f"• VWAP: {p}{c.get('vwap', 0):.2f} ({c.get('dist_from_vwap_pct', 0):+.2f}%)",
        f"• EMA9/20/50: {ta.get('ema9', 0):.2f} / {ta.get('ema20', 0):.2f} / {ta.get('ema50', 0):.2f}",
        f"• RSI(14): {ta.get('rsi14', '-')} — {html.escape(str(ta.get('rsi_label', '')))}",
        f"• MACD: {html.escape(str(ta.get('macd_label', '-')))}",
        f"• Support / Resist: {p}{ta.get('support', 0):.2f} / {p}{ta.get('resistance', 0):.2f}",
        f"• Pattern: {html.escape(str(ta.get('pattern', '-')))}",
        "",
        f"🏢 <b>Fundamental ({html.escape(str(f.get('fa_rating', '-')))}):</b>",
        f"• Cap: {html.escape(str(m.get('market_cap', 'N/A')))} | P/E: {html.escape(str(m.get('pe_trailing', 'N/A')))} | P/B: {html.escape(str(m.get('pb_ratio', 'N/A')))}",
        f"• Rev Growth: {html.escape(str(m.get('revenue_growth', 'N/A')))} | Margin: {html.escape(str(m.get('profit_margin', 'N/A')))} | ROE: {html.escape(str(m.get('roe', 'N/A')))}",
        f"• Debt/MCap: {html.escape(str(m.get('debt_to_mcap', 'N/A')))} | FCF: {html.escape(str(m.get('free_cash_flow', 'N/A')))}",
        "",
    ]

    if rp.get("valid"):
        lines.extend(
            [
                f"🛡️ <b>Risk Officer Plan:</b>",
                f"• Shares: <b>{rp['shares']}</b> (Kos {p}{rp['position_cost']})",
                f"• Stop Loss: <b>{p}{rp['stop_loss']:.2f}</b> (-{rp['max_loss_pct']}% / -{p}{rp['max_loss_amt']})",
                f"• Take Profit: <b>{p}{rp['take_profit']:.2f}</b> (+{rp['target_profit_pct']}% / +{p}{rp['target_profit_amt']})",
                f"• Fee Est: {p}{rp['est_fee_roundtrip']} | R:R 1:{rp['rr_ratio']}",
                "",
            ]
        )

    tac = item.get("tactician", {})
    tb = tac.get("time_budget", {})
    if tac.get("action_label"):
        pips_only = bool(tac.get("pips_mode"))
        tp1_line = f"{p}{tac.get('tp1', 0)} ({tac.get('tp1_move', '+50 pips')}) • {tb.get('tp1_eta', '-')}" if pips_only else f"{p}{tac.get('tp1', 0)} (+{tac.get('tp1_move', '-')}) • {tb.get('tp1_eta', '-')}"
        tp2_line = f"{p}{tac.get('tp2', 0)} ({tac.get('tp2_move', '+100 pips')}) • {tb.get('tp2_eta', '-')}" if pips_only else f"{p}{tac.get('tp2', 0)} (+{tac.get('tp2_move', '-')}) • {tb.get('tp2_eta', '-')}"
        tp3_line = f"{p}{tac.get('tp3', 0)} ({tac.get('tp3_move', '+150 pips')}) • {tb.get('tp3_eta', '-')}" if pips_only else f"{p}{tac.get('tp3', 0)} (+{tac.get('tp3_move', '-')}) • {tb.get('tp3_eta', '-')}"
        sl_line = f"{p}{tac.get('hard_sl', 0)} ({tac.get('sl_move', '-40 pips')}) • {tb.get('sl_time_stop', '-')}" if pips_only else f"{p}{tac.get('hard_sl', 0)} (-{tac.get('sl_move', '-')}) • {tb.get('sl_time_stop', '-')}"
        lines.extend(
            [
                f"⏱️ <b>Tactician — {html.escape(str(tac.get('direction', 'WAIT')))} | {html.escape(str(tac['action_label']))} ({tac.get('confidence_pct', 0)}%):</b>",
                f"• Targets: <b>{html.escape(str(tac.get('pips_summary', '-')))}</b>",
                f"• Entry Wait: {html.escape(str(tb.get('entry_wait', '-')))}",
                f"• TP1: {html.escape(str(tp1_line))}",
                f"• TP2: {html.escape(str(tp2_line))}",
                f"• TP3: {html.escape(str(tp3_line))}",
                f"• Stop Loss: {html.escape(str(sl_line))}",
                "",
            ]
        )

    lines.extend(_format_strategy_managers_item(item.get("strategy"), p))

    lines.append(f"📰 <b>News [{html.escape(str(n.get('risk_level', 'LOW')))}]:</b> {html.escape(str(n.get('catalyst_flag', '-')))}")
    return "\n".join(lines)
