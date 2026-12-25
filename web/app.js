(() => {
  let currentMarket = "us_scalp";
  let currentPrefix = "$";
  let activeCloseTradeId = null;
  let lastScanResults = [];
  let toastTimer = null;
  let autoRefreshTimer = null;
  let countdownTimer = null;
  let livePriceTimer = null;
  let livePriceBusy = false;
  let nextRefreshAt = 0;
  let expandedSymbols = new Set();

  const $ = (id) => document.getElementById(id);

  function esc(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function safeUrl(url) {
    if (!url) return "";
    try {
      const parsed = new URL(url);
      if (parsed.protocol === "https:" || parsed.protocol === "http:") return parsed.href;
    } catch (_) {}
    return "";
  }

  function fmtPrice(val) {
    const n = Number(val || 0);
    if (n >= 100) return n.toFixed(2);
    if (n >= 1) return n.toFixed(3);
    return n.toFixed(4);
  }

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 2800);
  }

  async function copyValue(val, label) {
    try {
      await navigator.clipboard.writeText(String(val));
      showToast(`Copied ${label}: ${val}`);
    } catch (_) {
      showToast(`${label}: ${val}`);
    }
  }

  function updateSessionClock() {
    const now = new Date();
    const mytStr = now.toLocaleTimeString("en-MY", {
      timeZone: "Asia/Kuala_Lumpur",
      hour12: true,
      hour: "2-digit",
      minute: "2-digit",
    });
    const parts = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Kuala_Lumpur",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).formatToParts(now);
    const totalMin = Number(parts.find((p) => p.type === "hour")?.value ?? 0) * 60 + Number(parts.find((p) => p.type === "minute")?.value ?? 0);

    const pill = $("sessionPill");
    pill.classList.remove("golden", "danger");

    let tag = "MYT";
    if (totalMin >= 22 * 60 + 30 && totalMin < 22 * 60 + 35) {
      tag = "US Open • Wait 5m";
      pill.classList.add("danger");
    } else if (totalMin >= 22 * 60 + 35 && totalMin <= 23 * 60 + 30) {
      tag = "US Golden Hour";
      pill.classList.add("golden");
    } else if ((totalMin >= 9 * 60 && totalMin <= 12 * 60 + 30) || (totalMin >= 14 * 60 + 30 && totalMin <= 17 * 60)) {
      tag = "Bursa Live";
      pill.classList.add("golden");
    }
    $("sessionClock").textContent = `${mytStr} • ${tag}`;
  }

  function renderMiniChart(candles, annotations) {
    if (!candles || candles.length < 2) {
      return `<div class="muted center" style="padding:24px 0">No 5m data</div>`;
    }
    const W = 440;
    const H = 175;
    const padL = 6;
    const padR = 52;
    const padY = 16;

    let minP = Infinity;
    let maxP = -Infinity;
    for (const c of candles) {
      minP = Math.min(minP, c.l, c.vwap);
      maxP = Math.max(maxP, c.h, c.vwap);
    }
    if (annotations?.resistance_zone) maxP = Math.max(maxP, annotations.resistance_zone.high);
    if (annotations?.support_zone) minP = Math.min(minP, annotations.support_zone.low);

    const range = Math.max(maxP - minP, 0.0001);
    const yOf = (p) => padY + ((maxP - p) / range) * (H - padY * 2);

    const plotW = W - padL - padR;
    const step = plotW / candles.length;
    const barW = Math.max(3, step * 0.56);
    const xOf = (i) => padL + i * step + step / 2;

    const overlays = [];
    if (annotations?.resistance_zone) {
      const rz = annotations.resistance_zone;
      const yTop = yOf(rz.high);
      const yBot = yOf(rz.low);
      overlays.push(
        `<rect x="${padL}" y="${yTop.toFixed(1)}" width="${plotW}" height="${Math.max(4, yBot - yTop).toFixed(1)}" fill="rgba(239, 68, 68, 0.16)" stroke="rgba(239, 68, 68, 0.45)" stroke-dasharray="3,3" stroke-width="0.9" />`,
        `<text x="${(padL + plotW + 4).toFixed(1)}" y="${(yTop + 8).toFixed(1)}" fill="#fca5a5" font-size="8" font-weight="700">RES ${fmtPrice(rz.high)}</text>`
      );
    }
    if (annotations?.support_zone) {
      const sz = annotations.support_zone;
      const yTop = yOf(sz.high);
      const yBot = yOf(sz.low);
      overlays.push(
        `<rect x="${padL}" y="${yTop.toFixed(1)}" width="${plotW}" height="${Math.max(4, yBot - yTop).toFixed(1)}" fill="rgba(34, 197, 94, 0.15)" stroke="rgba(34, 197, 94, 0.45)" stroke-dasharray="3,3" stroke-width="0.9" />`,
        `<text x="${(padL + plotW + 4).toFixed(1)}" y="${yBot.toFixed(1)}" fill="#86efac" font-size="8" font-weight="700">SUP ${fmtPrice(sz.low)}</text>`
      );
    }
    if (annotations?.trendline) {
      const tl = annotations.trendline;
      const x1 = xOf(tl.x1), y1 = yOf(tl.y1);
      const x2 = xOf(tl.x2), y2 = yOf(tl.y2);
      const slope = (y2 - y1) / Math.max(x2 - x1, 1);
      const xEnd = padL + plotW;
      const yEnd = Math.min(H - 4, Math.max(4, y2 + slope * (xEnd - x2)));
      overlays.push(
        `<line x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${xEnd.toFixed(1)}" y2="${yEnd.toFixed(1)}" stroke="${tl.dir === "UP" ? "#38bdf8" : "#f472b6"}" stroke-width="1.2" stroke-dasharray="5,3" opacity="0.85" />`
      );
    }

    const candleEls = [];
    const vwapPoints = [];
    const ema9Points = [];
    candles.forEach((c, i) => {
      const cx = xOf(i);
      const color = c.c >= c.o ? "#22c55e" : "#ef4444";
      candleEls.push(`<line x1="${cx.toFixed(1)}" y1="${yOf(c.h).toFixed(1)}" x2="${cx.toFixed(1)}" y2="${yOf(c.l).toFixed(1)}" stroke="${color}" stroke-width="1.1" />`);
      candleEls.push(`<rect x="${(cx - barW / 2).toFixed(1)}" y="${Math.min(yOf(c.o), yOf(c.c)).toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(1.5, Math.abs(yOf(c.c) - yOf(c.o))).toFixed(1)}" fill="${color}" rx="0.8" />`);
      vwapPoints.push(`${cx.toFixed(1)},${yOf(c.vwap).toFixed(1)}`);
      if (c.ema9) ema9Points.push(`${cx.toFixed(1)},${yOf(c.ema9).toFixed(1)}`);
    });

    const markerEls = [];
    (annotations?.markers || []).forEach((m) => {
      const mx = xOf(m.idx);
      const my = yOf(m.price);
      const isTop = m.type === "REJ_TOP" || m.type === "BOS_UP";
      const bg = m.type.startsWith("BOS") ? "#3b82f6" : (m.type === "REJ_TOP" ? "#ef4444" : "#22c55e");
      const ty = isTop ? Math.max(11, my - 6) : Math.min(H - 4, my + 11);
      markerEls.push(`<circle cx="${mx.toFixed(1)}" cy="${my.toFixed(1)}" r="2.6" fill="${bg}" />`);
      markerEls.push(`<text x="${mx.toFixed(1)}" y="${ty.toFixed(1)}" text-anchor="middle" fill="${bg}" font-size="8" font-weight="800">${esc(m.label)}</text>`);
    });

    const lastC = candles[candles.length - 1];
    return `
      <svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="AI Zone Chart">
        ${overlays.join("")}
        ${candleEls.join("")}
        <polyline fill="none" stroke="#f59e0b" stroke-width="1.5" points="${vwapPoints.join(" ")}" />
        ${ema9Points.length ? `<polyline fill="none" stroke="#38bdf8" stroke-width="1.1" opacity="0.85" points="${ema9Points.join(" ")}" />` : ""}
        ${markerEls.join("")}
        <text x="${(padL + plotW + 4).toFixed(1)}" y="${(yOf(lastC.c) + 3).toFixed(1)}" fill="#eef3fb" font-size="8.5" font-weight="800">${fmtPrice(lastC.c)}</text>
      </svg>
    `;
  }

  function gradeClass(g) {
    if (g === "A+") return "aplus";
    if (g === "B") return "b";
    if (g === "WATCH") return "watch";
    if (g === "BLOCKED") return "blocked";
    return "skip";
  }

  function shariahDotClass(status) {
    if (status === "SHARIAH PASS") return "shariah-PASS";
    if (status === "NON-SHARIAH" || status === "NON-SYARIAH TRIAL") return "shariah-NON";
    return "shariah-REVIEW";
  }

  // ---------- Strategy Managers (Scalp / Day / Swing / Position) ----------
  const STYLE_META = {
    scalp: { icon: "⚡", short: "Sc", name: "Scalp", tf: "5m" },
    day: { icon: "☀️", short: "Dy", name: "Day", tf: "1h" },
    swing: { icon: "🌊", short: "Sw", name: "Swing", tf: "1D" },
    position: { icon: "🏔️", short: "Po", name: "Position", tf: "1D/1W" },
  };

  function stanceClass(st) {
    return "st-" + String(st || "WAIT").replace(/\s+/g, "_");
  }

  function renderStyleBadges(strategy) {
    const ms = (strategy && strategy.managers) || [];
    if (!ms.length) return "";
    return `<div class="style-badges" title="Scalp / Day / Swing / Position managers">` + ms
      .map((m) => {
        const meta = STYLE_META[m.key] || { short: m.key };
        const tip = `${m.name}: ${m.stance}${m.confidence ? " " + m.confidence + "%" : ""}`;
        return `<span class="sbadge ${stanceClass(m.stance)}" title="${esc(tip)}">${esc(meta.short)}</span>`;
      })
      .join("") + `</div>`;
  }

  function renderManagerCard(m) {
    const meta = STYLE_META[m.key] || { icon: "", name: m.name };
    const p = m.plan;
    const side = p ? p.side : "";
    const planHtml = p
      ? `<div class="mgr-levels">
           <div><span>Entry</span><strong>${esc(currentPrefix)}${fmtPrice(p.entry)}</strong></div>
           <div class="neg"><span>SL −${p.sl_pct}%</span><strong>${esc(currentPrefix)}${fmtPrice(p.sl)}</strong></div>
           <div class="pos"><span title="${p.rr1}R">TP1 +${p.tp1_pct}%</span><strong>${esc(currentPrefix)}${fmtPrice(p.tp1)}</strong></div>
           <div class="pos"><span title="${p.rr2}R">TP2 +${p.tp2_pct}%</span><strong>${esc(currentPrefix)}${fmtPrice(p.tp2)}</strong></div>
         </div>
         <div class="mgr-size muted">Risk ${p.risk_pct}% = ${esc(currentPrefix)}${p.risk_amt}${p.shares != null ? ` • Size <strong>${esc(p.shares)}</strong> (${esc(currentPrefix)}${p.position_cost})` : " • Saiz lot ikut risk ni"}${side === "SELL" ? " • <em>SELL plan (trial)</em>" : ""}</div>`
      : `<div class="mgr-trigger muted">${esc(m.trigger || m.headline || "")}</div>`;
    const notes = (m.notes || []).map((n) => `<li>${esc(n)}</li>`).join("");
    const checks = (m.checks || [])
      .map((c) => `<li class="chk-${esc(c.mark)}"><span class="chk-dot"></span><span>${esc(c.label)}</span><em>${esc(c.detail)}</em></li>`)
      .join("");
    return `
      <div class="mgr-card ${stanceClass(m.stance)}">
        <div class="mgr-head">
          <div class="mgr-title"><span class="mgr-icon">${meta.icon}</span><strong>${esc(m.name)}</strong><span class="muted">${esc(m.timeframe)}</span></div>
          <span class="mgr-pill ${stanceClass(m.stance)}">${esc(m.stance)}${m.confidence ? " " + m.confidence + "%" : ""}</span>
        </div>
        <div class="mgr-headline">${esc(m.headline || "")}</div>
        <div class="mgr-hold muted">⏱ ${esc(m.hold)}</div>
        ${planHtml}
        ${notes ? `<ul class="mgr-notes">${notes}</ul>` : ""}
        ${checks ? `<details class="mgr-checks"><summary>Checklist (${(m.checks || []).filter((c) => c.mark === "pass").length}/${(m.checks || []).length} ✓)</summary><ul>${checks}</ul></details>` : ""}
      </div>`;
  }

  function renderStrategySection(strategy) {
    const ms = (strategy && strategy.managers) || [];
    if (!ms.length) return "";
    const co = strategy.council || {};
    const coCls = /BUY/.test(co.label || "") ? "pos" : /SELL|AVOID|BLOCKED/.test(co.label || "") ? "neg" : "muted";
    return `
      <div class="strat-section">
        <div class="strat-head">
          <span class="strat-title">STRATEGY MANAGERS</span>
          <span class="council-pill ${coCls}">COUNCIL: ${esc(co.label || "-")}</span>
        </div>
        <div class="muted strat-note">${esc(co.note || "")}${co.best_style_name ? ` Paling sesuai: <strong>${esc(co.best_style_name)}</strong>.` : ""}</div>
        <div class="mgr-grid">${ms.map(renderManagerCard).join("")}</div>
      </div>`;
  }

  function renderStylePicks(data) {
    const box = $("stylePicks");
    if (!box) return;
    const picks = data.style_picks || {};
    const order = ["scalp", "day", "swing", "position"];
    if (!(data.results || []).length) { box.hidden = true; box.innerHTML = ""; return; }
    box.hidden = false;
    box.innerHTML = order
      .map((k) => {
        const meta = STYLE_META[k];
        const list = picks[k] || [];
        const chips = list.length
          ? list.map((p) => `<button type="button" class="pick-chip" data-pick="${esc(p.symbol)}" title="${esc(p.name)} • Entry ${fmtPrice(p.entry)} • SL ${fmtPrice(p.sl)} • TP1 ${fmtPrice(p.tp1)}">${esc(p.symbol)} <b>${p.confidence}%</b></button>`).join("")
          : `<span class="muted pick-none">Tiada setup BUY</span>`;
        return `<div class="style-col"><div class="style-col-head"><span>${meta.icon} ${meta.name}</span><em>${meta.tf}</em></div><div class="style-col-body">${chips}</div></div>`;
      })
      .join("");
    box.querySelectorAll(".pick-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const sym = chip.dataset.pick;
        const card = [...document.querySelectorAll(".stock-card")].find((c) => c.dataset.symbol === sym);
        if (!card) return;
        card.classList.add("expanded");
        expandedSymbols.add(sym);
        card.querySelector(".expand-hint") && (card.querySelector(".expand-hint").textContent = "Hide ▴");
        card.scrollIntoView({ behavior: "smooth", block: "center" });
        card.classList.add("flash");
        setTimeout(() => card.classList.remove("flash"), 1500);
      });
    });
  }

  function renderResults(data) {
    currentPrefix = data.symbol_prefix || "$";
    lastScanResults = data.results || [];

    const aPlus = lastScanResults.filter((r) => r.grade === "A+").map((r) => r.symbol);
    const bList = lastScanResults.filter((r) => r.grade === "B").map((r) => r.symbol);
    $("ceoSummary").textContent = aPlus.length
      ? `Top setups: ${aPlus.join(", ")} (A+)`
      : bList.length
      ? `Uptrend watch: ${bList.slice(0, 3).join(", ")}`
      : `${data.market_label} • No A+ setup yet`;

    const meta = $("scanMeta");
    meta.dataset.base = data.scanned_at.split(" ")[1] || data.scanned_at;
    meta.textContent = meta.dataset.base;

    if (data.regime) renderRegimeBadge(data.regime);
    renderStylePicks(data);
    ["pillScout", "pillChartist", "pillFund", "pillSentinel", "pillRisk", "pillPricer", "pillTac", "pillStrat"].forEach((id) => {
      $(id)?.classList.add("active");
    });

    $("resultCount").textContent = `${lastScanResults.length} assets`;

    const container = $("resultsList");
    if (!lastScanResults.length) {
      container.innerHTML = `<div class="empty-state">No assets in this price filter. Try "All" or another tab.</div>`;
      return;
    }

    container.innerHTML = lastScanResults
      .map((item, idx) => {
        const s = item.scout || {};
        const c = item.chartist || {};
        const ta = c.ta_details || {};
        const f = item.fundamental || {};
        const m = f.metrics || {};
        const n = item.sentinel || {};
        const r = item.risk_plan || {};
        const tac = item.tactician || {};
        const tb = tac.time_budget || {};
        const gCls = gradeClass(item.grade);
        const sDot = shariahDotClass(f.shariah_status);
        const chg = Number(s.change_pct || 0);
        const chgCls = chg >= 0 ? "pos" : "neg";

        if (!item.ok) {
          return `<article class="stock-card"><div class="stock-symbol">${esc(item.symbol)}</div><div class="muted">No data</div></article>`;
        }

        const isBlocked = item.grade === "BLOCKED";
        const dirCode = String(tac.direction || "WAIT").split(" ")[0];
        const buyProb = Number(tac.buy_prob ?? 50);
        const sellProb = Number(tac.sell_prob ?? (100 - buyProb));
        const isPips = Boolean(tac.pips_mode);
        const wasExpanded = expandedSymbols.has(item.symbol);
        const companyName = f.company_name && f.company_name !== item.symbol ? f.company_name : (item.display_name || item.symbol);

        // Short compact line (zero wordiness!)
        const shortTarget = isBlocked
          ? "Non-Shariah"
          : isPips
          ? "+50 / +100 / +150p"
          : `TP +${r.target_profit_pct ?? 2}% • ${(tb.tp1_eta || "5–15m").split("(")[0].trim()}`;

        // 5 clean level boxes: ALWAYS show EXACT predicted price + pips/ETA (no manual math!)
        const entryNum = Number(s.last_price || 0);
        const slNum = Number(tac.hard_sl || r.stop_loss || entryNum);
        const tp1Num = Number(tac.tp1 || r.take_profit || entryNum);
        const tp2Num = Number(tac.tp2 || tp1Num);
        const tp3Num = Number(tac.tp3 || tp2Num);

        const pipSize = (() => {
          const symU = String(item.symbol || "").toUpperCase();
          if (symU === "GC=F" || symU === "XAUUSD") return 0.1;
          if (symU === "SI=F" || symU === "XAGUSD" || symU.includes("JPY")) return 0.01;
          if (symU.endsWith("=X") || isPips) return 0.0001;
          return 0;
        })();
        const slPipsVal = parseInt(String(tac.sl_move || "-40").replace(/[^0-9]/g, ""), 10) || 40;

        const entryStr = fmtPrice(entryNum);
        const slStr = fmtPrice(slNum);
        const tp1Str = fmtPrice(tp1Num);
        const tp2Str = fmtPrice(tp2Num);
        const tp3Str = fmtPrice(tp3Num);

        const slSub = isPips ? `${tac.sl_move || "-40 pips"} • Max 15m` : `-${tac.sl_move || "1%"}`;
        const tp1Sub = isPips ? `+50 pips • ${tb.tp1_eta || "-"}` : `+${tac.tp1_move || "-"}`;
        const tp2Sub = isPips ? `+100 pips • ${tb.tp2_eta || "-"}` : `+${tac.tp2_move || "-"}`;
        const tp3Sub = isPips ? `+150 pips • ${tb.tp3_eta || "-"}` : `+${tac.tp3_move || "-"}`;

        // 4-step clean visual dots
        const stepLabels = ["VWAP", "Pullback", "Candle", "Trend"];
        const stepperHtml = (c.checklist || [])
          .slice(0, 4)
          .map((chk, i) => `
            <div class="step-node ${chk.passed ? "pass" : ""}">
              <span class="step-circle">${chk.passed ? "✓" : "✕"}</span>
              <span>${stepLabels[i] || chk.rule}</span>
            </div>
          `)
          .join("");

        // Short 3-bullet Signal Reason
        const shortReasons = [
          `${ta.pattern || "Price action"} • RSI ${ta.rsi14 ?? "-"}`,
          `${(ta.macd_label || "MACD").split("(")[0].trim()} • RVOL ${s.rvol}x`,
          `Shariah: ${f.shariah_status || "REVIEW"} • News: ${n.risk_level || "LOW"}`,
        ];
        const fc = item.failure_case || { risk_level: "LOW", reasons: [] };
        const fcLevel = String(fc.risk_level || "LOW");
        const fcReasons = (fc.reasons || []).slice(0, 4);

        const headlinesHtml = (n.headlines || [])
          .slice(0, 2)
          .map((h) => {
            const href = safeUrl(h.link);
            return href
              ? `<li><a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(h.title)}</a></li>`
              : `<li>${esc(h.title)}</li>`;
          })
          .join("");

        const momClass = String(tac.momentum_state || "").startsWith("STRONG") ? "mom-STRONG" : "mom-WEAK";

        return `
          <article class="stock-card compact-card grade-${gCls} ${wasExpanded ? "expanded" : ""}" data-card-idx="${idx}" data-symbol="${esc(item.symbol)}">
            <!-- Ultra-Clean Compact Tile -->
            <div class="compact-header" data-toggle-card="${idx}" role="button" tabindex="0" aria-expanded="${wasExpanded ? "true" : "false"}">
              <div class="compact-row-1">
                <div class="compact-title">
                  <div class="stock-id">
                    <span class="shariah-dot ${sDot}" title="${esc(f.shariah_status || "")}"></span>
                    <span class="stock-symbol">${esc(item.symbol)}</span>
                  </div>
                  <span class="compact-name" title="${esc(companyName)}">${esc(companyName)}</span>
                </div>
                <div class="price-block">
                  <div class="price-main js-card-price">${esc(currentPrefix)}${fmtPrice(s.last_price)}</div>
                  <div class="price-sub ${chgCls}">${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%</div>
                </div>
              </div>

              <div class="prob-wrap">
                <div class="prob-labels">
                  <span class="pos">BUY ${buyProb}%</span>
                  <span class="neg">SELL ${sellProb}%</span>
                </div>
                <div class="prob-bar">
                  <div class="prob-buy" style="width:${buyProb}%"></div>
                  <div class="prob-sell" style="width:${sellProb}%"></div>
                </div>
              </div>

              <div class="compact-row-2">
                <span class="dir-pill dir-${esc(dirCode)}">${esc(dirCode)}</span>
                <span class="grade-pill ${gCls}">${esc(item.grade)}</span>
              </div>

              ${renderStyleBadges(item.strategy)}

              <div class="compact-footer">
                <span>${esc(shortTarget)}</span>
                <span class="expand-hint">${wasExpanded ? "Hide ▴" : "Open ▾"}</span>
              </div>
            </div>

            <!-- Clean Expanded Signal View -->
            <div class="card-details-body">
              <div class="signal-top-bar">
                <div class="signal-pills">
                  <span class="pill-subtle pos">BUY ${buyProb}%</span>
                  <span class="pill-subtle neg">SELL ${sellProb}%</span>
                  <span class="pill-subtle ${momClass}">${esc(tac.momentum_state || "NORMAL")}</span>
                  <span class="pill-subtle">Wait ${esc((tb.entry_wait || "5m").split("(")[0].trim())}</span>
                </div>
                ${isPips ? `
                <div class="side-switch" role="group" aria-label="Switch BUY or SELL levels">
                  <button type="button" class="side-btn js-side-btn ${dirCode !== "SELL" ? "active-buy" : ""}" data-side="BUY">BUY Plan</button>
                  <button type="button" class="side-btn js-side-btn ${dirCode === "SELL" ? "active-sell" : ""}" data-side="SELL">SELL Plan</button>
                </div>` : `<span class="muted">${esc(f.shariah_status || "")}</span>`}
              </div>

              <!-- 5 Copy-Ready Level Cards (Locked to Live Current Market Price, auto-updates every 5s) -->
              <div class="levels-row" data-symbol="${esc(item.symbol)}" data-pip-size="${pipSize}" data-sl-pips="${slPipsVal}" data-dir="${esc(dirCode)}" data-is-pips="${isPips ? "1" : "0"}">
                <div class="lvl-box lvl-entry" data-copy="${esc(entryStr)}" data-label="Entry">
                  <span class="lvl-label"><span>ENTRY • LIVE 5s</span><span>⧉</span></span>
                  <strong class="lvl-val js-entry-val">${esc(currentPrefix)}${esc(entryStr)}</strong>
                  <span class="lvl-sub">Auto-updates 5s</span>
                </div>
                <div class="lvl-box lvl-sl" data-copy="${esc(slStr)}" data-label="SL">
                  <span class="lvl-label"><span>STOP LOSS</span><span>⧉</span></span>
                  <strong class="lvl-val neg js-sl-val">${esc(currentPrefix)}${esc(slStr)}</strong>
                  <span class="lvl-sub">${esc(slSub)}</span>
                </div>
                <div class="lvl-box lvl-tp" data-copy="${esc(tp1Str)}" data-label="TP1">
                  <span class="lvl-label"><span>TP 1 (BE)</span><span>⧉</span></span>
                  <strong class="lvl-val pos js-tp1-val">${esc(currentPrefix)}${esc(tp1Str)}</strong>
                  <span class="lvl-sub">${esc(tp1Sub)}</span>
                </div>
                <div class="lvl-box lvl-tp" data-copy="${esc(tp2Str)}" data-label="TP2">
                  <span class="lvl-label"><span>TP 2</span><span>⧉</span></span>
                  <strong class="lvl-val pos js-tp2-val">${esc(currentPrefix)}${esc(tp2Str)}</strong>
                  <span class="lvl-sub">${esc(tp2Sub)}</span>
                </div>
                <div class="lvl-box lvl-tp" data-copy="${esc(tp3Str)}" data-label="TP3">
                  <span class="lvl-label"><span>TP 3</span><span>⧉</span></span>
                  <strong class="lvl-val pos js-tp3-val">${esc(currentPrefix)}${esc(tp3Str)}</strong>
                  <span class="lvl-sub">${esc(tp3Sub)}</span>
                </div>
              </div>

              <!-- 4-Step Visual Confirmation Bar -->
              <div class="stepper">${stepperHtml}</div>

              <!-- AI Zone Chart + Short Signal Reason -->
              <div class="chart-reason-grid">
                <div class="mini-chart-box">
                  <div class="chart-caption">
                    <span>AI Zone Chart (5m) • VWAP • EMA9</span>
                    <span>${esc(c.annotations?.summary ? c.annotations.summary.split("•").slice(-1)[0].trim() : "")}</span>
                  </div>
                  ${renderMiniChart(c.candles, c.annotations)}
                </div>

                <div class="reason-card">
                  <div class="reason-title">SIGNAL REASON</div>
                  <ul class="reason-list">
                    ${shortReasons.map((x) => `<li>${esc(x)}</li>`).join("")}
                  </ul>
                  <div class="muted" style="margin-top:4px; font-size:0.72rem">${esc(tac.entry_zone || "")}</div>
                </div>
              </div>

              ${fcReasons.length ? `
              <!-- Devil's Advocate: What Could Make This Trade Lose? -->
              <div class="fail-card fail-${esc(fcLevel)}">
                <div class="fail-head">
                  <span class="fail-title">⚠ WHY THIS COULD FAIL</span>
                  <span class="fail-pill fail-${esc(fcLevel)}">${esc(fcLevel)} RISK</span>
                </div>
                <ul class="fail-list">
                  ${fcReasons.map((x) => `<li>${esc(x)}</li>`).join("")}
                </ul>
              </div>` : ""}

              <!-- 4 Strategy Managers + Council -->
              ${renderStrategySection(item.strategy)}

              <!-- Deep TA & FA (Collapsed by Default) -->
              <div class="deep-grid">
                <details class="deep-box">
                  <summary>Technicals • RSI ${esc(ta.rsi14 ?? "-")} • EMA9 ${fmtPrice(ta.ema9)}</summary>
                  <div class="metrics-grid">
                    <div class="metric-item"><span>VWAP</span><strong>${esc(currentPrefix)}${fmtPrice(c.vwap)}</strong></div>
                    <div class="metric-item"><span>RSI (14)</span><strong>${esc(ta.rsi14 ?? "-")}</strong></div>
                    <div class="metric-item"><span>MACD</span><strong>${esc((ta.macd_label || "-").split(" ")[0])}</strong></div>
                    <div class="metric-item"><span>ATR (14)</span><strong>${esc(ta.atr_pct ?? 0)}%</strong></div>
                    <div class="metric-item"><span>Support</span><strong>${esc(currentPrefix)}${fmtPrice(ta.support)}</strong></div>
                    <div class="metric-item"><span>Resistance</span><strong>${esc(currentPrefix)}${fmtPrice(ta.resistance)}</strong></div>
                  </div>
                </details>

                <details class="deep-box">
                  <summary>Fundamentals &amp; News • ${esc(f.fa_rating || "-")}</summary>
                  <div class="metrics-grid">
                    <div class="metric-item"><span>Market Cap</span><strong>${esc(m.market_cap || "N/A")}</strong></div>
                    <div class="metric-item"><span>P/E</span><strong>${esc(m.pe_trailing || "N/A")}</strong></div>
                    <div class="metric-item"><span>Margin / ROE</span><strong>${esc(m.profit_margin || "N/A")} / ${esc(m.roe || "N/A")}</strong></div>
                    <div class="metric-item"><span>Debt / MCap</span><strong>${esc(m.debt_to_mcap || "N/A")}</strong></div>
                  </div>
                  ${headlinesHtml ? `<ul class="headlines-list">${headlinesHtml}</ul>` : ""}
                </details>
              </div>

              <!-- Action Row -->
              <div class="action-footer">
                <span class="muted">Size: <strong>${esc(r.shares || "-")}</strong> • Fee Est: ${esc(currentPrefix)}${Number(r.est_fee_roundtrip || 0).toFixed(2)}</span>
                <div class="plan-actions">
                  <a class="btn-ghost btn-sm" href="https://www.tradingview.com/chart/?symbol=${encodeURIComponent(s.tv_symbol || item.symbol)}" target="_blank" rel="noopener noreferrer" style="text-decoration:none">TV ↗</a>
                  <button type="button" class="btn-ghost btn-sm send-stock-tele-btn" data-symbol="${esc(item.symbol)}">Tele</button>
                  <button type="button" class="btn-primary btn-sm load-plan-btn" data-idx="${idx}" ${isBlocked ? "disabled" : ""}>${isBlocked ? "Blocked" : "Log Trade"}</button>
                </div>
              </div>
            </div>
          </article>
        `;
      })
      .join("");

    // Bind toggle expand
    container.querySelectorAll("[data-toggle-card]").forEach((hdr) => {
      const toggle = () => {
        const card = hdr.closest(".stock-card");
        if (!card) return;
        const sym = card.dataset.symbol;
        const willExpand = !card.classList.contains("expanded");
        card.classList.toggle("expanded", willExpand);
        hdr.setAttribute("aria-expanded", String(willExpand));
        const hint = hdr.querySelector(".expand-hint");
        if (hint) hint.textContent = willExpand ? "Hide ▴" : "Open ▾";
        if (sym) {
          if (willExpand) expandedSymbols.add(sym);
          else expandedSymbols.delete(sym);
        }
      };
      hdr.addEventListener("click", toggle);
      hdr.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); }
      });
    });

    // Bind 1-click Copy on level boxes
    container.querySelectorAll(".lvl-box[data-copy]").forEach((box) => {
      box.addEventListener("click", () => copyValue(box.dataset.copy, box.dataset.label));
    });

    // Shared recalculator for 5s Live Price updates & BUY/SELL plan flip
    function recalcLevelsRow(row, liveBasePrice) {
      const entryEl = row.querySelector(".js-entry-val");
      const base = liveBasePrice ?? Number(entryEl?.closest(".lvl-box")?.dataset.copy || 0);
      if (!(base > 0)) return;

      const entryStr = fmtPrice(base);
      if (entryEl) {
        entryEl.textContent = `${currentPrefix}${entryStr}`;
        const entryBox = entryEl.closest(".lvl-box");
        if (entryBox) entryBox.dataset.copy = entryStr;
      }

      const isPipsRow = row.dataset.isPips === "1";
      const pip = Number(row.dataset.pipSize || 0);
      const slP = Number(row.dataset.slPips || 40);
      const isSell = row.dataset.dir === "SELL";
      const sign = isSell ? -1 : 1;

      let slPrc, tp1Prc, tp2Prc, tp3Prc;
      if (isPipsRow && pip > 0) {
        slPrc = fmtPrice(base - sign * slP * pip);
        tp1Prc = fmtPrice(base + sign * 50 * pip);
        tp2Prc = fmtPrice(base + sign * 100 * pip);
        tp3Prc = fmtPrice(base + sign * 150 * pip);
      } else {
        // Stocks/Crypto: maintain ~1% SL, 1.2% TP1, 2% TP2, 3% TP3 live relative to market price
        slPrc = fmtPrice(base * (1 - sign * 0.01));
        tp1Prc = fmtPrice(base * (1 + sign * 0.012));
        tp2Prc = fmtPrice(base * (1 + sign * 0.02));
        tp3Prc = fmtPrice(base * (1 + sign * 0.03));
      }

      const updateBox = (cls, val) => {
        const el = row.querySelector(cls);
        if (!el) return;
        el.textContent = `${currentPrefix}${val}`;
        const box = el.closest(".lvl-box");
        if (box) box.dataset.copy = val;
      };
      updateBox(".js-sl-val", slPrc);
      updateBox(".js-tp1-val", tp1Prc);
      updateBox(".js-tp2-val", tp2Prc);
      updateBox(".js-tp3-val", tp3Prc);
    }

    container.querySelectorAll(".js-side-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const card = btn.closest(".stock-card");
        const row = card?.querySelector(".levels-row");
        if (!row) return;
        const side = btn.dataset.side;
        row.dataset.dir = side;
        card.querySelectorAll(".js-side-btn").forEach((b) => {
          b.classList.remove("active-buy", "active-sell");
          if (b.dataset.side === side) b.classList.add(side === "SELL" ? "active-sell" : "active-buy");
        });
        recalcLevelsRow(row);
        showToast(`Switched to ${side} Plan`);
      });
    });

    // Start lightweight 5-second live price ticker loop
    startFiveSecondPriceTicker(recalcLevelsRow);

    // Bind Log Trade
    container.querySelectorAll(".load-plan-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const item = lastScanResults[Number(btn.dataset.idx)];
        if (!item || !item.risk_plan?.valid) return;
        const r = item.risk_plan;
        $("fSymbol").value = item.symbol;
        $("fShares").value = r.shares;
        $("fEntry").value = r.entry_price;
        $("fSL").value = item.tactician?.hard_sl || r.stop_loss;
        $("fTP").value = item.tactician?.tp1 || r.take_profit;
        $("fNotes").value = `${item.tactician?.direction || ""} ${item.grade}`.trim();
        $("calcGradePill").textContent = item.grade;
        updateCalcPreview();
        $("fSymbol").scrollIntoView({ behavior: "smooth", block: "center" });
      });
    });

    // Bind Telegram single alert
    container.querySelectorAll(".send-stock-tele-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          const res = await fetch("/api/telegram/send-stock", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ symbol: btn.dataset.symbol }),
          });
          const body = await res.json();
          if (!res.ok) throw new Error(body.detail || "Telegram not connected");
          showToast(`Sent ${btn.dataset.symbol} to Telegram`);
        } catch (err) {
          showToast(err.message);
        } finally {
          btn.disabled = false;
        }
      });
    });
  }

  function startFiveSecondPriceTicker(recalcFn) {
    if (livePriceTimer) clearInterval(livePriceTimer);
    livePriceTimer = setInterval(async () => {
      if (livePriceBusy || !lastScanResults.length) return;
      const syms = lastScanResults.filter((r) => r.ok).map((r) => r.symbol);
      if (!syms.length) return;
      livePriceBusy = true;
      try {
        const res = await fetch("/api/quotes", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ symbols: syms }),
        });
        if (!res.ok) return;
        const { quotes } = await res.json();
        if (!quotes) return;
        document.querySelectorAll(".stock-card[data-symbol]").forEach((card) => {
          const sym = card.dataset.symbol;
          const liveP = quotes[sym];
          if (!(liveP > 0)) return;
          const pEl = card.querySelector(".js-card-price");
          if (pEl) pEl.textContent = `${currentPrefix}${fmtPrice(liveP)}`;
          const row = card.querySelector(".levels-row");
          if (row) recalcFn(row, liveP);
        });
      } catch (_) {
      } finally {
        livePriceBusy = false;
      }
    }, 5000);
  }

  function setupAutoRefresh() {
    if (autoRefreshTimer) { clearInterval(autoRefreshTimer); autoRefreshTimer = null; }
    if (countdownTimer) { clearInterval(countdownTimer); countdownTimer = null; }
    const sec = Number($("autoRefreshSelect").value || 0);
    if (sec > 0) {
      nextRefreshAt = Date.now() + sec * 1000;
      showToast(`Auto-Live: ${sec}s`);
      autoRefreshTimer = setInterval(() => {
        if (!$("scanBtn").disabled) {
          nextRefreshAt = Date.now() + sec * 1000;
          runScan();
        }
      }, sec * 1000);
      countdownTimer = setInterval(() => {
        const rem = Math.max(0, Math.ceil((nextRefreshAt - Date.now()) / 1000));
        const meta = $("scanMeta");
        if (meta) {
          const base = meta.dataset.base || "Live";
          meta.textContent = `${base} • ${rem}s`;
        }
      }, 1000);
    } else {
      showToast("Manual mode");
    }
  }

  function updateCalcPreview() {
    const entry = Number($("fEntry").value);
    const sl = Number($("fSL").value);
    const tp = Number($("fTP").value);
    const shares = Number($("fShares").value);
    if (entry > 0 && sl > 0 && tp > 0 && shares > 0 && entry !== sl) {
      const risk = Math.abs(entry - sl) * shares;
      const reward = Math.abs(tp - entry) * shares;
      $("prevRisk").textContent = `-${currentPrefix}${risk.toFixed(2)}`;
      $("prevRisk").className = "neg";
      $("prevReward").textContent = `+${currentPrefix}${reward.toFixed(2)}`;
      $("prevReward").className = "pos";
      $("prevRR").textContent = `1:${(reward / risk).toFixed(1)}`;
    } else {
      $("prevRisk").textContent = "-";
      $("prevReward").textContent = "-";
      $("prevRR").textContent = "-";
    }
  }

  async function runScan() {
    const btn = $("scanBtn");
    const btnText = $("scanBtnText");
    btn.disabled = true;
    btnText.textContent = "Scanning...";

    const budget = Number($("budgetInput").value) || 1000;
    const shariahOnly = $("shariahOnlyToggle").checked;
    const rawMin = $("minPriceInput").value.trim();
    const rawMax = $("maxPriceInput").value.trim();
    const rawCustom = $("customTickers").value.trim();

    try {
      const res = await fetch("/api/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          market: currentMarket,
          custom_tickers: rawCustom ? rawCustom.split(/[\s,]+/).filter(Boolean) : [],
          budget,
          shariah_only: shariahOnly,
          min_price: rawMin !== "" ? Number(rawMin) : null,
          max_price: rawMax !== "" ? Number(rawMax) : null,
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      renderResults(await res.json());
    } catch (err) {
      $("ceoSummary").textContent = `Scan error: ${err.message}`;
    } finally {
      btn.disabled = false;
      btnText.textContent = "Scan Market";
    }
  }

  async function loadTelegramConfig() {
    try {
      const cfg = await (await fetch("/api/telegram/config")).json();
      $("teleDot").classList.toggle("connected", Boolean(cfg.configured));
      $("teleBtnLabel").textContent = cfg.configured ? "Tele ON" : "Telegram";
      $("teleChatIdInput").value = cfg.chat_id || "";
      $("teleAutoSendToggle").checked = Boolean(cfg.auto_send);
      $("teleTokenInput").placeholder = cfg.has_token ? `Saved (${cfg.token_masked})` : "Bot Token";
    } catch (_) {}
  }

  async function loadJournal() {
    try {
      const data = await (await fetch("/api/journal")).json();
      renderJournal(data.stats, data.trades);
    } catch (_) {}
  }

  function renderJournal(stats, trades) {
    $("journalCount").textContent = `${stats.total_trades} trades`;
    $("kpiWinRate").textContent = `${stats.win_rate}%`;
    $("kpiClosed").textContent = String(stats.closed_count || 0);
    const pnl = Number(stats.total_pnl || 0);
    $("kpiPnl").textContent = `${pnl >= 0 ? "+" : ""}$${pnl.toFixed(2)}`;
    $("kpiPnl").className = pnl >= 0 ? "pos" : "neg";
    $("kpiAvgWin").textContent = `${stats.wins || 0} • +$${Number(stats.avg_win || 0).toFixed(0)}`;
    $("kpiAvgLoss").textContent = `${stats.losses || 0} • $${Number(stats.avg_loss || 0).toFixed(0)}`;

    const tbody = $("journalBody");
    if (!trades || !trades.length) {
      tbody.innerHTML = `<tr><td colspan="4" class="muted center">No trades yet.</td></tr>`;
      return;
    }

    tbody.innerHTML = trades
      .slice(0, 12)
      .map((t) => {
        const isOpen = t.status === "OPEN";
        const pnlText = isOpen
          ? `<span class="status-badge">OPEN</span>`
          : `<span class="${t.pnl_amount >= 0 ? "pos" : "neg"}">${t.pnl_amount >= 0 ? "+" : ""}${Number(t.pnl_amount).toFixed(2)}</span>`;
        const actionBtn = isOpen
          ? `<button type="button" class="btn-primary btn-sm close-trade-btn" data-id="${t.id}" data-symbol="${esc(t.symbol)}" data-entry="${t.entry_price}" data-sl="${t.stop_loss}" data-tp="${t.take_profit}">Close</button>`
          : `<button type="button" class="btn-ghost btn-sm del-trade-btn" data-id="${t.id}">✕</button>`;

        return `
          <tr>
            <td><strong>${esc(t.symbol)}</strong></td>
            <td>${fmtPrice(t.entry_price)}${isOpen ? "" : ` → ${fmtPrice(t.exit_price)}`}</td>
            <td>${pnlText}</td>
            <td>${actionBtn}</td>
          </tr>
        `;
      })
      .join("");

    tbody.querySelectorAll(".close-trade-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeCloseTradeId = Number(btn.dataset.id);
        $("closeSymbolLabel").textContent = btn.dataset.symbol;
        $("closeMetaLabel").textContent = `Entry ${btn.dataset.entry} • SL ${btn.dataset.sl} • TP ${btn.dataset.tp}`;
        $("closeExitPrice").value = btn.dataset.tp;
        $("closeExitNotes").value = "";
        $("closeDialog").showModal();
      });
    });

    tbody.querySelectorAll(".del-trade-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await fetch(`/api/journal/${Number(btn.dataset.id)}`, { method: "DELETE" });
        loadJournal();
      });
    });
  }

  // Event bindings
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => { b.classList.remove("active"); b.setAttribute("aria-selected", "false"); });
      btn.classList.add("active");
      btn.setAttribute("aria-selected", "true");
      currentMarket = btn.dataset.market;
      currentPrefix = currentMarket === "bursa" ? "RM" : "$";
      updateCalcPreview();
    });
  });

  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      $("minPriceInput").value = btn.dataset.min || "";
      $("maxPriceInput").value = btn.dataset.max || "";
    });
  });

  ["minPriceInput", "maxPriceInput"].forEach((id) => {
    $(id).addEventListener("input", () => document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active")));
  });

  $("scanBtn").addEventListener("click", runScan);
  $("autoRefreshSelect").addEventListener("change", setupAutoRefresh);

  $("sendBriefingBtn").addEventListener("click", async () => {
    try {
      const res = await fetch("/api/telegram/send-briefing", { method: "POST" });
      const body = await res.json();
      if (!res.ok) throw new Error(body.detail || "Telegram error");
      showToast("Briefing sent to Telegram");
    } catch (err) {
      showToast(err.message);
    }
  });

  $("openTeleBtn").addEventListener("click", async () => {
    await loadTelegramConfig();
    $("teleStatusMsg").textContent = "";
    $("teleDialog").showModal();
  });
  $("cancelTeleBtn").addEventListener("click", () => $("teleDialog").close());

  $("detectChatBtn").addEventListener("click", async () => {
    $("teleStatusMsg").textContent = "Detecting...";
    try {
      const res = await fetch("/api/telegram/detect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bot_token: $("teleTokenInput").value.trim() }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || data.detail || "Not found");
      $("teleChatIdInput").value = data.chat_id;
      $("teleStatusMsg").textContent = `Found: ${data.chat_id} (${data.username})`;
    } catch (err) {
      $("teleStatusMsg").textContent = err.message;
    }
  });

  $("testTeleBtn").addEventListener("click", async () => {
    $("teleStatusMsg").textContent = "Sending test...";
    try {
      const res = await fetch("/api/telegram/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bot_token: $("teleTokenInput").value.trim(), chat_id: $("teleChatIdInput").value.trim() }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.detail || "Failed");
      $("teleStatusMsg").textContent = "Test message sent!";
    } catch (err) {
      $("teleStatusMsg").textContent = err.message;
    }
  });

  $("teleForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await fetch("/api/telegram/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        bot_token: $("teleTokenInput").value.trim(),
        chat_id: $("teleChatIdInput").value.trim(),
        auto_send: $("teleAutoSendToggle").checked,
      }),
    });
    if (res.ok) {
      $("teleTokenInput").value = "";
      await loadTelegramConfig();
      $("teleDialog").close();
      showToast("Telegram saved");
    }
  });

  ["fEntry", "fSL", "fTP", "fShares"].forEach((id) => $(id).addEventListener("input", updateCalcPreview));

  $("tradeForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      market: currentMarket,
      symbol: $("fSymbol").value.trim().toUpperCase(),
      setup_grade: $("calcGradePill").textContent.trim() || "MANUAL",
      entry_price: Number($("fEntry").value),
      stop_loss: Number($("fSL").value),
      take_profit: Number($("fTP").value),
      shares: Number($("fShares").value),
      notes: $("fNotes").value.trim(),
    };
    const res = await fetch("/api/journal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (res.ok) {
      $("tradeForm").reset();
      $("calcGradePill").textContent = "MANUAL";
      updateCalcPreview();
      loadJournal();
      showToast(`Logged ${payload.symbol}`);
    }
  });

  $("cancelCloseBtn").addEventListener("click", () => $("closeDialog").close());
  $("closeTradeForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!activeCloseTradeId) return;
    const res = await fetch(`/api/journal/${activeCloseTradeId}/close`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ exit_price: Number($("closeExitPrice").value), notes: $("closeExitNotes").value.trim() }),
    });
    if (res.ok) {
      $("closeDialog").close();
      activeCloseTradeId = null;
      loadJournal();
      showToast("Trade closed");
    }
  });

  function renderRegimeBadge(reg) {
    const el = $("regimeBadge");
    if (!el || !reg) return;
    const p = String(reg.posture || "CAUTION");
    el.textContent = `${p} ${reg.exposure_cap_pct ?? 50}%`;
    el.className = "regime-pill reg-" + p.replace(/[^A-Z]/g, "");
    el.title = `${reg.label || ""} (${reg.score ?? 50}/100): ${reg.summary || ""}`;
  }

  async function loadMarketRegime(mkt) {
    try {
      const res = await fetch(`/api/regime?market=${encodeURIComponent(mkt || currentMarket)}`);
      if (res.ok) renderRegimeBadge(await res.json());
    } catch (_) {}
  }

  // ---------- 24/7 Auto Paper-Trading Bot Dashboard ----------
  let botPollTimer = null;
  let botConfigSynced = false;

  function renderBotSparkline(curve, startCap) {
    const svg = $("botSparkSvg");
    if (!svg) return;
    const pts = (curve || []).map((p) => Number(p.equity || startCap));
    if (pts.length < 2) {
      svg.innerHTML = `<line x1="0" y1="22" x2="240" y2="22" stroke="rgba(127,145,173,0.35)" stroke-width="1.5" stroke-dasharray="3 3" />`;
      return;
    }
    const minV = Math.min(...pts, startCap);
    const maxV = Math.max(...pts, startCap);
    const span = Math.max(maxV - minV, startCap * 0.002, 1);
    const toY = (v) => 40 - ((v - minV) / span) * 34;
    const stepX = 240 / (pts.length - 1);
    const coords = pts.map((v, i) => `${(i * stepX).toFixed(1)},${toY(v).toFixed(1)}`).join(" ");
    const baseY = toY(startCap).toFixed(1);
    const up = pts[pts.length - 1] >= startCap;
    const stroke = up ? "#22c55e" : "#ef4444";
    const fill = up ? "rgba(34,197,94,0.16)" : "rgba(239,68,68,0.16)";
    svg.innerHTML = `
      <line x1="0" y1="${baseY}" x2="240" y2="${baseY}" stroke="rgba(127,145,173,0.3)" stroke-width="1" stroke-dasharray="3 3" />
      <polygon points="0,44 ${coords} 240,44" fill="${fill}" />
      <polyline points="${coords}" fill="none" stroke="${stroke}" stroke-width="1.8" stroke-linejoin="round" />
    `;
  }

  function renderBotStatus(data) {
    if (!data || !data.account) return;
    const a = data.account;
    const c = data.config || {};
    const px = data.prefix || "$";

    const orb = $("botOrb");
    const badge = $("botStatusBadge");
    const toggleBtn = $("botToggleBtn");
    const stepBtn = $("botStepBtn");

    orb.className = "bot-orb" + (data.kill_switch_hit ? " kill" : data.running ? " live" : "");
    badge.className = "bot-badge" + (data.kill_switch_hit ? " kill" : data.running ? " live" : "");
    badge.textContent = data.kill_switch_hit ? "KILL-SWITCH" : data.running ? "LIVE 24/7" : "PAUSED";
    toggleBtn.textContent = data.running ? "⏸ Pause" : "▶ Start 24/7";
    toggleBtn.className = (data.running ? "btn-ghost" : "btn-success") + " btn-sm";
    stepBtn.disabled = Boolean(data.cycle_busy);
    stepBtn.textContent = data.cycle_busy ? "Scanning..." : "Run 1 Cycle";

    $("botLastCycle").textContent = data.last_cycle_at ? data.last_cycle_at.split(" ")[1] : "RM0 Sim";
    $("botEquity").textContent = `${px}${Number(a.equity).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    const pnlEl = $("botNetPnl");
    pnlEl.textContent = `${a.net_pnl >= 0 ? "+" : ""}${px}${Math.abs(a.net_pnl).toFixed(2)} (${a.net_pnl_pct >= 0 ? "+" : ""}${a.net_pnl_pct.toFixed(2)}%)`;
    pnlEl.className = a.net_pnl >= 0 ? "pos" : "neg";
    $("botCashMeta").textContent = `Cash ${px}${Number(a.cash).toFixed(2)}`;
    if (data.regime && $("botRegimeText")) {
      const reg = data.regime;
      const p = String(reg.posture || "CAUTION");
      const el = $("botRegimeText");
      el.textContent = `${p} (${reg.exposure_cap_pct ?? 50}% size) • ${reg.benchmark || ""}`;
      el.className = p === "RISK-ON" ? "pos" : p === "DEFENSIVE" ? "neg" : "warn-txt";
      el.title = reg.summary || "";
    }

    if (data.correlation && $("botCorrText")) {
      const co = data.correlation;
      const st = String(co.status || "DIVERSIFIED");
      const el = $("botCorrText");
      el.textContent = co.max_pair
        ? `${st} (max ${co.max_corr} • ${co.max_pair})`
        : `${st} (avg ${co.avg_corr})`;
      el.className = st === "CONCENTRATED" ? "neg" : st === "MODERATE" ? "warn-txt" : "pos";
      el.title = `30-day return correlation across open positions (avg ${co.avg_corr}, max ${co.max_corr}). Bot skips new entries >= ${c.max_corr ?? 0.80}.`;
    }

    $("botWinRate").textContent = `${a.win_rate}%`;
    $("botOpenCount").textContent = `${a.open_count}/${c.max_positions || 3}`;
    $("botMaxDd").textContent = `-${a.max_drawdown_pct}%`;
    $("botFees").textContent = `${px}${Number(a.total_fees || 0).toFixed(2)}`;

    if (!botConfigSynced) {
      $("botMarketSel").value = c.market || "us_scalp";
      $("botStyleSel").value = c.style || "auto";
      $("botCfgCap").value = c.starting_capital || 1000;
      $("botCfgConf").value = c.min_confidence || 60;
      $("botCfgMaxPos").value = c.max_positions || 3;
      $("botCfgKill").value = c.max_daily_loss_pct || 3;
      $("botCfgInt").value = c.interval_sec || 180;
      botConfigSynced = true;
    }

    renderBotSparkline(data.equity_curve, a.starting_capital);

    const openList = $("botOpenList");
    const closeAllBtn = $("botCloseAllBtn");
    const openPos = data.open_positions || [];
    closeAllBtn.hidden = openPos.length === 0;
    if (!openPos.length) {
      openList.innerHTML = `<div class="muted" style="font-size:0.72rem">No open paper positions.</div>`;
    } else {
      openList.innerHTML = openPos
        .map((p) => {
          const cls = p.unrealized_pnl >= 0 ? "pos" : "neg";
          return `
            <div class="bot-pos-row">
              <div class="bot-pos-main">
                <strong>${esc(p.symbol)}</strong>
                <span class="bot-pos-tag">${esc(String(p.style || "").toUpperCase())} ${p.confidence}%</span>
                ${p.be_armed ? `<span class="bot-be-tag" title="Breakeven &amp; Trailing Stop active">BE+TRAIL</span>` : ""}
                <span class="${cls}" style="margin-left:auto;font-weight:800">${p.unrealized_pnl >= 0 ? "+" : ""}${px}${Math.abs(p.unrealized_pnl).toFixed(2)} (${p.unrealized_pct >= 0 ? "+" : ""}${p.unrealized_pct}%)</span>
                <button type="button" class="bot-x-btn" data-bot-close="${p.id}" title="Close position">×</button>
              </div>
              <div class="bot-pos-sub muted">
                ${p.shares} @ ${px}${fmtPrice(p.entry_price)} → ${px}${fmtPrice(p.last_price)} • SL ${px}${fmtPrice(p.stop_loss)} • TP ${px}${fmtPrice(p.take_profit)}
              </div>
            </div>`;
        })
        .join("");
      openList.querySelectorAll("[data-bot-close]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const res = await fetch(`/api/bot/close/${btn.dataset.botClose}`, { method: "POST" });
          if (res.ok) {
            renderBotStatus(await res.json());
            showToast("Bot position closed");
          }
        });
      });
    }

    const logList = $("botLogList");
    const logs = (data.logs || []).slice(0, 8);
    logList.innerHTML = logs.length
      ? logs
          .map((l) => {
            const t = String(l.ts || "").split(" ")[1] || "";
            return `<li class="blog-${esc(l.level)}"><span class="blog-t">${esc(t)}</span><span>${esc(l.message)}</span></li>`;
          })
          .join("")
      : `<li class="muted">Ready — press Run 1 Cycle or Start 24/7.</li>`;

    // Poll every 5s when running or busy, else 20s
    if (botPollTimer) clearTimeout(botPollTimer);
    botPollTimer = setTimeout(loadBotStatus, data.running || data.cycle_busy ? 5000 : 20000);
  }

  async function loadBotStatus() {
    try {
      const res = await fetch("/api/bot/status");
      if (res.ok) renderBotStatus(await res.json());
    } catch (_) {}
  }

  async function saveBotConfig(overrides = {}) {
    const payload = {
      market: $("botMarketSel").value,
      style: $("botStyleSel").value,
      starting_capital: Number($("botCfgCap").value || 1000),
      min_confidence: Number($("botCfgConf").value || 60),
      max_positions: Number($("botCfgMaxPos").value || 3),
      max_daily_loss_pct: Number($("botCfgKill").value || 3),
      interval_sec: Number($("botCfgInt").value || 180),
      ...overrides,
    };
    const res = await fetch("/api/bot/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (res.ok) {
      botConfigSynced = false;
      renderBotStatus(await res.json());
    }
  }

  $("botMarketSel")?.addEventListener("change", () => saveBotConfig());
  $("botStyleSel")?.addEventListener("change", () => saveBotConfig());
  $("botSaveCfgBtn")?.addEventListener("click", async () => {
    await saveBotConfig();
    showToast("Bot guardrails saved");
  });

  $("botToggleBtn")?.addEventListener("click", async () => {
    const isRunning = $("botStatusBadge").textContent === "LIVE 24/7";
    const res = await fetch(isRunning ? "/api/bot/stop" : "/api/bot/start", { method: "POST" });
    if (res.ok) {
      renderBotStatus(await res.json());
      showToast(isRunning ? "Auto Paper-Bot paused" : "Auto Paper-Bot started (24/7)");
    }
  });

  $("botStepBtn")?.addEventListener("click", async () => {
    const btn = $("botStepBtn");
    btn.disabled = true;
    btn.textContent = "Scanning...";
    try {
      const res = await fetch("/api/bot/step", { method: "POST" });
      if (res.ok) {
        renderBotStatus(await res.json());
        showToast("Bot cycle completed");
      }
    } finally {
      btn.disabled = false;
    }
  });

  $("botCloseAllBtn")?.addEventListener("click", async () => {
    const res = await fetch("/api/bot/close-all", { method: "POST" });
    if (res.ok) {
      renderBotStatus(await res.json());
      showToast("All bot positions closed");
    }
  });

  $("botResetBtn")?.addEventListener("click", async () => {
    const cap = Number($("botCfgCap").value || 1000);
    const res = await fetch("/api/bot/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ starting_capital: cap }),
    });
    if (res.ok) {
      botConfigSynced = false;
      renderBotStatus(await res.json());
      showToast("Paper bot reset");
    }
  });

  // ---------- Quant & Risk Lab (Backtest, Risk X-Ray, Shadow Replay, Cache) ----------
  let lastXrayMd = "";

  document.querySelectorAll(".qtab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".qtab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".qpane").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $("qpane-" + btn.dataset.qtab)?.classList.add("active");
      if (btn.dataset.qtab === "cache") loadCacheStats();
    });
  });

  $("runBtBtn")?.addEventListener("click", async () => {
    const out = $("btOutput");
    const sym = ($("btSymbol").value || "").trim().toUpperCase();
    if (!sym) return;
    out.innerHTML = `<span class="muted">Running walk-forward backtest on ${esc(sym)}...</span>`;
    try {
      const mkt = sym.endsWith(".KL") ? "bursa" : sym.endsWith("-USD") ? "crypto" : currentMarket;
      const res = await fetch("/api/quant/backtest", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          symbol: sym,
          market: mkt,
          style: $("btStyle").value,
          period: $("btPeriod").value,
          capital: Number($("budgetInput")?.value || 1000),
        }),
      });
      const d = await res.json();
      if (!res.ok || !d.ok) throw new Error(d.error || d.detail || "Backtest failed");
      const f = d.full;
      const ins = d.walk_forward.in_sample;
      const oos = d.walk_forward.out_of_sample;
      const vCls = d.verdict === "PASS" ? "pos" : d.verdict === "FAIL" ? "neg" : "warn-txt";
      const la = d.lookahead_check || { passed: true, note: "" };
      const laBadge = la.passed
        ? `<span class="pos" title="${esc(la.note)}">✓ Zero Lookahead</span>`
        : `<span class="neg" title="${esc(la.note)}">⚠ Lookahead Warning</span>`;
      out.innerHTML = `
        <div class="qsummary"><strong class="${vCls}">[${esc(d.verdict)}]</strong> ${esc(d.verdict_note)} • ${laBadge} <span class="muted">(${esc(d.source)})</span></div>
        <div class="qgrid">
          <div><span>STRATEGY RET</span><strong class="${f.return_pct >= 0 ? "pos" : "neg"}">${f.return_pct >= 0 ? "+" : ""}${f.return_pct}%</strong></div>
          <div><span>BUY &amp; HOLD</span><strong>${f.buy_hold_pct >= 0 ? "+" : ""}${f.buy_hold_pct}%</strong></div>
          <div><span>WIN / PF</span><strong>${f.win_rate}% • ${f.profit_factor}</strong></div>
          <div><span>MAX DD / SHARPE</span><strong>-${f.max_drawdown_pct}% • ${f.sharpe}</strong></div>
        </div>
        <div class="qwf">
          <div><strong>In-Sample (70%):</strong> ${ins.return_pct >= 0 ? "+" : ""}${ins.return_pct}% • Win ${ins.win_rate}% • PF ${ins.profit_factor} (${ins.trades} trades)</div>
          <div><strong>Out-of-Sample (30%):</strong> <span class="${oos.return_pct >= 0 ? "pos" : "neg"}">${oos.return_pct >= 0 ? "+" : ""}${oos.return_pct}%</span> • Win ${oos.win_rate}% • PF ${oos.profit_factor} (${oos.trades} trades)</div>
        </div>`;
    } catch (err) {
      out.innerHTML = `<span class="neg">${esc(err.message)}</span>`;
    }
  });

  $("runHyperoptBtn")?.addEventListener("click", async () => {
    const out = $("btOutput");
    const sym = ($("btSymbol").value || "").trim().toUpperCase();
    if (!sym) return;
    out.innerHTML = `<span class="muted">Running RM0 Hyperopt grid search on ${esc(sym)}...</span>`;
    try {
      const mkt = sym.endsWith(".KL") ? "bursa" : sym.endsWith("-USD") ? "crypto" : currentMarket;
      const res = await fetch("/api/quant/hyperopt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          symbol: sym,
          market: mkt,
          style: $("btStyle").value,
          period: $("btPeriod").value,
          capital: Number($("budgetInput")?.value || 1000),
        }),
      });
      const d = await res.json();
      if (!res.ok || !d.ok) throw new Error(d.error || d.detail || "Hyperopt failed");
      const bp = d.best_params;
      const ins = d.in_sample;
      const oos = d.out_of_sample;
      out.innerHTML = `
        <div class="qsummary"><strong class="${d.improved_oos ? "pos" : "warn-txt"}">[HYPEROPT • ${d.evaluated_combos} COMBOS]</strong> ${esc(d.verdict_note)}</div>
        <div class="qgrid">
          <div><span>BEST SL / TP</span><strong>${bp.sl_mult}x / ${bp.tp_mult}x ATR</strong></div>
          <div><span>BEST RSI BAND</span><strong>${bp.rsi_low} – ${bp.rsi_high}</strong></div>
          <div><span>OPT OOS RET</span><strong class="${oos.return_pct >= 0 ? "pos" : "neg"}">${oos.return_pct >= 0 ? "+" : ""}${oos.return_pct}%</strong></div>
          <div><span>BASE OOS RET</span><strong>${d.baseline_oos_return_pct >= 0 ? "+" : ""}${d.baseline_oos_return_pct}%</strong></div>
        </div>
        <div class="qwf">
          <div><strong>In-Sample (70%):</strong> ${ins.return_pct >= 0 ? "+" : ""}${ins.return_pct}% • Win ${ins.win_rate}% • PF ${ins.profit_factor} (${ins.trades} trades)</div>
          <div><strong>Out-of-Sample (30%):</strong> <span class="${oos.return_pct >= 0 ? "pos" : "neg"}">${oos.return_pct >= 0 ? "+" : ""}${oos.return_pct}%</span> • Win ${oos.win_rate}% • PF ${oos.profit_factor} (${oos.trades} trades)</div>
        </div>`;
    } catch (err) {
      out.innerHTML = `<span class="neg">${esc(err.message)}</span>`;
    }
  });

  $("sweepBtBtn")?.addEventListener("click", async () => {
    const out = $("btOutput");
    const btn = $("sweepBtBtn");
    const mkt = currentMarket === "forex_trial" ? "us_scalp" : currentMarket;
    btn.disabled = true;
    out.innerHTML = `<span class="muted">Sweeping entire ${esc(mkt)} watchlist (Walk-Forward after fees)...</span>`;
    try {
      const res = await fetch("/api/quant/backtest-sweep", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          market: mkt,
          style: $("btStyle").value,
          period: $("btPeriod").value,
          capital: Number($("budgetInput")?.value || 1000),
        }),
      });
      const d = await res.json();
      if (!res.ok || !d.ok) throw new Error(d.detail || "Sweep failed");
      const rows = (d.rows || [])
        .map((r) => {
          const cls = r.verdict === "PASS" ? "pos" : r.verdict === "FAIL" ? "neg" : "warn-txt";
          return `<tr>
            <td><strong>${esc(r.symbol)}</strong></td>
            <td class="${cls}"><strong>${esc(r.verdict)}</strong></td>
            <td class="${r.full_ret_pct >= 0 ? "pos" : "neg"}">${r.full_ret_pct >= 0 ? "+" : ""}${r.full_ret_pct}%</td>
            <td class="${r.oos_ret_pct >= 0 ? "pos" : "neg"}">${r.oos_ret_pct >= 0 ? "+" : ""}${r.oos_ret_pct}%</td>
            <td>${r.win_rate}% / ${r.profit_factor}</td>
            <td>-${r.max_dd_pct}%</td>
          </tr>`;
        })
        .join("");
      out.innerHTML = `
        <div class="qsummary"><strong>${esc(d.market_label)}</strong> (${esc(d.style.toUpperCase())} • ${esc(d.period)}): <span class="pos"><b>${d.pass_count} PASS</b></span> • <span class="warn-txt">${d.marginal_count} MARGINAL</span> • <span class="neg">${d.fail_count} FAIL</span> (${d.tested} tested)</div>
        <div class="table-wrap"><table class="qtable"><thead><tr><th>Asset</th><th>WF</th><th>Full</th><th>OOS 30%</th><th>Win/PF</th><th>Max DD</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    } catch (err) {
      out.innerHTML = `<span class="neg">${esc(err.message)}</span>`;
    } finally {
      btn.disabled = false;
    }
  });

  $("runXrayBtn")?.addEventListener("click", async () => {
    const out = $("xrayOutput");
    out.innerHTML = `<span class="muted">Computing VaR/CVaR, drawdowns &amp; volatility contribution...</span>`;
    try {
      const raw = ($("xraySymbols").value || "").trim();
      const syms = raw ? raw.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean) : [];
      const res = await fetch("/api/quant/risk-xray", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ symbols: syms }),
      });
      const d = await res.json();
      if (!res.ok || !d.ok) throw new Error(d.error || d.detail || "Risk X-Ray failed");
      lastXrayMd = d.markdown_report || "";
      $("copyXrayMdBtn").hidden = !lastXrayMd;
      const m = d.metrics;
      const eps = (d.drawdown_episodes || [])
        .map((e) => `<li><strong>${e.depth_pct}%</strong> (${esc(e.peak_date)} → ${esc(e.trough_date)} • ${e.open ? '<span class="neg">OPEN</span>' : esc(e.recovery_date)} • ${e.duration_bars}d)</li>`)
        .join("");
      const vols = (d.vol_contributions || [])
        .map((v) => `<span class="qchip">${esc(v.symbol)} <b>${v.vol_contrib_pct}%</b> risk</span>`)
        .join("");
      out.innerHTML = `
        <div class="qsummary"><strong>${esc(d.source_label)}</strong> (${d.bars}d) • Corr: <strong>${esc(d.correlation?.status || "-")}</strong> (${d.correlation?.avg_corr ?? 0})</div>
        <div class="qgrid">
          <div><span>VaR / CVaR 95%</span><strong class="neg">${m.var_95_pct}% / ${m.cvar_95_pct}%</strong></div>
          <div><span>VaR / CVaR 99%</span><strong class="neg">${m.var_99_pct}% / ${m.cvar_99_pct}%</strong></div>
          <div><span>SHARPE / SORTINO</span><strong>${m.sharpe} / ${m.sortino}</strong></div>
          <div><span>MAX DRAWDOWN</span><strong class="neg">${m.max_drawdown_pct}%${m.open_drawdown ? " (OPEN)" : ""}</strong></div>
        </div>
        <div class="qchips">${vols}</div>
        ${eps ? `<ul class="qlist">${eps}</ul>` : ""}`;
    } catch (err) {
      out.innerHTML = `<span class="neg">${esc(err.message)}</span>`;
    }
  });

  $("copyXrayMdBtn")?.addEventListener("click", () => {
    if (lastXrayMd) copyValue(lastXrayMd, "Risk X-Ray Markdown");
  });

  $("runShadowBtn")?.addEventListener("click", async () => {
    const out = $("shadowOutput");
    out.innerHTML = `<span class="muted">Replaying closed journal.db trades against strict SL/TP...</span>`;
    try {
      const src = $("shadowSource").value;
      const res = await fetch(`/api/quant/shadow-replay?source=${encodeURIComponent(src)}`);
      const d = await res.json();
      if (!res.ok || !d.ok) throw new Error(d.detail || "Replay failed");
      if (!d.trades_count) {
        out.innerHTML = `<span class="muted">${esc(d.summary)}</span>`;
        return;
      }
      const rows = (d.items || [])
        .slice(0, 6)
        .map((i) => `<li><strong>${esc(i.symbol)}</strong> [${esc(i.source)}] Actual <span class="${i.actual_pnl >= 0 ? "pos" : "neg"}">${i.actual_pnl >= 0 ? "+" : ""}${i.actual_pnl}</span> vs Shadow <strong>${i.shadow_pnl >= 0 ? "+" : ""}${i.shadow_pnl}</strong> (${esc(i.shadow_reason)}) • Gap <b>${i.discipline_gap >= 0 ? "+" : ""}${i.discipline_gap}</b></li>`)
        .join("");
      out.innerHTML = `
        <div class="qsummary">${esc(d.summary)}</div>
        <div class="qgrid">
          <div><span>TRADES REPLAYED</span><strong>${d.trades_count}</strong></div>
          <div><span>ACTUAL P&amp;L</span><strong class="${d.actual_total_pnl >= 0 ? "pos" : "neg"}">${d.actual_total_pnl >= 0 ? "+" : ""}${d.actual_total_pnl}</strong></div>
          <div><span>SHADOW RULE P&amp;L</span><strong>${d.shadow_total_pnl >= 0 ? "+" : ""}${d.shadow_total_pnl}</strong></div>
          <div><span>DISCIPLINE GAP</span><strong class="${d.discipline_gap >= 0 ? "pos" : "neg"}">${d.discipline_gap >= 0 ? "+" : ""}${d.discipline_gap}</strong></div>
        </div>
        <ul class="qlist">${rows}</ul>`;
    } catch (err) {
      out.innerHTML = `<span class="neg">${esc(err.message)}</span>`;
    }
  });

  async function loadCacheStats() {
    const out = $("cacheOutput");
    if (!out) return;
    try {
      const res = await fetch("/api/quant/cache-stats");
      const d = await res.json();
      const recent = (d.recent || [])
        .map((r) => `<span class="qchip">${esc(r.symbol)} (${esc(r.interval)}) • ${r.bars} bars • ${esc(r.source)}</span>`)
        .join("");
      out.innerHTML = `
        <div class="qsummary"><strong>${d.cached_series}</strong> cached series • <strong>${d.total_bars}</strong> bars • <strong>${d.size_kb} KB</strong> on Data D:</div>
        <div class="qchips">${recent || '<span class="muted">Cache empty — run a backtest or Risk X-Ray to populate.</span>'}</div>`;
    } catch (err) {
      out.innerHTML = `<span class="neg">${esc(err.message)}</span>`;
    }
  }
  $("refreshCacheBtn")?.addEventListener("click", loadCacheStats);

  // ---------- Universal Cross-Platform Market Search Bar ----------
  let searchDebounce = null;
  let lastSearchHits = [];

  function closeSearchDropdown() {
    const dd = $("globalSearchDropdown");
    if (dd) dd.hidden = true;
  }

  async function selectGlobalMarketItem(item) {
    closeSearchDropdown();
    if (!item || !item.symbol) return;
    const sym = String(item.symbol).toUpperCase();
    const mkt = item.market || "us_scalp";

    // Pre-fill Backtest Lab symbol too
    if ($("btSymbol")) $("btSymbol").value = sym;
    if ($("globalSearchInput")) $("globalSearchInput").value = `${sym} — ${item.name || sym}`;

    // Switch active market tab if different
    const tabBtn = document.querySelector(`.tab-btn[data-market="${mkt}"]`);
    if (tabBtn && currentMarket !== mkt) {
      tabBtn.click();
    }

    // If card already exists in current scan, expand & scroll straight to it
    const existing = [...document.querySelectorAll(".stock-card")].find((c) => c.dataset.symbol === sym);
    if (existing && currentMarket === mkt) {
      existing.classList.add("expanded");
      expandedSymbols.add(sym);
      const hint = existing.querySelector(".expand-hint");
      if (hint) hint.textContent = "Hide ▴";
      existing.scrollIntoView({ behavior: "smooth", block: "center" });
      existing.classList.add("flash");
      setTimeout(() => existing.classList.remove("flash"), 1500);
      return;
    }

    // Otherwise add to customTickers & trigger live scan, then expand it
    if ($("customTickers")) $("customTickers").value = sym;
    expandedSymbols.add(sym);
    showToast(`Scanning ${sym} (${item.market_tag || mkt})...`);
    await runScan();
    const card = [...document.querySelectorAll(".stock-card")].find((c) => c.dataset.symbol === sym);
    if (card) {
      card.scrollIntoView({ behavior: "smooth", block: "center" });
      card.classList.add("flash");
      setTimeout(() => card.classList.remove("flash"), 1500);
    }
  }

  $("globalSearchInput")?.addEventListener("input", (e) => {
    const q = e.target.value.trim();
    const dd = $("globalSearchDropdown");
    if (!dd) return;
    if (!q) {
      closeSearchDropdown();
      return;
    }
    if (searchDebounce) clearTimeout(searchDebounce);
    searchDebounce = setTimeout(async () => {
      try {
        const res = await fetch(`/api/search?q=${encodeURIComponent(q)}`);
        if (!res.ok) return;
        const data = await res.json();
        lastSearchHits = data.results || [];
        if (!lastSearchHits.length) {
          dd.innerHTML = `<div class="gsearch-empty muted">No match for "${esc(q)}" — press Enter to scan directly.</div>`;
        } else {
          dd.innerHTML = lastSearchHits
            .map(
              (r, i) => `
              <button type="button" class="gsearch-item" data-sidx="${i}">
                <span class="gsearch-tag gtag-${esc(r.market)}">${esc(r.market_tag)}</span>
                <strong class="gsearch-sym">${esc(r.symbol)}</strong>
                <span class="gsearch-name">${esc(r.name)}</span>
                <span class="gsearch-exch muted">${esc(r.exchange || "")}</span>
              </button>`
            )
            .join("");
          dd.querySelectorAll(".gsearch-item").forEach((btn) => {
            btn.addEventListener("click", () => selectGlobalMarketItem(lastSearchHits[Number(btn.dataset.sidx)]));
          });
        }
        dd.hidden = false;
      } catch (_) {}
    }, 200);
  });

  $("globalSearchInput")?.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeSearchDropdown();
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      if (lastSearchHits.length) {
        selectGlobalMarketItem(lastSearchHits[0]);
      } else {
        const raw = e.target.value.trim().toUpperCase();
        if (!raw) return;
        const mkt = raw.endsWith(".KL") || /^\d{4}$/.test(raw) ? "bursa" : raw.endsWith("-USD") ? "crypto" : currentMarket;
        selectGlobalMarketItem({ symbol: raw, name: raw, market: mkt, market_tag: mkt.toUpperCase() });
      }
    }
  });

  document.addEventListener("click", (e) => {
    if (!$("globalSearchWrap")?.contains(e.target)) closeSearchDropdown();
  });

  updateSessionClock();
  setInterval(updateSessionClock, 30000);
  loadTelegramConfig();
  loadJournal();
  loadBotStatus();
  loadMarketRegime(currentMarket);
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => loadMarketRegime(btn.dataset.market));
  });
})();
