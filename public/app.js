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
    ["validation", "✅ Validation"],
    ["evidence", "🔎 Evidence"],
    ["ops", "⚙️ Ops / Freshness"],
  ];

  const SOURCE_ORDER = ["google_form", "reddit", "youtube", "play_store", "app_store"];
  let DATA = { records: [], sync_state: [], source_labels: {}, generated_at: null };
  const INITIAL_TAB = new URLSearchParams(location.search).get("tab");
  let state = {
    sources: new Set(), groups: new Set(), expenses: new Set(), problems: new Set(),
    from: "", to: "", q: "",
    tab: TABS.some(([id]) => id === INITIAL_TAB) ? INITIAL_TAB : "overview",
    evidencePage: 1,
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
  const todayISO = () => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  };
  const dmy = (iso) => {
    const s = iso ? String(iso).slice(0, 10) : "";
    return s.length === 10 ? `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}` : "—";
  };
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
    const today = todayISO();
    const earliest = dates[0] || today;
    // Allow selecting today even if no new records have been collected today yet.
    $("dateFrom").min = $("dateTo").min = earliest;
    $("dateFrom").max = $("dateTo").max = today;
    $("dateFrom").value = earliest;
    $("dateTo").value = today;
    state.from = $("dateFrom").value;
    state.to = $("dateTo").value;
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

  const PROHIBITED = /auto(mated|matic)?\s*(remind|nudge|ping|follow[\s-]?up|message)|reminder\s+(bot|engine)|monetary\s+incentiv|cashback|reward\s+points|gamif|leaderboard|penalt|late\s+fee|change\w*\s+(the\s+)?(upi|payment)|one[\s-]?tap\s+upi|escrow|group\s+wallet|auto[\s-]?debit|upi\s+deep[\s-]?link/i;
  const ALLOWED_IDEA = {
    "Forgetfulness": "Clear 7-day settlement status and a visible per-person outstanding summary inside the shared ledger.",
    "Awkward reminders": "A user-initiated, socially comfortable settlement summary that can be shared in the group chat.",
    "Incorrect balances": "Transparent per-person balance breakdown with item-level attribution and a way to flag discrepancies.",
    "Lack of trust": "Shared, read-only settlement history with mutual confirmation of who paid what.",
    "Payment friction": "Clear recording of payment confirmation or unresolved transfer status in the shared ledger.",
    "Disputes": "Item-level receipt/amount confirmation and structured disagreement notes before marking settled.",
    "Hidden charges": "Transparent itemisation of taxes, convenience fees and extras across group members.",
    "App limitations & ads": "Unlimited, transparent expense logging with clear group balance visibility.",
    "Other": "Transparent, user-controlled shared-expense clarity improvements that support settlement within 7 days.",
  };
  function safeIdea(idea, problem) {
    if (!idea || PROHIBITED.test(idea)) return ALLOWED_IDEA[problem] || ALLOWED_IDEA["Other"];
    return idea;
  }

  function outcomeSummary(recs) {
    const rel = recs.filter((r) => r.relevant === true);
    const known = rel.filter((r) => r.settlement_outcome === "within_7d" || r.settlement_outcome === "delayed");
    const within = known.filter((r) => r.settlement_outcome === "within_7d");
    const delayed = known.filter((r) => r.settlement_outcome === "delayed");
    const by_source = {};
    for (const src of [...new Set(rel.map((r) => r.source))].sort()) {
      const srel = rel.filter((r) => r.source === src);
      const sknown = srel.filter((r) => r.settlement_outcome === "within_7d" || r.settlement_outcome === "delayed");
      const sok = sknown.filter((r) => r.settlement_outcome === "within_7d");
      by_source[src] = {
        relevant: srel.length, known_outcome: sknown.length, within_7d: sok.length,
        delayed: sknown.length - sok.length,
        within_7d_rate: sknown.length ? +(100 * sok.length / sknown.length).toFixed(1) : null,
      };
    }
    return {
      relevant_records: rel.length, outcome_known: known.length,
      within_7d: within.length, delayed: delayed.length, unknown: rel.length - known.length,
      within_7d_rate: known.length ? +(100 * within.length / known.length).toFixed(1) : null,
      baseline_delay_rate: known.length ? delayed.length / known.length : 0,
      by_source,
    };
  }

  function opportunityMatrix(recs) {
    const summary = outcomeSummary(recs);
    const baseline = summary.baseline_delay_rate;
    const now = Date.now();
    const rows = [];
    let guardrailFixes = 0;
    for (const r of recs) {
      if (r.relevant !== true) continue;
      for (const p of (r.problems || [])) {
        if (!p || p === "Unknown") continue;
        const clean = !r.product_opportunity || PROHIBITED.test(r.product_opportunity);
        if (clean) guardrailFixes++;
        const ageDays = r.collected_at ? Math.max(0, (now - Date.parse(r.collected_at)) / 86400000) : 30;
        const recency = 1 / (1 + (isNaN(ageDays) ? 30 : ageDays));
        rows.push({
          problem: p, source: r.source, outcome: r.settlement_outcome || "unknown",
          confidence: Number(r.confidence || 0.5), recency,
          quote: r.evidence_quote || (r.content || "").slice(0, 240),
          idea: safeIdea(r.product_opportunity, p),
        });
      }
    }
    const m = new Map();
    for (const x of rows) {
      const o = m.get(x.problem) || {
        problem: x.problem, frequency: 0, delayed_mentions: 0, known_mentions: 0,
        recency_score: 0, sources: new Set(), confSum: 0, sample_quote: "", sample_opportunity: "", sample_delayed: false,
      };
      o.frequency++;
      if (x.outcome === "within_7d" || x.outcome === "delayed") o.known_mentions++;
      if (x.outcome === "delayed") o.delayed_mentions++;
      o.recency_score += x.recency;
      o.sources.add(x.source);
      o.confSum += x.confidence;
      if ((!o.sample_quote || (x.outcome === "delayed" && !o.sample_delayed)) && x.quote) {
        o.sample_quote = x.quote; o.sample_opportunity = x.idea; o.sample_delayed = x.outcome === "delayed";
      }
      m.set(x.problem, o);
    }
    const arr = [...m.values()].map((o) => ({
      problem: o.problem, frequency: o.frequency, delayed_mentions: o.delayed_mentions,
      known_mentions: o.known_mentions,
      delay_rate_pct: o.known_mentions ? +(100 * o.delayed_mentions / o.known_mentions).toFixed(1) : +(100 * baseline).toFixed(1),
      delay_lift: o.known_mentions ? (o.delayed_mentions / o.known_mentions) - baseline : 0,
      recency_score: o.recency_score, sources: o.sources.size,
      avg_confidence: +(o.confSum / o.frequency).toFixed(2),
      sample_quote: o.sample_quote, sample_opportunity: o.sample_opportunity,
    }));
    const mx = (k) => Math.max(...arr.map((x) => x[k]), 0.0001);
    for (const o of arr) {
      const score = 0.40 * (o.frequency / mx("frequency"))
        + 0.30 * (Math.max(0, o.delay_lift) / Math.max(0.0001, mx("delay_lift")))
        + 0.15 * (o.recency_score / mx("recency_score"))
        + 0.15 * (o.sources / mx("sources"));
      o.priority_score = +(score * Math.max(0.3, Math.min(1, o.avg_confidence))).toFixed(3);
      o.delay_lift_pp = +(o.delay_lift * 100).toFixed(1);
    }
    arr.sort((a, b) => b.priority_score - a.priority_score || b.frequency - a.frequency);
    return { ranked: arr, summary, guardrailFixes };
  }

  function scatterSVG(opp) {
    if (!opp.length) return `<p class="empty">No classified themes for the selected filters.</p>`;
    const w = 720, h = 300, pad = 55;
    const maxF = Math.max(...opp.map((o) => o.frequency), 1);
    const maxL = Math.max(...opp.map((o) => Math.abs(o.delay_lift_pp)), 1);
    const maxS = Math.max(...opp.map((o) => o.sources), 1);
    const X = (f) => pad + (f / maxF) * (w - pad - 30);
    const Y = (l) => h - pad - ((l + maxL) / (2 * maxL)) * (h - pad - 25);
    const R = (s) => 5 + 13 * (s / maxS);
    const grid = [0, .25, .5, .75, 1].map((t) => {
      const y = h - pad - t * (h - pad - 25);
      const x = pad + t * (w - pad - 30);
      return `<line x1="${pad}" y1="${y}" x2="${w - 20}" y2="${y}" stroke="#e9edf5"/>
              <line x1="${x}" y1="${pad - 10}" x2="${x}" y2="${h - pad}" stroke="#e9edf5"/>`;
    }).join("");
    const dots = opp.map((o) => {
      const color = o.priority_score >= .7 ? "#0a7a62" : o.priority_score >= .45 ? "#1cc29f" : "#ace4d6";
      return `<g><circle cx="${X(o.frequency)}" cy="${Y(o.delay_lift_pp)}" r="${R(o.sources)}" fill="${color}" fill-opacity=".72" stroke="#fff" stroke-width="1.5">
        <title>${esc(o.problem)} — frequency ${o.frequency}, delay lift ${o.delay_lift_pp} pp, ${o.sources} source(s), priority ${o.priority_score}</title></circle>
        <text x="${X(o.frequency)}" y="${Y(o.delay_lift_pp) - R(o.sources) - 5}" text-anchor="middle" font-size="10" fill="#3b4a60">${esc(o.problem.slice(0, 22))}</text></g>`;
    }).join("");
    return `<svg class="scatter" viewBox="0 0 ${w} ${h}" role="img" aria-label="Opportunity matrix">
      ${grid}
      <text x="${w / 2}" y="${h - 12}" text-anchor="middle" font-size="12" fill="#5b6779">Mentions (how often seen) →</text>
      <text x="16" y="${h / 2}" transform="rotate(-90 16 ${h / 2})" text-anchor="middle" font-size="12" fill="#5b6779">7-day delay lift (pp vs baseline) →</text>
      <text x="${w - 20}" y="18" text-anchor="end" font-size="10.5" fill="#52595f">Bubble size = source coverage · Deep mint = highest priority</text>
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
      ${opts.insight ? `<th>Extracted insight</th>` : ""}
      ${showConfidence ? `<th>Confidence / mode</th><th>Validation result</th>` : ""}
      <th>Link</th>
    </tr></thead><tbody>` + rows.map((r) => `<tr>
      <td class="small">${dtShort(r.collected_at)}</td>
      <td><span class="tag blue">${esc(r.source_label)}</span></td>
      <td class="quote">${esc(r.evidence_quote || (r.content || "").slice(0, 300))}</td>
      ${opts.stage ? `<td>${esc(r.settlement_stage || "—")}</td>` : ""}
      ${opts.delay ? `<td>${esc(r.why_settlement_delayed || "—")}</td>` : ""}
      ${opts.idea ? `<td>${esc(r.product_opportunity || "—")}</td>` : ""}
      ${opts.insight ? `<td>${esc([r.what_actually_happened, r.why_settlement_delayed ? "Why delayed: " + r.why_settlement_delayed : "",
        r.product_opportunity ? "Direction: " + r.product_opportunity : ""].filter(Boolean).join(" | ") || "—")}</td>` : ""}
      ${showConfidence ? `<td>${r.confidence == null ? "—" : Number(r.confidence).toFixed(2)} · ${esc(r.analysis_mode || "—")}</td>
        <td class="small">${r.analyzed ? `<span class="tag ${r.relevant ? "ok" : "warn"}">${r.relevant ? "relevant" : "excluded"}</span>` : `<span class="tag warn">pending</span>`}
          <span class="tag">${esc(r.settlement_outcome || "unknown")}</span>
          ${r.ambiguous ? `<span class="tag warn">ambiguous</span>` : ""}
          ${r.guardrail_applied ? `<span class="tag err">guardrail</span>` : ""}
          <div class="small">${esc(r.outcome_evidence || r.relevance_reason || "")}</div></td>` : ""}
      <td>${r.source_url ? `<a href="${esc(r.source_url)}" target="_blank" rel="noopener">${r.url_kind === "reddit_search_link" ? "Find on Reddit ↗" : "Open ↗"}</a>` : "—"}</td>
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
        ${r.subreddit ? `<span class="tag">r/${esc(r.subreddit)}</span>` : ""}
        ${r.author ? `<span class="tag">u/${esc(r.author)}</span>` : ""}
        ${r.source === "reddit" ? `<span class="tag ${r.settlement_outcome === "within_7d" ? "ok" : r.settlement_outcome === "delayed" ? "err" : ""}">${esc(r.settlement_outcome || "unknown")}</span>` : ""}
        <span>${r.url_kind === "reddit_search_link" ? `added ${day(r.collected_at)} (date not in paste)` : day(r.created_at_source || r.collected_at) + " · collected " + day(r.collected_at)}</span>
        ${r.settlement_stage ? `<span class="tag">${esc(r.settlement_stage)}</span>` : ""}
        ${r.source_url ? `<a href="${esc(r.source_url)}" target="_blank" rel="noopener">${r.url_kind === "reddit_search_link" ? "Find on Reddit ↗" : "Source ↗"}</a>` : ""}
      </div>
      ${kv}
      <div class="meta">${(r.problems || []).map((p) => `<span class="tag warn">${esc(p)}</span>`).join("")}
        ${r.why_settlement_delayed ? `<div><b>Why delayed:</b> ${esc(r.why_settlement_delayed)}</div>` : ""}
        ${r.product_opportunity ? `<div><b>Opportunity:</b> ${esc(r.product_opportunity)}</div>` : ""}
      </div>
    </div>`;
  }

  function renderOverview(recs) {
    const o = opportunityMatrix(recs);
    const s = o.summary;
    const top = o.ranked[0];
    const relRecs = recs.filter((r) => r.relevant === true);
    const delay = topCounts(relRecs.filter((r) => r.why_settlement_delayed), "why_settlement_delayed", 1)[0];
    const method = topCounts(relRecs, "settlement_method", 1)[0];
    return `
      <h2>Overview</h2>
      <p class="sub">What the evidence says across ${fmt(recs.length)} filtered records — strict relevance filtering, success vs delay separation, and prioritisation against the 7-day settlement metric.</p>
      <div class="cards">
        <div class="card"><div class="n">${fmt(relRecs.length)}</div><div class="t">Relevant shared-expense records</div><div class="d">of ${fmt(recs.length)} collected; ${fmt(recs.length - relRecs.length)} generic payment/app complaints excluded</div></div>
        <div class="card"><div class="n">${s.within_7d_rate == null ? "n/a" : s.within_7d_rate + "%"}</div><div class="t">7-day settlement completion</div><div class="d">${fmt(s.within_7d)} within 7 days ÷ ${fmt(s.outcome_known)} with known outcome; ${fmt(s.unknown)} unknown timing excluded</div></div>
        <div class="card"><div class="n">${fmt(o.ranked.length)}</div><div class="t">Recurring problem themes</div><div class="d">Scored by 7-day delay lift, frequency, recency &amp; source coverage</div></div>
        <div class="card"><div class="n">${top ? esc(top.problem) : "—"}</div><div class="t">Top opportunity area</div><div class="d">${top ? `${fmt(top.frequency)} mentions · delay lift ${top.delay_lift_pp >= 0 ? "+" : ""}${top.delay_lift_pp} pp · priority ${top.priority_score}` : "No classified themes"}</div></div>
      </div>
      ${top ? `<div class="callout blue"><b>Top opportunity (7-day metric):</b> Solve <b>${esc(top.problem)}</b> first — ${fmt(top.frequency)} mentions across ${top.sources} source(s), delay rate ${top.delay_rate_pct}%. Allowed direction: ${esc(top.sample_opportunity || "See Opportunities tab.")} <i>No automated reminders, incentives or UPI/payment changes.</i></div>` : ""}
      <div class="two-col">
        <div><h3>Where the data comes from</h3>${barChart(SOURCE_ORDER.filter((src) => recs.some((r) => r.source === src)).map((src) => [srcLabel(src), recs.filter((r) => r.source === src).length]), recs.length)}</div>
        <div><h3>Settlement journey (stage funnel)</h3>${stageFunnel(relRecs)}</div>
      </div>
      <div class="two-col">
        <div><h3>Recurring problems (relevant records)</h3>${barChart(topCounts(relRecs, "problems", 10), relRecs.length)}</div>
        <div><h3>How settlements happen</h3>${barChart(topCounts(relRecs, "settlement_method", 8), relRecs.length, true)}</div>
      </div>
      <div class="callout amber"><b>Key signals:</b> most frequent delay reason — <b>${delay ? esc(delay[0].slice(0, 160)) : "not specified"}</b>; most common settlement method — <b>${method ? esc(method[0]) : "not specified"}</b>. ${esc(DATA.bias_note || "Public complaints over-represent unresolved dues while quiet successes leave little trace.")}</div>
    `;
  }

  function renderSourceTab(recs, source, emptyMsg) {
    const s = recs.filter((r) => r.source === source);
    const manualCount = s.filter((r) => r.provenance === "user_pasted_reddit_text").length;
    if (!s.length) return `<h2>${esc(srcLabel(source))}</h2><div class="callout amber"><b>No records in view.</b> ${emptyMsg || "Try resetting filters or syncing this source."}</div>`;
    return `<h2>${esc(srcLabel(source))}</h2>
      <p class="sub">${fmt(s.length)} records in view · original evidence with source links.</p>
      ${manualCount ? `<div class="callout blue"><b>${fmt(manualCount)} Reddit items were added from user-pasted Reddit page text</b> (posts, comments, and verbatim user quotes shown in the paste). Reddit’s AI-generated summary prose and community directory text were <b>excluded</b>, and no Reddit scraping was used. Exact permalinks and dates were not in the pasted text, so links open Reddit search for the exact title/quote and relevance is strictly tagged. Live Reddit API auto-sync still requires official API credentials (see Ops / Freshness).</div>` : ""}
      ${source === "google_form" ? `<div class="callout green"><b>Survey responses are shown with readable question labels</b> (e.g. “Q12. How did the actual payment happen…?: UPI in a different app”) — no coded question IDs.</div>` : ""}
      ${s.slice(0, 40).map(evidenceCard).join("")}
      ${s.length > 40 ? `<p class="small">Showing first 40 of ${fmt(s.length)}. Narrow with filters or search in the Evidence tab.</p>` : ""}`;
  }

  function renderDelays(recs) {
    const rel = recs.filter((r) => r.relevant === true);
    const delayed = rel.filter((r) => r.settlement_outcome === "delayed");
    const reasons = new Map();
    for (const r of delayed) {
      const txt = r.why_settlement_delayed || "";
      for (const part of txt.split(/[;,]/).map((x) => x.trim().toLowerCase()).filter(Boolean)) {
        reasons.set(part, (reasons.get(part) || 0) + 1);
      }
    }
    const topReasons = [...reasons.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10);
    return `<h2>Why settlements get delayed</h2>
      <p class="sub">Delayed/open outcomes are separated from successful settlements and from records with unknown 7-day timing. Compare with “What works”.</p>
      <h3>Settlement journey (relevant records)</h3>${stageFunnel(rel)}
      <h3>Delay reasons (from extracted fields)</h3>${barChart(topReasons, delayed.length)}
      <h3>Top problems reported</h3>${barChart(topCounts(rel, "problems", 10), rel.length)}
      <h3>Evidence: where money got stuck (${fmt(delayed.length)} delayed records)</h3>${evidenceTable(delayed, 25, { stage: true, delay: true, confidence: true })}
      <p class="small">Showing first 25 of ${fmt(delayed.length)} delayed records.</p>`;
  }

  function renderWorks(recs) {
    const rel = recs.filter((r) => r.relevant === true);
    const done = rel.filter((r) => r.settlement_outcome === "within_7d");
    const known = rel.filter((r) => r.settlement_outcome === "within_7d" || r.settlement_outcome === "delayed");
    return `<h2>What helps people settle faster (within 7 days)</h2>
      <p class="sub">Explicit 7-day success evidence separated from delayed outcomes to counter complaint over-representation.</p>
      <div class="callout green"><b>${fmt(done.length)} of ${fmt(known.length)} relevant records with known timing (${pct(done.length, known.length)}) settled within 7 days.</b> ${fmt(rel.length - known.length)} records do not state 7-day timing and are excluded from this denominator. These successes come largely from the survey, which captures normal behaviour that public reviews rarely mention.</div>
      <div class="two-col">
        <div><h3>Methods used in successful settlements</h3>${barChart(topCounts(done, "settlement_method", 8), done.length, true)}</div>
        <div><h3>Workarounds people use</h3>${barChart(topCounts(done, "workaround_used", 8), done.length, true)}</div>
      </div>
      <h3>Evidence: settlements that worked</h3>${evidenceTable(done, 25, { stage: true, confidence: true })}
      <p class="small">Showing first 25 of ${fmt(done.length)} successful-settlement records.</p>`;
  }

  function renderOpportunities(recs) {
    const o = opportunityMatrix(recs);
    const opp = o.ranked;
    const s = o.summary;
    const top = opp[0];
    const bySrc = Object.entries(s.by_source || {}).map(([src, v]) => [srcLabel(src), `${v.within_7d_rate == null ? "n/a" : v.within_7d_rate + "%"} (${v.within_7d}/${v.known_outcome})`]);
    return `<h2>Which problems to solve first (7-day settlement metric)</h2>
      <p class="sub">Ranked by impact on the share of shared expenses settled within 7 days — prohibited solutions excluded.</p>
      <div class="callout blue"><b>Business metric:</b> <i>7-day settlement completion rate</i> = % of relevant shared expenses settled within 7 days (${s.within_7d_rate == null ? "n/a" : s.within_7d_rate + "%"}; ${fmt(s.within_7d)} within 7 days ÷ ${fmt(s.outcome_known)} with known timing; ${fmt(s.unknown)} unknown excluded).<br/>
      <b>Priority score</b> = (0.40 × frequency + 0.30 × 7-day delay lift + 0.15 × recency + 0.15 × source coverage) × average confidence.<br/>
      <b>Guardrails:</b> <i>automated reminders, monetary incentives, and UPI/payment functionality changes are excluded</i>. Only balance clarity, reconciliation, trust, social comfort and user-controlled summaries are allowed. Guardrail rewrites applied in view: <b>${fmt(o.guardrailFixes)}</b>.</div>
      <h3>7-day completion by source (outcome-availability bias)</h3>
      <div class="table-wrap"><table><thead><tr><th>Source</th><th>7-day completion (known outcomes)</th></tr></thead><tbody>
        ${bySrc.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("") || `<tr><td colspan="2">No relevant records in view.</td></tr>`}
      </tbody></table></div>
      ${top ? `<div class="callout green"><b>Top opportunity:</b> Solve <b>${esc(top.problem)}</b> first — priority ${top.priority_score}, ${fmt(top.frequency)} mentions across ${top.sources} source(s), delay rate ${top.delay_rate_pct}% (${top.delay_lift_pp >= 0 ? "+" : ""}${top.delay_lift_pp} pp vs baseline). Allowed direction: ${esc(top.sample_opportunity || "See examples below.")}</div>` : `<p class="empty">No classified problems yet for the selected filters.</p>`}
      <div class="table-wrap"><table><thead><tr>
        <th>Problem theme</th><th class="num">Priority (0–1)</th><th class="num">Mentions</th><th class="num">Delayed</th><th class="num">Delay rate %</th><th class="num">Delay lift (pp)</th><th class="num">Sources</th><th class="num">Conf.</th><th>Allowed product direction</th><th>Example user quote</th>
      </tr></thead><tbody>` + opp.map((x) => `<tr>
        <td><b>${esc(x.problem)}</b></td><td class="num">${x.priority_score}</td><td class="num">${fmt(x.frequency)}</td>
        <td class="num">${fmt(x.delayed_mentions)}</td><td class="num">${x.delay_rate_pct}</td><td class="num">${x.delay_lift_pp >= 0 ? "+" : ""}${x.delay_lift_pp}</td>
        <td class="num">${x.sources}</td><td class="num">${x.avg_confidence}</td>
        <td>${esc(x.sample_opportunity || "—")}</td><td class="quote">${esc(x.sample_quote || "—")}</td>
      </tr>`).join("") + `</tbody></table></div>
      <h3>Opportunity matrix (mentions vs 7-day delay lift; bubble size = source coverage)</h3>${scatterSVG(opp)}
      <div class="callout amber"><b>Why these themes are credible:</b> ranked by 7-day delay lift, frequency, recency and cross-source coverage rather than volume from one noisy channel; every row is backed by the original quote in the Evidence tab.</div>`;
  }

  function renderValidation() {
    const g = DATA.golden_evaluation;
    const errs = (DATA.golden_error_log && DATA.golden_error_log.errors) || [];
    if (!g) return `<h2>AI validation</h2><p class="empty">Validation report not included in this snapshot.</p>`;
    const a = g.agreement_percent || {};
    return `<h2>AI validation against 20 manually labelled records</h2>
      <p class="sub">Human labels assigned from the verbatim text; AI predictions compared field-by-field (${esc(g.analysis_mode || "rule_based_fallback")}).</p>
      <div class="cards">
        <div class="card"><div class="n">${a.relevant}%</div><div class="t">Relevance agreement</div><div class="d">${g.agreement_counts.relevant} / ${g.total_records}</div></div>
        <div class="card"><div class="n">${a.outcome}%</div><div class="t">7-day outcome agreement</div><div class="d">${g.agreement_counts.outcome} / ${g.total_records}</div></div>
        <div class="card"><div class="n">${a.primary_problem}%</div><div class="t">Primary problem agreement</div><div class="d">${g.agreement_counts.primary_problem} / ${g.total_records}</div></div>
        <div class="card"><div class="n">${a.guardrail}%</div><div class="t">Guardrail agreement</div><div class="d">${g.agreement_counts.guardrail} / ${g.total_records}</div></div>
        <div class="card"><div class="n">${a.overall}%</div><div class="t">Overall exact agreement</div><div class="d">${g.agreement_counts.overall} / ${g.total_records}</div></div>
      </div>
      <h3>Documented incorrect AI insights &amp; corrections</h3>
      ${errs.map((e) => `<div class="evidence-card">
        <div class="head"><span class="tag err">${esc(e.id)}</span><span class="tag blue">${esc(e.golden_id)}</span><span class="tag">${esc(e.source)}</span></div>
        <div class="q">${esc(e.record_excerpt)}</div>
        <div class="meta"><div><b>Incorrect AI insight:</b> ${esc(e.incorrect_ai_insight)}</div>
          <div><b>Human label:</b> ${esc(e.human_label)}</div>
          <div><b>Why it was wrong:</b> ${esc(e.why_it_was_wrong)}</div>
          <div><b>Correction applied:</b> ${esc(e.correction_applied)}</div>
          <div><b>Verified after fix:</b> ${esc(e.verified_after_correction)}</div></div>
      </div>`).join("")}
      <h3>Per-record comparison (AI vs human)</h3>
      <div class="table-wrap"><table><thead><tr><th>ID</th><th>Source</th><th>Human relevant</th><th>AI relevant</th><th>Human outcome</th><th>AI outcome</th><th>Human problem</th><th>AI problem</th><th>Match</th></tr></thead><tbody>
      ${(g.rows || []).map((r) => `<tr>
        <td>${esc(r.id)}</td><td>${esc(r.source)}</td>
        <td>${r.human.relevant}</td><td>${r.ai.relevant}</td>
        <td>${esc(r.human.settlement_outcome)}</td><td>${esc(r.ai.settlement_outcome)}</td>
        <td>${esc((r.human.problems || [])[0] || "None")}</td><td>${esc((r.ai.problems || [])[0] || "None")}</td>
        <td><span class="tag ${r.agreement.overall ? "ok" : "err"}">${r.agreement.overall ? "match" : "mismatch"}</span></td>
      </tr>`).join("")}
      </tbody></table></div>`;
  }

  function renderEvidence(recs) {
    const per = 30;
    const pages = Math.max(1, Math.ceil(recs.length / per));
    state.evidencePage = Math.min(state.evidencePage, pages);
    const slice = recs.slice((state.evidencePage - 1) * per, state.evidencePage * per);
    return `<h2>AI Evidence Log — auditable insights</h2>
      <p class="sub">Every row shows the source link, original verbatim quote, extracted insight, timestamp, confidence and validation result. ${fmt(recs.length)} matching records.</p>
      ${evidenceTable(slice, per, { confidence: true, stage: true, delay: true, insight: true })}
      <div class="pager">
        <button class="btn" id="prevPage" ${state.evidencePage <= 1 ? "disabled" : ""}>← Previous</button>
        <span>Page ${state.evidencePage} of ${pages}</span>
        <button class="btn" id="nextPage" ${state.evidencePage >= pages ? "disabled" : ""}>Next →</button>
      </div>`;
  }

  function renderOps() {
    const rows = DATA.sync_state || [];
    const configured = rows.filter((s) => s.last_status === "success").map((s) => s.source_label);
    const failed = rows.filter((s) => s.last_status === "failed");
    const modes = [...new Set((DATA.records || []).map((r) => r.analysis_mode).filter(Boolean))];
    return `<h2>Source freshness &amp; sync health</h2>
      <p class="sub">Only permitted APIs / public endpoints and user-consented Form access are used. Missing or restricted sources are shown with their error.</p>
      <div class="callout blue"><b>Available sources:</b> ${configured.length ? esc(configured.join(", ")) : "none yet"}<br/>
      <b>Unavailable / restricted:</b> ${failed.length ? esc(failed.map((s) => `${s.source_label} (${s.last_error || "not configured"})`).join("; ")) : "none reported"};
        other social platforms (X/Instagram/Facebook/WhatsApp) require official/authorized API access and are not scraped.<br/>
      <b>Analysis mode in this snapshot:</b> ${esc(modes.join(", ") || "unknown")} (OpenAI live analysis requires a configured API key).</div>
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
      case "reddit": el.innerHTML = renderSourceTab(recs, "reddit", "No Reddit records in view. Official Reddit API credentials are not configured; you can adjust filters or import pasted Reddit items via scripts/import_reddit_paste.py."); break;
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
      case "validation": el.innerHTML = renderValidation(); break;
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
      const url = new URL(location.href);
      url.searchParams.set("tab", state.tab);
      history.replaceState(null, "", url);
      renderTabs();
      renderTab();
    }));
  }

  function refresh() {
    $("filterStatus").textContent = `${fmt(filtered().length)} of ${fmt(DATA.records.length)} records shown · snapshot generated ${dtShort(DATA.generated_at)}`;
    renderTab();
  }

  function setFreshness(label) {
    const today = todayISO();
    const stale = day(DATA.generated_at) !== today && DATA.generated_at;
    $("freshness").innerHTML = `<b>${esc(label)}</b>${fmt(DATA.records.length)} records · snapshot ${dmy(DATA.generated_at)} UTC` +
      `<br/><span class="small">Today: ${dmy(today)}${stale ? " · Refresh to reload the latest snapshot" : ""}</span>`;
    $("refreshData").textContent = `🔄 Refresh · ${dmy(today)}`;
  }

  async function reloadSnapshot() {
    const btn = $("refreshData");
    const label = btn.textContent;
    btn.disabled = true;
    btn.textContent = "🔄 Refreshing…";
    try {
      const res = await fetch("data/insights.json?t=" + Date.now(), { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      DATA = await res.json();
      initOptions();
      renderDropdowns.forEach((f) => f());
      renderTabs();
      refresh();
      setFreshness("Snapshot refreshed");
    } catch (e) {
      $("freshness").innerHTML = `<b>Refresh failed</b>Could not reload data/insights.json (${esc(e.message)})`;
    } finally {
      btn.disabled = false;
      btn.textContent = label;
    }
  }

  async function boot() {
    try {
      const res = await fetch("data/insights.json", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      DATA = await res.json();
    } catch (e) {
      $("freshness").innerHTML = `<b>Data unavailable</b>Could not load data/insights.json (${esc(e.message)})`;
      $("refreshData").textContent = `🔄 Refresh · ${dmy(todayISO())}`;
      return;
    }
    $("refreshData").addEventListener("click", reloadSnapshot);
    setFreshness("Snapshot ready");
    initOptions();
    buildFilters();
    renderTabs();
    refresh();
  }

  boot();
})();
