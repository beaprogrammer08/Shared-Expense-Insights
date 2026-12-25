/* Shared Expense Insights — static Vercel dashboard (no external runtime dependencies) */
(function () {
  "use strict";

  const TABS = [
    ["overview", "🏠 Overview"],
    ["survey", "📝 Survey"],
    ["reddit", "💬 Reddit"],
    ["youtube", "🎥 YouTube"],
    ["reviews", "⭐ App Reviews"],
    ["delays", "🧭 Why delays happen"],
    ["works", "✅ What works"],
    ["opportunities", "💡 Opportunities"],
    ["evidence", "🔎 Evidence"],
    ["ops", "⚙️ Ops / Freshness"],
  ];

  const SOURCE_ORDER = ["google_form", "reddit", "youtube", "play_store", "app_store"];
  let DATA = { records: [], sync_state: [], source_labels: {}, generated_at: null };
  let state = {
    sources: new Set(), groups: new Set(), expenses: new Set(), problems: new Set(),
    from: "", to: "", q: "", tab: "overview", evidencePage: 1,
  };
  let options = { sources: [], groups: [], expenses: [], problems: [] };

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  const fmt = (n) => Number(n || 0).toLocaleString("en-IN");
  const pct = (a, b) => (b ? Math.round((a / b) * 100) + "%" : "0%");
  const day = (iso) => iso ? String(iso).slice(0, 10) : "—";
  const dtShort = (iso) => iso ? String(iso).replace("T", " ").slice(0, 16) + " UTC" : "—";
  const slug = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "-");
  const srcLabel = (s) => DATA.source_labels[s] || s;

  function uniqCounts(field) {
    const m = new Map();
    for (const r of DATA.records) {
      const vals = Array.isArray(r[field]) ? r[field] : (r[field] ? [r[field]] : []);
      for (const v of vals) if (v) m.set(v, (m.get(v) || 0) + 1);
    }
    return [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }

  function initOptions() {
    // Include all canonical sources even when a source has no collected records yet
    // (e.g. Reddit without official API credentials), so "All sources selected" is accurate.
    options.sources = SOURCE_ORDER.slice()
      .concat(Object.keys(DATA.source_labels).filter((s) => !SOURCE_ORDER.includes(s)));
    options.groups = uniqCounts("group_type").map((x) => x[0]);
    options.expenses = uniqCounts("expense_type").map((x) => x[0]);
    options.problems = uniqCounts("problems").map((x) => x[0]);
    state.sources = new Set(options.sources);
    state.groups = new Set(options.groups);
    state.expenses = new Set(options.expenses);
    state.problems = new Set(options.problems);
    const dates = DATA.records.map((r) => String(r.collected_at || "").slice(0, 10)).filter(Boolean).sort();
    $("dateFrom").value = dates[0] || "";
    $("dateTo").value = dates[dates.length - 1] || "";
    $("dateFrom").min = $("dateTo").min = dates[0] || "";
    $("dateFrom").max = $("dateTo").max = dates[dates.length - 1] || "";
  }

  function labelFor(kind, sel, all) {
    const opts = options[kind];
    if (sel.size === opts.length) return all;
    if (sel.size === 0) return "None selected";
    if (sel.size === 1) return kind === "sources" ? srcLabel([...sel][0]) : [...sel][0];
    return `Multiple selected (${sel.size})`;
  }

  function setupDropdown(key, field, allLabel, btnId, menuId) {
    const btn = $(btnId), menu = $(menuId);
    const render = () => {
      btn.textContent = labelFor(key, state[field], allLabel);
      menu.innerHTML = `<label><input type="checkbox" data-all="1" ${state[field].size === options[key].length ? "checked" : ""}/> <b>Select all</b></label>` +
        options[key].map((v) => {
          const value = key === "sources" ? srcLabel(v) : v;
          return `<label><input type="checkbox" value="${esc(v)}" ${state[field].has(v) ? "checked" : ""}/> ${esc(value)}</label>`;
        }).join("");
    };
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const open = menu.hidden;
      document.querySelectorAll(".dropdown-menu").forEach((m) => m.hidden = true);
      menu.hidden = !open;
      btn.setAttribute("aria-expanded", String(open));
      if (open) render();
    });
    menu.addEventListener("change", (e) => {
      const el = e.target;
      if (el.dataset.all) {
        state[field] = el.checked ? new Set(options[key]) : new Set();
      } else {
        if (el.checked) state[field].add(el.value); else state[field].delete(el.value);
      }
      render();
      refresh();
    });
    render();
    return render;
  }

  let renderDropdowns = [];
  function buildFilters() {
    renderDropdowns = [
      setupDropdown("sources", "sources", "All sources selected", "sourceBtn", "sourceMenu"),
      setupDropdown("groups", "groups", "All groups", "groupBtn", "groupMenu"),
      setupDropdown("expenses", "expenses", "All expense types", "expenseBtn", "expenseMenu"),
      setupDropdown("problems", "problems", "All problems", "problemBtn", "problemMenu"),
    ];
    document.addEventListener("click", () => {
      document.querySelectorAll(".dropdown-menu").forEach((m) => m.hidden = true);
      document.querySelectorAll(".dropdown-toggle").forEach((b) => b.setAttribute("aria-expanded", "false"));
    });
    ["dateFrom", "dateTo", "searchInput"].forEach((id) => {
      $(id).addEventListener("input", () => {
        state.from = $("dateFrom").value;
        state.to = $("dateTo").value;
        state.q = $("searchInput").value.trim().toLowerCase();
        state.evidencePage = 1;
        refresh();
      });
    });
    $("resetFilters").addEventListener("click", () => {
      state.sources = new Set(options.sources);
      state.groups = new Set(options.groups);
      state.expenses = new Set(options.expenses);
      state.problems = new Set(options.problems);
      $("dateFrom").value = $("dateFrom").min;
      $("dateTo").value = $("dateTo").max;
      state.from = $("dateFrom").value;
      state.to = $("dateTo").value;
      state.q = "";
      $("searchInput").value = "";
      state.evidencePage = 1;
      renderDropdowns.forEach((f) => f());
      refresh();
    });
  }

  function filtered() {
    const listHas = (rec, field, sel) => {
      if (sel.size === options[field === "group_type" ? "groups" : field === "expense_type" ? "expenses" : "problems"].length) return true;
      const vals = Array.isArray(rec[field]) ? rec[field] : (rec[field] ? [rec[field]] : []);
      return vals.some((v) => sel.has(v));
    };
    return DATA.records.filter((r) => {
      if (!state.sources.has(r.source)) return false;
      const d = String(r.collected_at || "").slice(0, 10);
      if (state.from && d < state.from) return false;
      if (state.to && d > state.to) return false;
      if (!listHas(r, "group_type", state.groups)) return false;
      if (!listHas(r, "expense_type", state.expenses)) return false;
      if (!listHas(r, "problems", state.problems)) return false;
      if (state.q) {
        const hay = [r.title, r.content, r.evidence_quote, r.what_happened, r.why_settlement_delayed,
          r.product_opportunity, r.author].join(" ").toLowerCase();
        if (!hay.includes(state.q)) return false;
      }
      return true;
    });
  }

  function topCounts(recs, field, n = 8) {
    const m = new Map();
    for (const r of recs) {
      const vals = Array.isArray(r[field]) ? r[field] : (r[field] ? [r[field]] : []);
      for (const v of vals) if (v) m.set(v, (m.get(v) || 0) + 1);
    }
    return [...m.entries()].sort((a, b) => b[1] - a[1]).slice(0, n);
  }

  function barChart(items, total, teal) {
    if (!items.length) return `<p class="empty">No data for the selected filters.</p>`;
    const max = Math.max(...items.map((x) => x[1]), 1);
    return `<div class="bars">` + items.map(([label, n]) => `
      <div class="bar-row">
        <div class="bar-label" title="${esc(label)}">${esc(label)}</div>
        <div class="bar-track"><div class="bar-fill ${teal ? "teal" : ""}" style="width:${Math.max(2, (n / max) * 100)}%"></div></div>
        <div class="bar-val">${fmt(n)} · ${pct(n, total)}</div>
      </div>`).join("") + `</div>`;
  }

  function stageFunnel(recs) {
    const order = ["Added", "Requested", "Promised", "Initiated", "Completed", "Marked settled"];
    const m = new Map();
    for (const r of recs) {
      const s = r.settlement_stage || "Unknown";
      m.set(s, (m.get(s) || 0) + 1);
    }
    const entries = order.filter((k) => m.has(k)).map((k) => [k, m.get(k)])
      .concat([...m.entries()].filter(([k]) => !order.includes(k)));
    return barChart(entries, recs.length, true);
  }

  function opportunityMatrix(recs) {
    const now = Date.now();
    const rows = [];
    for (const r of recs) {
      const ageDays = r.collected_at ? Math.max(0, (now - Date.parse(r.collected_at)) / 86400000) : 30;
      const rec = 1 / (1 + (isNaN(ageDays) ? 30 : ageDays));
      for (const p of (r.problems || [])) {
        if (!p) continue;
        rows.push({ problem: p, source: r.source, recency: rec, quote: r.evidence_quote || (r.content || "").slice(0, 240), idea: r.product_opportunity || "" });
      }
    }
    const m = new Map();
    for (const x of rows) {
      const o = m.get(x.problem) || { problem: x.problem, frequency: 0, recency_score: 0, sources: new Set(), sample_quote: "", sample_opportunity: "" };
      o.frequency += 1;
      o.recency_score += x.recency;
      o.sources.add(x.source);
      o.sample_quote = x.quote || o.sample_quote;
      o.sample_opportunity = x.idea || o.sample_opportunity;
      m.set(x.problem, o);
    }
    const arr = [...m.values()].map((o) => ({ ...o, sources: o.sources.size }));
    const mx = (k) => Math.max(...arr.map((x) => x[k]), 1);
    for (const o of arr) {
      o.priority_score = +(0.5 * (o.frequency / mx("frequency")) + 0.3 * (o.recency_score / mx("recency_score")) + 0.2 * (o.sources / mx("sources"))).toFixed(3);
    }
    return arr.sort((a, b) => b.priority_score - a.priority_score || b.frequency - a.frequency);
  }

  function scatterSVG(opp) {
    if (!opp.length) return `<p class="empty">No classified themes for the selected filters.</p>`;
    const w = 720, h = 300, pad = 55;
    const maxF = Math.max(...opp.map((o) => o.frequency), 1);
    const maxS = Math.max(...opp.map((o) => o.sources), 1);
    const maxR = Math.max(...opp.map((o) => o.recency_score), 1);
    const X = (f) => pad + (f / maxF) * (w - pad - 30);
    const Y = (s) => h - pad - (s / maxS) * (h - pad - 25);
    const R = (r) => 5 + 13 * (r / maxR);
    const grid = [0, .25, .5, .75, 1].map((t) => {
      const y = h - pad - t * (h - pad - 25);
      const x = pad + t * (w - pad - 30);
      return `<line x1="${pad}" y1="${y}" x2="${w - 20}" y2="${y}" stroke="#e9edf5"/>
              <line x1="${x}" y1="${pad - 10}" x2="${x}" y2="${h - pad}" stroke="#e9edf5"/>`;
    }).join("");
    const dots = opp.map((o, i) => {
      const color = o.priority_score >= .7 ? "#d94f3d" : o.priority_score >= .45 ? "#2f5fe0" : "#0f8b72";
      return `<g><circle cx="${X(o.frequency)}" cy="${Y(o.sources)}" r="${R(o.recency_score)}" fill="${color}" fill-opacity=".72" stroke="#fff" stroke-width="1.5">
        <title>${esc(o.problem)} — frequency ${o.frequency}, ${o.sources} source(s), priority ${o.priority_score}</title></circle>
        <text x="${X(o.frequency)}" y="${Y(o.sources) - R(o.recency_score) - 5}" text-anchor="middle" font-size="10" fill="#3b4a60">${esc(o.problem.slice(0, 22))}</text></g>`;
    }).join("");
    return `<svg class="scatter" viewBox="0 0 ${w} ${h}" role="img" aria-label="Opportunity matrix">
      ${grid}
      <text x="${w / 2}" y="${h - 12}" text-anchor="middle" font-size="12" fill="#5b6779">Frequency (how often seen) →</text>
      <text x="16" y="${h / 2}" transform="rotate(-90 16 ${h / 2})" text-anchor="middle" font-size="12" fill="#5b6779">Source coverage →</text>
      <text x="${w - 20}" y="18" text-anchor="end" font-size="10.5" fill="#5b6779">Bubble size = recency · Red = highest priority</text>
      ${dots}
    </svg>`;
  }

  function sourceBadge(r) {
    const s = r.last_status || "never";
    const cls = s === "success" ? "ok" : s === "failed" ? "err" : "warn";
    return `<span class="tag ${cls}">${esc(s)}</span>`;
  }

  function evidenceTable(recs, n = 25, opts = {}) {
    if (!recs.length) return `<p class="empty">No evidence for this view. Try widening your filters.</p>`;
    const rows = recs.slice(0, n);
    const showConfidence = opts.confidence;
    return `<div class="table-wrap"><table><thead><tr>
      <th>Collected</th><th>Source</th><th>What the user said (evidence)</th>
      ${opts.stage ? `<th>Where it got stuck</th>` : ""}
      ${opts.delay ? `<th>Why delayed</th>` : ""}
      ${opts.idea ? `<th>Product idea</th>` : ""}
      ${showConfidence ? `<th>Confidence / mode</th><th>Status</th>` : ""}
      <th>Link</th>
    </tr></thead><tbody>` + rows.map((r) => `<tr>
      <td class="small">${day(r.collected_at)}</td>
      <td><span class="tag blue">${esc(r.source_label)}</span></td>
      <td class="quote">${esc(r.evidence_quote || (r.content || "").slice(0, 300))}</td>
      ${opts.stage ? `<td>${esc(r.settlement_stage || "—")}</td>` : ""}
      ${opts.delay ? `<td>${esc(r.why_settlement_delayed || "—")}</td>` : ""}
      ${opts.idea ? `<td>${esc(r.product_opportunity || "—")}</td>` : ""}
      ${showConfidence ? `<td>${r.confidence == null ? "—" : Number(r.confidence).toFixed(2)} · ${esc(r.analysis_mode || "—")}</td>
        <td>${r.analyzed ? `<span class="tag ok">analyzed</span>` : `<span class="tag warn">pending</span>`}</td>` : ""}
      <td>${r.source_url ? `<a href="${esc(r.source_url)}" target="_blank" rel="noopener">Open ↗</a>` : "—"}</td>
    </tr>`).join("") + `</tbody></table></div>` +
      (recs.length > n ? `<p class="small">Showing ${n} of ${fmt(recs.length)} matching records. Use the Evidence tab or search to explore more.</p>` : "");
  }

  function evidenceCard(r) {
    const fields = (r.content || "").split("\n").filter((l) => l.includes(":"));
    const kv = fields.length > 2
      ? `<div class="table-wrap"><table><tbody>${fields.map((l) => {
          const i = l.indexOf(":");
          return `<tr><td style="width:42%;font-weight:600">${esc(l.slice(0, i))}</td><td>${esc(l.slice(i + 1).trim())}</td></tr>`;
        }).join("")}</tbody></table></div>`
      : `<div class="q">${esc(r.evidence_quote || r.content || r.title)}</div>`;
    return `<div class="evidence-card">
      <div class="head">
        <span class="tag blue">${esc(r.source_label)}</span>
        <span>${day(r.created_at_source || r.collected_at)}</span>
        <span>· collected ${day(r.collected_at)}</span>
        ${r.settlement_stage ? `<span class="tag">${esc(r.settlement_stage)}</span>` : ""}
        ${r.source_url ? `<a href="${esc(r.source_url)}" target="_blank" rel="noopener">Source ↗</a>` : ""}
      </div>
      ${kv}
      <div class="meta">${(r.problems || []).map((p) => `<span class="tag warn">${esc(p)}</span>`).join("")}
        ${r.why_settlement_delayed ? `<div><b>Why delayed:</b> ${esc(r.why_settlement_delayed)}</div>` : ""}
        ${r.product_opportunity ? `<div><b>Opportunity:</b> ${esc(r.product_opportunity)}</div>` : ""}
      </div>
    </div>`;
  }

  function renderOverview(recs) {
    const opp = opportunityMatrix(recs);
    const completed = recs.filter((r) => /complet|settled|paid/i.test(r.settlement_stage || ""));
    const top = opp[0];
    const delay = topCounts(recs.filter((r) => r.why_settlement_delayed), "why_settlement_delayed", 1)[0];
    const method = topCounts(recs, "settlement_method", 1)[0];
    return `
      <h2>Overview</h2>
      <p class="sub">What the evidence says across ${fmt(recs.length)} filtered records — identified, quantified and compared against the business metric.</p>
      <div class="cards">
        <div class="card"><div class="n">${fmt(recs.length)}</div><div class="t">Records in view</div><div class="d">${fmt(DATA.records.filter((r) => r.analyzed).length)} of ${fmt(DATA.records.length)} analyzed overall</div></div>
        <div class="card"><div class="n">${pct(completed.length, recs.length)}</div><div class="t">Completed / settled signals</div><div class="d">${fmt(completed.length)} records explicitly mention completion</div></div>
        <div class="card"><div class="n">${fmt(opp.length)}</div><div class="t">Recurring problem themes</div><div class="d">Tracked across ${new Set(recs.map((r) => r.source)).size} sources</div></div>
        <div class="card"><div class="n">${top ? esc(top.problem) : "—"}</div><div class="t">Top opportunity area</div><div class="d">${top ? `${fmt(top.frequency)} mentions · ${top.sources} source(s) · priority ${top.priority_score}` : "No classified themes"}</div></div>
      </div>
      ${top ? `<div class="callout blue"><b>Top opportunity:</b> Solve <b>${esc(top.problem)}</b> first — it appears ${fmt(top.frequency)} times across ${top.sources} source(s). Suggested direction: ${esc(top.sample_opportunity || "See Opportunities tab for evidence.")}</div>` : ""}
      <div class="two-col">
        <div><h3>Where the data comes from</h3>${barChart(SOURCE_ORDER.filter((s) => recs.some((r) => r.source === s)).map((s) => [srcLabel(s), recs.filter((r) => r.source === s).length]), recs.length)}</div>
        <div><h3>Settlement journey (stage funnel)</h3>${stageFunnel(recs)}</div>
      </div>
      <div class="two-col">
        <div><h3>Recurring problems</h3>${barChart(topCounts(recs, "problems", 10), recs.length)}</div>
        <div><h3>How settlements happen</h3>${barChart(topCounts(recs, "settlement_method", 8), recs.length, true)}</div>
      </div>
      <div class="callout amber"><b>Key signals:</b> most frequent delay reason — <b>${delay ? esc(delay[0].slice(0, 160)) : "not specified"}</b>; most common settlement method — <b>${method ? esc(method[0]) : "not specified"}</b>. Read these alongside the “What works” tab, since public complaints over-represent unresolved dues while quiet successes leave little trace.</div>
    `;
  }

  function renderSourceTab(recs, source, emptyMsg) {
    const s = recs.filter((r) => r.source === source);
    if (!s.length) return `<h2>${esc(srcLabel(source))}</h2><div class="callout amber"><b>No records in view.</b> ${emptyMsg || "Try resetting filters or syncing this source."}</div>`;
    return `<h2>${esc(srcLabel(source))}</h2>
      <p class="sub">${fmt(s.length)} records in view · original evidence with source links.</p>
      ${source === "google_form" ? `<div class="callout green"><b>Survey responses are shown with readable question labels</b> (e.g. “Q12. How did the actual payment happen…?: UPI in a different app”) — no coded question IDs.</div>` : ""}
      ${s.slice(0, 40).map(evidenceCard).join("")}
      ${s.length > 40 ? `<p class="small">Showing first 40 of ${fmt(s.length)}. Narrow with filters or search in the Evidence tab.</p>` : ""}`;
  }

  function renderDelays(recs) {
    const delayed = recs.filter((r) => (r.why_settlement_delayed && r.why_settlement_delayed.toLowerCase() !== "none") || !/complet|settled/i.test(r.settlement_stage || ""));
    const reasons = new Map();
    for (const r of recs) {
      const txt = r.why_settlement_delayed || "";
      for (const part of txt.split(/[;,]/).map((x) => x.trim().toLowerCase()).filter(Boolean)) {
        reasons.set(part, (reasons.get(part) || 0) + 1);
      }
    }
    const topReasons = [...reasons.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10);
    return `<h2>Why settlements get delayed</h2>
      <p class="sub">From adding an expense → requesting → promising → initiating → completing. Compare with “What works” to see why some settle in days and others stay open for months.</p>
      <h3>Settlement journey</h3>${stageFunnel(recs)}
      <h3>Delay reasons (from extracted fields)</h3>${barChart(topReasons, recs.length)}
      <h3>Top problems reported</h3>${barChart(topCounts(recs, "problems", 10), recs.length)}
      <h3>Evidence: where money got stuck</h3>${evidenceTable(delayed, 25, { stage: true, delay: true })}
      <p class="small">Showing first 25 of ${fmt(delayed.length)} relevant records.</p>`;
  }

  function renderWorks(recs) {
    const done = recs.filter((r) => /complet|settled|paid|within 7 days/i.test(r.settlement_stage || "") || /within 7 days|settled in|paid immediately|settled quickly/i.test(r.what_actually_happened || ""));
    return `<h2>What helps people settle faster</h2>
      <p class="sub">Explicitly tracks smooth / quietly-settled expenses so the view is not dominated by complaints.</p>
      <div class="callout green"><b>${fmt(done.length)} of ${fmt(recs.length)} records (${pct(done.length, recs.length)}) show successful or quick settlement signals.</b> These come heavily from the survey, which captures self-reported normal behaviour that public reviews rarely mention.</div>
      <div class="two-col">
        <div><h3>Methods used in successful settlements</h3>${barChart(topCounts(done, "settlement_method", 8), done.length, true)}</div>
        <div><h3>Workarounds people use</h3>${barChart(topCounts(done, "workaround_used", 8), done.length, true)}</div>
      </div>
      <h3>Evidence: settlements that worked</h3>${evidenceTable(done, 25, { stage: true })}
      <p class="small">Showing first 25 of ${fmt(done.length)} successful-settlement records.</p>`;
  }

  function renderOpportunities(recs) {
    const opp = opportunityMatrix(recs);
    const top = opp[0];
    return `<h2>Best product opportunities (prioritized)</h2>
      <p class="sub">Goes beyond sentiment: problems are identified, quantified and compared against the business metric.</p>
      <div class="callout blue"><b>Business metric (target):</b> <i>Settlement completion rate / time-to-settle</i> for shared expenses — reduce delayed or stuck settlements.<br/>
      <b>Priority score</b> = 0.5 × frequency + 0.3 × recency + 0.2 × source coverage (directional evidence, not a representative sample).</div>
      ${top ? `<div class="callout green"><b>Top opportunity:</b> Solve <b>${esc(top.problem)}</b> first — ${fmt(top.frequency)} mentions across ${top.sources} source(s). Suggested direction: ${esc(top.sample_opportunity || "See examples below.")}</div>` : `<p class="empty">No classified problems yet for the selected filters.</p>`}
      <div class="table-wrap"><table><thead><tr>
        <th>Problem theme</th><th class="num">Priority (0–1)</th><th class="num">How often seen</th><th class="num">Sources covered</th><th>Product idea</th><th>Example user quote</th>
      </tr></thead><tbody>` + opp.map((o) => `<tr>
        <td><b>${esc(o.problem)}</b></td><td class="num">${o.priority_score}</td><td class="num">${fmt(o.frequency)}</td><td class="num">${o.sources}</td>
        <td>${esc(o.sample_opportunity || "—")}</td><td class="quote">${esc(o.sample_quote || "—")}</td>
      </tr>`).join("") + `</tbody></table></div>
      <h3>Opportunity matrix (frequency vs source coverage; bubble size = recency)</h3>${scatterSVG(opp)}
      <div class="callout amber"><b>Why these themes are credible:</b> ranked by frequency + recency + cross-source coverage rather than volume from one noisy channel; every row is backed by the original quote in the Evidence tab.</div>`;
  }

  function renderEvidence(recs) {
    const per = 30;
    const pages = Math.max(1, Math.ceil(recs.length / per));
    state.evidencePage = Math.min(state.evidencePage, pages);
    const slice = recs.slice((state.evidencePage - 1) * per, state.evidencePage * per);
    return `<h2>AI Evidence Log — what users actually said</h2>
      <p class="sub">Every insight is auditable: original quote, source link, extracted classification, confidence and analysis status. ${fmt(recs.length)} matching records.</p>
      ${evidenceTable(slice, per, { confidence: true, stage: true, delay: true, idea: true })}
      <div class="pager">
        <button class="btn" id="prevPage" ${state.evidencePage <= 1 ? "disabled" : ""}>← Previous</button>
        <span>Page ${state.evidencePage} of ${pages}</span>
        <button class="btn" id="nextPage" ${state.evidencePage >= pages ? "disabled" : ""}>Next →</button>
      </div>`;
  }

  function renderOps() {
    const rows = DATA.sync_state || [];
    const configured = rows.filter((s) => s.last_status === "success").map((s) => s.source_label);
    return `<h2>Source freshness &amp; sync health</h2>
      <p class="sub">Only permitted APIs / public endpoints and user-consented Form access are used. Missing or restricted sources are shown with their error.</p>
      <div class="callout blue"><b>Available sources:</b> ${configured.length ? esc(configured.join(", ")) : "none yet"}<br/>
      <b>Unavailable / restricted:</b> Reddit official API credentials and OpenAI API key are not configured locally; other social platforms (X/Instagram/Facebook/WhatsApp) require official/authorized API access and are not scraped.</div>
      <div class="table-wrap"><table><thead><tr>
        <th>Source</th><th>Status</th><th>Last success</th><th>Last sync</th><th class="num">Records</th><th>Error / note</th>
      </tr></thead><tbody>` + rows.map((s) => `<tr>
        <td><b>${esc(s.source_label)}</b></td><td>${sourceBadge(s)}</td>
        <td class="small">${dtShort(s.last_success_at)}</td><td class="small">${dtShort(s.last_sync_at)}</td>
        <td class="num">${fmt(s.records_total)}</td><td class="small">${esc(s.last_error || "—")}</td>
      </tr>`).join("") + `</tbody></table></div>
      <div class="callout amber"><b>Deployment note:</b> this Vercel site serves a snapshot exported from the local collection pipeline (<code>python3 scripts/export_for_vercel.py</code>). Continuous collection (scheduler + Google Form OAuth) runs in the local Streamlit app (<code>streamlit_app.py</code>) or on a persistent host such as Streamlit Community Cloud / Render / Railway.</div>`;
  }

  function renderTab() {
    const recs = filtered();
    const el = $("tabContent");
    switch (state.tab) {
      case "overview": el.innerHTML = renderOverview(recs); break;
      case "survey": el.innerHTML = renderSourceTab(recs, "google_form", "The Google Form responses are not in this snapshot."); break;
      case "reddit": el.innerHTML = renderSourceTab(recs, "reddit", "Reddit official API credentials are not configured locally, so no Reddit records were collected."); break;
      case "youtube": el.innerHTML = renderSourceTab(recs, "youtube", "No YouTube records in view."); break;
      case "reviews": {
        const s = recs.filter((r) => r.source === "play_store" || r.source === "app_store");
        el.innerHTML = `<h2>App Store &amp; Play Store reviews</h2>
          <p class="sub">${fmt(s.length)} public review records in view · Play Store ${fmt(s.filter((r) => r.source === "play_store").length)}, App Store ${fmt(s.filter((r) => r.source === "app_store").length)}.</p>
          ${s.slice(0, 40).map(evidenceCard).join("") || `<p class="empty">No reviews in view.</p>`}
          ${s.length > 40 ? `<p class="small">Showing first 40 of ${fmt(s.length)}.</p>` : ""}`;
        break;
      }
      case "delays": el.innerHTML = renderDelays(recs); break;
      case "works": el.innerHTML = renderWorks(recs); break;
      case "opportunities": el.innerHTML = renderOpportunities(recs); break;
      case "evidence": el.innerHTML = renderEvidence(recs); break;
      case "ops": el.innerHTML = renderOps(); break;
    }
    if (state.tab === "evidence") {
      $("prevPage").addEventListener("click", () => { state.evidencePage--; renderTab(); });
      $("nextPage").addEventListener("click", () => { state.evidencePage++; renderTab(); });
    }
  }

  function renderTabs() {
    $("tabs").innerHTML = TABS.map(([id, label]) =>
      `<button class="tab ${state.tab === id ? "active" : ""}" role="tab" data-tab="${id}">${label}</button>`).join("");
    $("tabs").querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => {
      state.tab = b.dataset.tab;
      state.evidencePage = 1;
      renderTabs();
      renderTab();
    }));
  }

  function refresh() {
    $("filterStatus").textContent = `${fmt(filtered().length)} of ${fmt(DATA.records.length)} records shown · snapshot generated ${dtShort(DATA.generated_at)}`;
    renderTab();
  }

  async function boot() {
    try {
      const res = await fetch("data/insights.json", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      DATA = await res.json();
    } catch (e) {
      $("freshness").innerHTML = `<b>Data unavailable</b>Could not load data/insights.json (${esc(e.message)})`;
      return;
    }
    $("freshness").innerHTML = `<b>Snapshot ready</b>${fmt(DATA.records.length)} records · ${dtShort(DATA.generated_at)}`;
    initOptions();
    buildFilters();
    renderTabs();
    refresh();
  }

  boot();
})();
