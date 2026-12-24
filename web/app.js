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

    ["pillScout", "pillChartist", "pillFund", "pillSentinel", "pillRisk", "pillPricer", "pillTac"].forEach((id) => {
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

  updateSessionClock();
  setInterval(updateSessionClock, 30000);
  loadTelegramConfig();
  loadJournal();
})();
