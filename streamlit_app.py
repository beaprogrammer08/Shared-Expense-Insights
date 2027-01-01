import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from src.config import (
    SYNC_FORM_MINUTES, SYNC_REDDIT_HOURS, SYNC_SOCIAL_HOURS, SYNC_REVIEWS_HOURS,
    OPENAI_API_KEY, GOOGLE_SHEET_ID, REDDIT_CLIENT_ID, YOUTUBE_API_KEY,
)
from src.analysis.opportunities import rank_opportunities
from src.db import init_db
from src.scheduler import get_scheduler, trigger_sync, scheduler_status
from src.ui.data_access import (
    load_records, load_sync_state, get_form_link, save_form_link,
    get_last_refresh, save_last_refresh,
)
from src.utils import extract_google_sheet_id

SYNC_SOURCES = ["google_form", "reddit", "youtube", "play_store", "app_store"]

st.set_page_config(page_title="Shared Expense Research Engine (India)", layout="wide")

# Splitwise-inspired palette: Mountain Meadow #1CC29F, Morning Glory #ACE4D6,
# Outer Space #373B3F, Slate #52595F. Green = settled, red = delayed/owed.
SPLITWISE_COLORS = ["#1CC29F", "#0A7A62", "#ACE4D6", "#0088CC", "#373B3F", "#F2A65A", "#C74848"]
px.defaults.color_discrete_sequence = SPLITWISE_COLORS
px.defaults.color_continuous_scale = ["#E8FAF3", "#ACE4D6", "#1CC29F", "#0A7A62"]

st.markdown("""
<style>
/* Splitwise mint header band + charcoal typography */
[data-testid="stHeader"] { background: linear-gradient(135deg, #e8faf3 0%, #ace4d6 55%, #c9f0e4 100%); border-bottom: 3px solid #1cc29f; }
[data-testid="stSidebar"] { background: #e4f8f2; border-right: 1px solid #d9ece6; }
h1, h2, h3 { color: #373b3f; }
[data-testid="stMetricLabel"] { color: #0a7a62; font-weight: 700; }
[data-testid="stMetricValue"] { color: #373b3f; }
[data-testid="stMetric"] { background: #ffffff; border: 1px solid #d9ece6; border-radius: 10px; padding: 10px 12px; }
[data-testid="stTabs"] [data-baseweb="tab"] { color: #52595f; font-weight: 700; }
[data-testid="stTabs"] [aria-selected="true"] { color: #0a7a62; }
[data-testid="stTabs"] [data-baseweb="tab-highlight"] { background-color: #1cc29f; }
.stButton > button { background: #1cc29f; color: #163b33; border: 1px solid #1cc29f; font-weight: 700; }
.stButton > button:hover { background: #12b08f; border-color: #12b08f; color: #102f28; }
.stAlert [data-testid="stAlertContentSuccess"] { background: #e2f7f0; }
/* Compact, left-aligned checkboxes inside filter dropdown popovers */
div[data-testid="stPopoverBody"] div[data-testid="stCheckbox"] {
    display: flex;
    justify-content: flex-start;
    margin: 0 0 2px 0;
}
div[data-testid="stPopoverBody"] div[data-testid="stCheckbox"] > label {
    display: flex;
    flex-direction: row;
    align-items: center;
    justify-content: flex-start;
    gap: 7px;
    margin: 0;
    padding: 0;
    font-size: 13px;
    text-align: left;
}
div[data-testid="stPopoverBody"] input[type="checkbox"] {
    width: 14px;
    height: 14px;
    min-width: 14px;
    margin: 0;
    flex: 0 0 auto;
    accent-color: #0a7a62;
}
</style>
""", unsafe_allow_html=True)
init_db()

# Start scheduler once per process
@st.cache_resource
def _start_scheduler():
    return get_scheduler()

_start_scheduler()

def _refresh_all_sources():
    """Collect new records from every source, then update the static snapshot."""
    results = [trigger_sync(s) for s in SYNC_SOURCES]
    save_last_refresh(datetime.now(timezone.utc).isoformat())
    # Keep the static Vercel dashboard's snapshot aligned with this refresh.
    try:
        subprocess.run(
            [sys.executable, str(Path(__file__).parent / "scripts" / "export_for_vercel.py")],
            check=True, capture_output=True, text=True, timeout=120,
        )
    except Exception as exc:
        results.append({"source": "snapshot_export", "status": "failed", "error": str(exc)[:200]})
    return results


def _fmt_refresh(iso: str) -> str:
    if not iso:
        return "not yet refreshed"
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo:
            dt = dt.astimezone()
        return dt.strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return iso


st.title("Shared Expense Insights")
st.caption("A simple live view of how people in India split expenses, settle dues, and where money gets stuck.")

st.markdown(
    """
<div style='background:#f6f8fb;padding:14px 16px;border-radius:10px;border:1px solid #e6e9ef;margin-bottom:10px;'>
<b>What this shows</b><br/>
Live research from surveys, Reddit, YouTube, and app reviews about shared expenses, UPI settlements, reminders, and delayed payments.
</div>
""",
    unsafe_allow_html=True,
)

today = datetime.now().date()
last_refresh = get_last_refresh()
c1, c2 = st.columns([1, 3])
with c1:
    if st.button(f"🔄 Refresh · {today.strftime('%d/%m/%Y')}", use_container_width=True,
                 help=f"Collect new data up to today ({today.strftime('%d/%m/%Y')}) and reload both dashboards."):
        with st.spinner("Refreshing data from all sources..."):
            st.session_state["last_sync_results"] = _refresh_all_sources()
        st.rerun()
with c2:
    parts = [f"Today: {today.strftime('%d/%m/%Y')}", f"Last refreshed: {_fmt_refresh(last_refresh)}"]
    res = st.session_state.get("last_sync_results") or []
    if res:
        added = sum(int(r.get("inserted") or 0) for r in res)
        failed = sum(1 for r in res if r.get("status") == "failed")
        parts.append(f"{added} new record(s)")
        if failed:
            parts.append(f"{failed} source(s) unavailable")
    st.caption(" · ".join(parts) + ". Refresh collects new data up to today and reloads the latest results.")

# -----------------
# Sidebar controls
# -----------------
with st.sidebar:
    st.header("Explore")
    admin_view = st.toggle("Admin / setup", value=False, help="Show sync buttons and connection setup.")

    if admin_view:
        st.subheader("Data controls")

        # Google form link config
        st.subheader("Google Form / Sheet")
        current_link = get_form_link()
        link_input = st.text_input(
            "Google Form link or linked Sheet URL/ID",
            value=current_link,
            placeholder="https://docs.google.com/spreadsheets/d/...",
            help="Paste the linked Google Sheet URL (or ID). The service account must have access to this sheet."
        )
        c1, c2 = st.columns(2)
        if c1.button("Save link", use_container_width=True):
            save_form_link(link_input)
            st.success("Saved. Next sync will use this sheet.")
        if c2.button("Sync Form now", use_container_width=True):
            if link_input and link_input != current_link:
                save_form_link(link_input)
            with st.spinner("Syncing Google Form responses..."):
                res = trigger_sync("google_form")
            st.session_state["last_sync_results"] = [res]
            st.rerun()

        st.divider()
        st.subheader("Manual sync")
        b1, b2 = st.columns(2)
        if b1.button("Sync Reddit", use_container_width=True):
            st.session_state["last_sync_results"] = [trigger_sync("reddit")]
            st.rerun()
        if b2.button("Sync YouTube", use_container_width=True):
            st.session_state["last_sync_results"] = [trigger_sync("youtube")]
            st.rerun()
        b3, b4 = st.columns(2)
        if b3.button("Sync Play Store", use_container_width=True):
            st.session_state["last_sync_results"] = [trigger_sync("play_store")]
            st.rerun()
        if b4.button("Sync App Store", use_container_width=True):
            st.session_state["last_sync_results"] = [trigger_sync("app_store")]
            st.rerun()
        if st.button("Run all syncs", use_container_width=True):
            with st.spinner("Syncing all sources and updating snapshot..."):
                st.session_state["last_sync_results"] = _refresh_all_sources()
            st.rerun()

        st.divider()
        st.subheader("Status")
        st.write(f"Form sync: every {SYNC_FORM_MINUTES} min")
        st.write(f"Reddit sync: every {SYNC_REDDIT_HOURS} hr")
        st.write(f"YouTube sync: every {SYNC_SOCIAL_HOURS} hr")
        st.write(f"App reviews sync: every {SYNC_REVIEWS_HOURS} hr")
        st.caption("Scheduler runs in this app process. Keep the app running for continuous updates.")

        st.divider()
        st.subheader("Integration readiness")
        st.write({
            "OpenAI key (live analysis)": bool(OPENAI_API_KEY) and not OPENAI_API_KEY.startswith("your_"),
            "Google Sheet configured": bool(extract_google_sheet_id(link_input) or GOOGLE_SHEET_ID),
            "Reddit API configured": bool(REDDIT_CLIENT_ID),
            "YouTube API configured": bool(YOUTUBE_API_KEY),
            "App Store (public RSS)": True,
            "Play Store (public reviews)": True,
        })
        st.caption("Unavailable/limited sources are shown as failed with error details. No logged-in scraping is used.")

        with st.expander("Google Form setup (OAuth / service account)"):
            st.markdown("""**Option A — OAuth 2.0 (recommended, reads responses directly from your Form ID):**
1. Google Cloud Console → enable **Google Forms API**.
2. Credentials → **Create Credentials → OAuth client ID → Desktop app** → download JSON → save as `credentials/oauth_client.json`.
3. Run in Terminal:
   `cd /Users/dupeshbansal/final_project && .venv/bin/python scripts/google_oauth_setup.py`
4. Approve read-only access in browser, then click **Sync Form now**.

**Option B — Service account + linked Sheet:** enable Sheets+Drive API, save service account JSON to `credentials/service_account.json`, share linked response Sheet with service account email (Viewer), paste Sheet URL above and sync.

**Note:** Google API keys (`AIza...`) cannot read private form responses (401).""")
    else:
        st.caption("Live insights view. Turn on Admin/setup for sync controls.")


# Load data
sync_df = load_sync_state()
df = load_records()

# -----------------
# Filters
# -----------------
SOURCE_LABELS = {
    "google_form": "Survey (Google Form)",
    "reddit": "Reddit",
    "youtube": "YouTube",
    "play_store": "Play Store reviews",
    "app_store": "App Store reviews",
}
LABEL_TO_SOURCE = {v: k for k, v in SOURCE_LABELS.items()}

def unique_list_values(series):
    vals = set()
    for v in series.dropna():
        if isinstance(v, list):
            vals.update([x for x in v if x])
        elif v:
            vals.add(v)
    return sorted(vals)

def dropdown_filter(label, options, key, help_text="", all_label="All selected"):
    # Dropdown-style filter: shows a summary on the button, options inside popover.
    options = list(options)
    if key not in st.session_state:
        st.session_state[key] = options.copy()  # default: all selected
        st.session_state[key + "__touched"] = False
    # keep only valid values
    st.session_state[key] = [o for o in st.session_state[key] if o in options]
    # if new options appear and user never touched, default to all
    if options and not st.session_state[key] and not st.session_state.get(key + "__touched"):
        st.session_state[key] = options.copy()

    selected = st.session_state[key]
    total = len(options)
    if total > 0 and len(selected) == total:
        summary = all_label
    elif len(selected) == 1:
        summary = selected[0]
    elif len(selected) == 0:
        summary = "None selected"
    else:
        summary = f"Multiple selected ({len(selected)})"

    # Align all filter controls: label on the first row, dropdown box on the second row
    st.markdown(f"**{label}**", help=help_text)
    with st.popover(summary, use_container_width=True):
        st.caption(f"Select {label.lower()}")
        b1, b2 = st.columns(2)
        if b1.button("Select all", key=key + "__all", use_container_width=True):
            st.session_state[key] = options.copy()
            st.session_state[key + "__touched"] = True
            st.rerun()
        if b2.button("Clear", key=key + "__clear", use_container_width=True):
            st.session_state[key] = []
            st.session_state[key + "__touched"] = True
            st.rerun()
        for opt in options:
            checked = opt in st.session_state[key]
            new_checked = st.checkbox(opt, value=checked, key=f"{key}__cb__{opt}")
            if new_checked and opt not in st.session_state[key]:
                st.session_state[key].append(opt)
                st.session_state[key + "__touched"] = True
            elif (not new_checked) and opt in st.session_state[key]:
                st.session_state[key] = [x for x in st.session_state[key] if x != opt]
                st.session_state[key + "__touched"] = True
        # keep order stable
        st.session_state[key] = [o for o in options if o in st.session_state[key]]
    return st.session_state[key]



with st.expander("How the workflow works (data → themes → insights → validation)", expanded=False):
    st.markdown("""
1. **Gather (permitted only):** Google Form responses (OAuth/Sheets API), Reddit (official API), YouTube (Data API), Play/App Store reviews (public endpoints). New records only; deduped; history preserved.
2. **Normalize & store:** each record keeps source, timestamp, author, text, URL, raw JSON in SQLite.
3. **Filter strictly for relevance:** generic payment/app complaints (UPI failures, cashback, login bugs) and Splitwise subscription/entry-limit complaints are excluded; only records with clear shared/group expense or settlement context enter the insight funnel.
4. **Analyze (beyond sentiment):** each new record is classified (group, expense, stage, method, role, problems) and structured fields are extracted (what happened/expected/actual, why delayed, workaround, opportunity). OpenAI produces validated structured JSON when configured; a transparent rule-based fallback is used otherwise.
5. **Separate success from delay:** each relevant record gets a 7-day settlement outcome (*within_7d*, *delayed*, *unknown*) with its supporting evidence, so successful settlements are counted separately from stuck ones.
6. **Prioritise against the business metric:** opportunities are ranked by **7-day settlement completion rate** impact (frequency, 7-day delay lift, recency, source coverage × confidence), with hard guardrails excluding automated reminders, monetary incentives and UPI/payment functionality changes.
7. **Validate:** a manually labelled 20-record golden dataset is compared against AI predictions (agreement % and documented errors), and the AI Evidence Log shows original quote, source link, extracted insight, timestamp, confidence and validation status for audit.
""")

st.subheader("Explore the data")
st.caption("Use these dropdown filters to focus the insights. By default, all sources are selected.")

with st.expander("What questions this research answers", expanded=False):
    st.markdown("""
- **Why do people add shared expenses, and what do they expect next?** See Survey/Reddit/YouTube evidence + AI fields (*what happened*, *what user expected*, *settlement stage*).
- **What happens between adding an expense and settling it?** “Why delays happen” shows the journey (Added → Requested → Promised → Initiated → Completed).
- **Why do some settle fast and others stay open?** Compare “Why delays happen” vs “What works”.
- **How do people settle in practice?** Settlement method (UPI/cash/in-app/bank), workarounds, and quotes.
- **Who pays first / settles last / what’s their role?** Role signals (frequent payer, delayed payer, reminder sender, balance tracker) + evidence.
- **What do people trust or doubt?** Incorrect balances, lack of trust, disputes, and supporting quotes.
- **What do people say outside the app?** Reddit/YouTube/app review quotes with source links.
- **How do patterns differ by group type/size/amount?** Use filters (group/expense/problem) and breakdown charts; size/amount noted when mentioned in evidence.
- **What unmet needs emerge consistently?** “Opportunities” ranks recurring problems across sources with evidence.
""")

with st.expander("How we handle bias (complaints are louder than quiet success)", expanded=False):
    st.markdown("""
**Limitation:** public posts and reviews over-represent people with complaints. Expenses that settle quietly often leave no trace.

**How this workflow accounts for it:**
- **Mixed sources (not just reviews):** Google Form survey captures self-reported behaviour (including smooth settlements) alongside Reddit/YouTube/app reviews.
- **Explicit success vs delay split:** each relevant record has a `settlement_outcome` (`within_7d` / `delayed` / `unknown`) with supporting evidence; the “What works” tab surfaces successful settlements, and the 7-day completion rate always shows its known-outcome denominator (`within_7d ÷ known_outcome`).
- **Known-outcome denominator:** records with no timing evidence are reported as `unknown`, not silently counted as either success or failure; survey Q10 provides the clearest 7-day denominator (small self-selected sample).
- **Evidence over opinion:** every insight shows the original quote, source link, timestamp, confidence and analysis mode.
- **Consistency check across sources:** opportunities are weighted by frequency + 7-day delay lift + recency + *source coverage* (not volume from one noisy channel alone).
- **Permitted access only:** official APIs/public endpoints and user-consented Form access; no logged-in scraping. Missing sources are shown as unavailable.
- **Caution:** results are directional research signals, not a statistically representative sample of all Indian users.
""")
f1, f2, f3, f4, f5 = st.columns(5)
if not df.empty:
    min_date = pd.to_datetime(df["collected_at"]).min().date()
else:
    min_date = today
# Allow selecting today even when no records have been collected today yet.
max_date = today
if min_date > max_date:
    min_date = max_date
with f1:
    st.markdown("**Date range**", help=f"Show records collected in this period (up to today, {max_date.strftime('%d/%m/%Y')}).")
    date_range = st.date_input("Date range", value=(min_date, max_date),
                               min_value=min_date, max_value=max_date, label_visibility="collapsed")

source_options = list(SOURCE_LABELS.values())
with f2:
    selected_source_labels = dropdown_filter(
        "Source",
        source_options,
        key="source_filter_v3",
        help_text="Choose where the data comes from.",
        all_label="All sources selected",
    )
source_filter = [LABEL_TO_SOURCE[x] for x in selected_source_labels] if selected_source_labels else []

group_opts = unique_list_values(df["group_type"]) if not df.empty else ["Friends","Flatmates","Couples","Colleagues","Family","Travel"]
expense_opts = unique_list_values(df["expense_type"]) if not df.empty else ["Rent","Food","Groceries","Travel","Utilities"]
problem_opts = unique_list_values(df["problems"]) if not df.empty else ["Forgetfulness","Awkward reminders","Lack of trust","Incorrect balances","Payment friction","Disputes"]
with f3:
    group_filter = dropdown_filter("Who was involved", group_opts, key="group_filter_v3", help_text="Filter by group type.", all_label="All groups")
with f4:
    expense_filter = dropdown_filter("Expense type", expense_opts, key="expense_filter_v3", help_text="Filter by expense category.", all_label="All expense types")
with f5:
    problem_filter = dropdown_filter("Problem faced", problem_opts, key="problem_filter_v3", help_text="Filter by problem mentioned.", all_label="All problems")

filtered = df.copy()
if not filtered.empty:
    if isinstance(date_range, tuple) and len(date_range) == 2:
        start, end = date_range
        filtered = filtered[(pd.to_datetime(filtered["collected_at"]).dt.date >= start) & (pd.to_datetime(filtered["collected_at"]).dt.date <= end)]
    # source filter: if none selected, show nothing
    filtered = filtered[filtered["source"].isin(source_filter)] if source_filter else filtered.iloc[0:0]
    if group_filter and len(group_filter) < len(group_opts):
        filtered = filtered[filtered["group_type"].apply(lambda xs: any(x in xs for x in group_filter))]
    elif not group_filter:
        filtered = filtered.iloc[0:0]
    if expense_filter and len(expense_filter) < len(expense_opts):
        filtered = filtered[filtered["expense_type"].apply(lambda xs: any(x in xs for x in expense_filter))]
    elif not expense_filter:
        filtered = filtered.iloc[0:0]
    if problem_filter and len(problem_filter) < len(problem_opts):
        filtered = filtered[filtered["problems"].apply(lambda xs: any(x in xs for x in problem_filter))]
    elif not problem_filter:
        filtered = filtered.iloc[0:0]

# Helper
def show_evidence_table(frame: pd.DataFrame, n: int = 20):
    if frame.empty:
        st.info("No data yet for this view. Try widening filters or syncing more sources.")
        return
    cols = ["collected_at","source","relevant","settlement_outcome","title","evidence_quote","settlement_stage","why_settlement_delayed","product_opportunity","source_url"]
    cols = [c for c in cols if c in frame.columns]
    show = frame[cols].head(n).copy()
    if "source" in show.columns:
        show["source"] = show["source"].map(lambda x: SOURCE_LABELS.get(x, x))
    rename = {
        "collected_at":"Collected on",
        "source":"Source",
        "relevant":"Relevant",
        "settlement_outcome":"7-day outcome",
        "title":"Title / summary",
        "evidence_quote":"What the user said (evidence)",
        "settlement_stage":"Where it got stuck",
        "why_settlement_delayed":"Why it was delayed",
        "product_opportunity":"What could solve this",
        "source_url":"Source link",
    }
    show = show.rename(columns=rename)
    st.dataframe(show, use_container_width=True, hide_index=True)

def human_pct(part, total):
    return f"{(part/total*100):.0f}%" if total else "0%"


# -----------------
# Tabs / sections
# -----------------
tab_names = [
    "🏠 Overview",
    "📝 Survey",
    "💬 Reddit",
    "🎥 YouTube",
    "⭐ App Reviews",
    "🧭 Why delays happen",
    "✅ What works",
    "💡 Opportunities",
    "✅ Validation",
    "🔎 Evidence",
]
if admin_view:
    tab_names.append("⚙️ Ops / Freshness")
tabs = st.tabs(tab_names)

# 1. Overview
with tabs[0]:
    total = len(df)
    new_24h = 0
    if not df.empty:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        new_24h = len(df[pd.to_datetime(df["collected_at"], utc=True) >= cutoff])
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total signals collected", total, help="All survey responses, posts, comments, and reviews collected so far.")
    c2.metric("Relevant shared-expense records", int(filtered["relevant"].fillna(False).sum()) if not filtered.empty else 0,
              help="After strict relevance filtering (generic payment/app complaints excluded).")
    c3.metric("Matching your filters", len(filtered))
    known = filtered[filtered["settlement_outcome"].isin(["within_7d", "delayed"])] if not filtered.empty else filtered
    win = known[known["settlement_outcome"] == "within_7d"] if not known.empty else known
    c4.metric("7-day settlement completion", f"{human_pct(len(win), len(known))} ({len(win)}/{len(known)})",
              help="Business metric: % of relevant records with known 7-day outcome that settled within 7 days. Unknown timing is excluded from denominator.")

    # Plain-language insights
    if not filtered.empty:
        rel_df = filtered[filtered["relevant"] == True]
        probs = rel_df.explode("problems")
        probs = probs[probs["problems"].notna() & (probs["problems"] != "")]
        top_problem = probs["problems"].value_counts().index[0] if not probs.empty else "No clear problem yet"
        top_problem_count = int(probs["problems"].value_counts().iloc[0]) if not probs.empty else 0

        delayed = filtered[filtered["settlement_outcome"] == "delayed"]
        delayed_pct = human_pct(len(delayed), len(known))

        methods = filtered.explode("settlement_method")
        methods = methods[methods["settlement_method"].notna() & (methods["settlement_method"] != "")]
        top_method = methods["settlement_method"].value_counts().index[0] if not methods.empty else "Not clear"

        groups = filtered.explode("group_type")
        groups = groups[groups["group_type"].notna() & (groups["group_type"] != "")]
        top_group = groups["group_type"].value_counts().index[0] if not groups.empty else "Not clear"

        st.markdown("### Key insights (easy view)")
        i1, i2, i3 = st.columns(3)
        i1.success(f"**Most common problem:** {top_problem}\n\nSeen in {top_problem_count} records.")
        i2.warning(f"**Where money gets stuck:** {delayed_pct} of known-outcome records are delayed or still open.\n\nMost mentioned method: {top_method}.")
        i3.info(f"**Who this affects most:** {top_group}\n\nBased on the current filters.")

        # Quick action-oriented takeaway
        if not probs.empty:
            st.markdown("#### What this means")
            st.write(
                f"People mostly struggle with **{top_problem.lower()}** during shared-expense settlements. "
                f"The data suggests the biggest opportunity is to make settling up feel easier and less socially awkward, especially for **{top_group.lower()}** groups using **{top_method}**."
            )

        by_source = filtered.groupby("source").size().reset_index(name="count")
        by_source["source_label"] = by_source["source"].map(lambda x: SOURCE_LABELS.get(x, x))
        fig = px.bar(by_source, x="source_label", y="count", title="Where these signals came from", text="count")
        fig.update_layout(xaxis_title="Source", yaxis_title="Number of records")
        st.plotly_chart(fig, use_container_width=True)

        if not probs.empty:
            pcounts = probs.groupby("problems").size().reset_index(name="count").sort_values("count", ascending=False)
            fig2 = px.bar(pcounts.head(10), x="problems", y="count", title="Top problems people mentioned", text="count")
            fig2.update_layout(xaxis_title="Problem", yaxis_title="Mentions")
            st.plotly_chart(fig2, use_container_width=True)

        st.markdown("#### Recent examples (real evidence)")
        sample = filtered.sort_values("collected_at", ascending=False)
        for _, row in sample.head(5).iterrows():
            quote = row.get("evidence_quote") or str(row.get("content", ""))[:220]
            src = SOURCE_LABELS.get(row.get("source"), row.get("source"))
            st.markdown(f"- **{src}:** {quote}")
    else:
        st.info("No records match the selected filters. Try clearing some filters.")

    if admin_view:
        st.markdown("### Source sync status (admin)")
        if not sync_df.empty:
            show_sync = sync_df[["source","records_last_run","records_total","last_status","last_error"]].copy()
            show_sync["source"] = show_sync["source"].map(lambda x: SOURCE_LABELS.get(x, x))
            st.dataframe(show_sync, use_container_width=True, hide_index=True)

# 2. Survey Analysis
with tabs[1]:
    st.subheader("Google Form (Survey) responses")
    s_df = filtered[filtered["source"] == "google_form"] if not filtered.empty else filtered
    c1, c2, c3 = st.columns(3)
    c1.metric("Survey records (filtered)", len(s_df))
    c2.metric("Total survey records", len(df[df["source"]=="google_form"]) if not df.empty else 0)
    if not s_df.empty:
        rel = s_df[s_df["relevant"] == True] if "relevant" in s_df else s_df
        c3.metric("Relevant (AI)", len(rel))
        if "problems" in s_df:
            probs = s_df.explode("problems")
            probs = probs[probs["problems"].notna() & (probs["problems"] != "")]
            if not probs.empty:
                st.plotly_chart(px.pie(probs, names="problems", title="Survey problem distribution"), use_container_width=True)
        st.markdown("#### Latest survey responses")
        show = s_df[["collected_at","title","content","evidence_quote","product_opportunity","source_url"]].head(30)
        st.dataframe(show, use_container_width=True, hide_index=True)
    else:
        st.info("No survey responses imported yet. Paste the linked Google Sheet URL in the sidebar and click 'Sync Form now'.")

# 3. Reddit Insights
with tabs[2]:
    st.subheader("Reddit discussions")
    r_df = filtered[filtered["source"] == "reddit"] if not filtered.empty else filtered
    c1, c2, c3 = st.columns(3)
    c1.metric("Reddit records (filtered)", len(r_df))
    if not r_df.empty:
        c2.metric("Relevant (AI)", int(r_df["relevant"].fillna(False).sum()))
        c3.metric("Unique authors", r_df["author"].replace("", pd.NA).dropna().nunique())
        # emerging topics by simple keyword counts from titles/content
        text = (" " + r_df["title"].fillna("") + " " + r_df["content"].fillna(" ")).str.lower()
        keywords = ["splitwise","upi","gpay","google pay","phonepe","rent","flatmate","roommate","trip","settle","remind","due","owe","forgot"]
        rows = []
        for k in keywords:
            rows.append({"keyword": k, "mentions": int(text.str.contains(k, regex=False).sum())})
        kw = pd.DataFrame(rows).sort_values("mentions", ascending=False)
        st.plotly_chart(px.bar(kw.head(12), x="keyword", y="mentions", title="Keyword mentions in Reddit records"), use_container_width=True)

        st.markdown("#### Recurring problems (AI-classified)")
        probs = r_df.explode("problems")
        probs = probs[probs["problems"].notna() & (probs["problems"] != "")]
        if not probs.empty:
            st.plotly_chart(px.bar(probs.groupby("problems").size().reset_index(name="count").sort_values("count", ascending=False),
                                   x="problems", y="count"), use_container_width=True)
        manual_n = int((r_df.get("provenance", "") == "user_pasted_reddit_text").sum()) if "provenance" in r_df.columns else 0
        if manual_n:
            st.info(f"{manual_n} Reddit items were imported from user-pasted Reddit page text (no scraping). "
                    "Only user-authored posts, comments and verbatim user quotes are stored — Reddit's AI-generated summary prose was excluded. "
                    "Exact permalinks/dates were not in the paste, so links open Reddit search for the exact title/quote. "
                    "Official Reddit API auto-sync still requires credentials in .env.")
        st.markdown("#### Evidence")
        show_evidence_table(r_df.sort_values("collected_at", ascending=False), n=30)
    else:
        st.info("No Reddit data yet. Add official Reddit API credentials in .env and sync, or import user-pasted Reddit text with scripts/import_reddit_paste.py.")

# 4. Social Media Insights
with tabs[3]:
    st.subheader("Public social conversations (YouTube)")
    y_df = filtered[filtered["source"] == "youtube"] if not filtered.empty else filtered
    c1, c2 = st.columns(2)
    c1.metric("YouTube records (filtered)", len(y_df))
    if not y_df.empty:
        c2.metric("Relevant (AI)", int(y_df["relevant"].fillna(False).sum()))
        st.markdown("#### Trends / themes")
        probs = y_df.explode("problems")
        probs = probs[probs["problems"].notna() & (probs["problems"] != "")]
        if not probs.empty:
            st.plotly_chart(px.bar(probs.groupby("problems").size().reset_index(name="count").sort_values("count", ascending=False),
                                   x="problems", y="count", title="Problems mentioned in YouTube conversations"), use_container_width=True)
        show_evidence_table(y_df.sort_values("collected_at", ascending=False), n=30)
    else:
        st.info("No YouTube data yet. Add YOUTUBE_API_KEY in .env and sync.")

    
# 5. App Reviews
with tabs[4]:
    st.subheader("App Store & Play Store reviews")
    a_df = filtered[filtered["source"].isin(["play_store","app_store"])] if not filtered.empty else filtered
    c1, c2, c3 = st.columns(3)
    c1.metric("Review records (filtered)", len(a_df))
    c2.metric("Play Store", len(a_df[a_df["source"]=="play_store"]) if not a_df.empty else 0)
    c3.metric("App Store", len(a_df[a_df["source"]=="app_store"]) if not a_df.empty else 0)
    if not a_df.empty:
        # extract rating from raw content heuristic
        def parse_rating(row):
            txt = str(row.get("content", ""))
            import re
            m = re.search(r"Rating:\s*([0-9.]+)", txt)
            return float(m.group(1)) if m else None
        a_df = a_df.copy()
        a_df["rating"] = a_df.apply(parse_rating, axis=1)
        rc = a_df.dropna(subset=["rating"]).groupby(["source","rating"]).size().reset_index(name="count")
        if not rc.empty:
            st.plotly_chart(px.bar(rc, x="rating", y="count", color="source", barmode="group", title="Rating distribution"), use_container_width=True)
        probs = a_df.explode("problems")
        probs = probs[probs["problems"].notna() & (probs["problems"] != "")]
        if not probs.empty:
            st.plotly_chart(px.bar(probs.groupby(["source","problems"]).size().reset_index(name="count"),
                                   x="problems", y="count", color="source", barmode="group", title="Complaints / problem signals in reviews"), use_container_width=True)
        st.markdown("#### Recent reviews")
        show_evidence_table(a_df.sort_values("collected_at", ascending=False), n=40)
    else:
        st.info("No app review data yet. Run Play Store/App Store sync (public sources).")

# 6. Behaviour Analysis
with tabs[5]:
    st.subheader("Why settlements get delayed")
    st.caption("This shows where people get stuck between adding an expense and actually settling it.")
    b_df = filtered.copy()
    if not b_df.empty:
        # stage funnel
        order = ["Added","Requested","Promised","Initiated","Completed","Marked settled","Unknown"]
        stage_counts = b_df.groupby("settlement_stage").size().reindex(order).fillna(0).reset_index(name="count")
        stage_counts["settlement_stage"] = stage_counts["settlement_stage"].astype(str)
        st.plotly_chart(px.bar(stage_counts, x="settlement_stage", y="count", title="Where people are in the settlement journey"), use_container_width=True)
        stuck = int((b_df["settlement_outcome"] == "delayed").sum())
        within = int((b_df["settlement_outcome"] == "within_7d").sum())
        unknown = int((b_df["settlement_outcome"] == "unknown").sum())
        st.info(f"**Insight:** {stuck} records explicitly show delayed/open settlement, {within} settled within 7 days, and {unknown} have no 7-day timing evidence (excluded from the completion-rate denominator).")

        col1, col2 = st.columns(2)
        with col1:
            methods = b_df.explode("settlement_method")
            methods = methods[methods["settlement_method"].notna() & (methods["settlement_method"] != "")]
            if not methods.empty:
                st.plotly_chart(px.pie(methods, names="settlement_method", title="Settlement methods mentioned"), use_container_width=True)
        with col2:
            roles = b_df.explode("user_role")
            roles = roles[roles["user_role"].notna() & (roles["user_role"] != "")]
            if not roles.empty:
                st.plotly_chart(px.pie(roles, names="user_role", title="User roles"), use_container_width=True)

        st.markdown("#### Common delay reasons (from user words)")
        reasons = b_df[b_df["why_settlement_delayed"].fillna("").str.strip() != ""]
        show_evidence_table(reasons[["collected_at","source","title","evidence_quote","why_settlement_delayed","workaround_used","product_opportunity","source_url","analyzed","settlement_stage"]], n=30)
    else:
        st.info("No data to analyze yet.")

# 7. Successful Settlements
with tabs[6]:
    st.subheader("What helps people settle faster")
    st.caption("Signals from records where settlement was completed or described as smooth.")
    s = filtered.copy()
    if not s.empty:
        success = s[s["settlement_outcome"] == "within_7d"]
        st.metric("Successful settlements within 7 days", len(success),
                  help="Explicit 7-day/quick settlement evidence, separated from delayed/open outcomes to counter complaint over-representation.")
        if not success.empty:
            methods = success.explode("settlement_method")
            methods = methods[methods["settlement_method"].notna() & (methods["settlement_method"] != "")]
            if not methods.empty:
                st.plotly_chart(px.bar(methods.groupby("settlement_method").size().reset_index(name="count"), x="settlement_method", y="count",
                                       title="Methods present in successful settlements"), use_container_width=True)
            st.markdown("#### Real examples of what worked")
            show_evidence_table(success.sort_values("collected_at", ascending=False), n=30)
        else:
            st.info("No clear successful-settlement signals found in the current filtered data.")
    else:
        st.info("No data yet.")

# 8. Opportunity Matrix (7-day settlement business metric)
with tabs[7]:
    st.subheader("Which problems to solve first (7-day settlement metric)")
    st.caption("Ranked by impact on the share of shared expenses settled within 7 days — with prohibited solutions excluded.")

    st.markdown("""
**Business metric:** *7-day settlement completion rate* = % of relevant shared expenses settled within 7 days.
**Priority formula:** `0.40 × frequency + 0.30 × 7-day delay lift + 0.15 × recency + 0.15 × source coverage`, scaled by average AI confidence.
**Guardrails (excluded):** automated reminders/auto-nudges, monetary incentives/cashback/penalties, and any change to UPI or payment functionality. Only clarity, reconciliation, trust, social comfort and user-controlled summary directions are allowed.
""")
    o = filtered.copy()
    if not o.empty:
        opp = rank_opportunities(o.to_dict("records"))
        s = opp["summary"]
        a, b, c = st.columns(3)
        a.metric("Relevant records", s["relevant_records"])
        b.metric("7-day completion rate", f"{s['within_7d_rate']}%" if s["within_7d_rate"] is not None else "n/a",
                 help=f"{s['within_7d']} within 7 days out of {s['outcome_known']} with known outcome; {s['unknown']} unknown timing excluded.")
        c.metric("Guardrail rewrites", opp["guardrail_fixes_applied"],
                 help="Prohibited solution ideas replaced with an allowed direction.")
        st.caption("7-day outcome by source (shows outcome-availability bias across channels):")
        st.dataframe(pd.DataFrame(s["by_source"]).T.reset_index().rename(columns={"index": "source"}),
                     use_container_width=True, hide_index=True)

        ranked = opp["ranked"]
        if ranked:
            top = ranked[0]
            st.success(f"**Top opportunity:** Solve **{top['problem']}** first. Priority {top['priority_score']} — "
                       f"{top['frequency']} mentions across {top['sources']} source(s), "
                       f"delay rate {top['delay_rate_pct']}% ({top['delay_lift_pp']:+} pp vs baseline). "
                       f"Allowed direction: {top['product_opportunity']}")
            show_agg = pd.DataFrame(ranked)[[
                "problem", "priority_score", "frequency", "delayed_mentions", "delay_rate_pct",
                "delay_lift_pp", "sources", "avg_confidence", "product_opportunity", "sample_quote",
            ]].rename(columns={
                "problem": "Problem", "priority_score": "Priority (0-1)", "frequency": "Mentions",
                "delayed_mentions": "Delayed mentions", "delay_rate_pct": "Delay rate %",
                "delay_lift_pp": "Delay lift vs baseline (pp)", "sources": "Sources covered",
                "avg_confidence": "Avg AI confidence", "product_opportunity": "Allowed product direction",
                "sample_quote": "Example user quote",
            })
            st.dataframe(show_agg, use_container_width=True, hide_index=True)
            st.plotly_chart(px.scatter(pd.DataFrame(ranked), x="frequency", y="delay_lift_pp",
                                       size="sources", color="priority_score", hover_name="problem",
                                       title="Opportunity matrix (mentions vs 7-day delay lift; size=source coverage)"),
                            use_container_width=True)
        else:
            st.info("No classified problems yet for the selected filters.")
    else:
        st.info("No data yet.")

# 9. Golden Dataset Validation
with tabs[8]:
    st.subheader("AI validation against manually labelled golden dataset")
    try:
        golden = json.load(open("data/golden_evaluation.json"))
        errs = json.load(open("data/golden_error_log.json"))["errors"]
        st.caption(f"20 hand-labelled records · analysis mode: `{golden['analysis_mode']}` · "
                   "relevance, 7-day outcome, primary problem, guardrail compliance and overall agreement.")
        ag = golden["agreement_percent"]
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Relevance agreement", f"{ag['relevant']}%")
        c2.metric("7-day outcome agreement", f"{ag['outcome']}%")
        c3.metric("Primary problem agreement", f"{ag['primary_problem']}%")
        c4.metric("Guardrail agreement", f"{ag['guardrail']}%")
        c5.metric("Overall exact agreement", f"{ag['overall']}%")
        st.markdown("#### Documented incorrect AI insights & corrections")
        for e in errs:
            with st.expander(f"{e['id']} · {e['golden_id']} ({e['source']}) — {e['incorrect_ai_insight'][:70]}…"):
                st.write(f"**Record:** {e['record_excerpt']}")
                st.warning(f"**Incorrect AI insight:** {e['incorrect_ai_insight']}")
                st.success(f"**Human label:** {e['human_label']}")
                st.write(f"**Why wrong:** {e['why_it_was_wrong']}")
                st.info(f"**Correction:** {e['correction_applied']}")
                st.write(f"**Verified after fix:** {e['verified_after_correction']}")
        st.markdown("#### Per-record comparison (AI vs human)")
        grow = pd.DataFrame([{
            "ID": r["id"], "Source": r["source"],
            "Human relevant": r["human"]["relevant"], "AI relevant": r["ai"]["relevant"],
            "Human outcome": r["human"]["settlement_outcome"], "AI outcome": r["ai"]["settlement_outcome"],
            "Human problem": r["human"]["problems"][0] if r["human"]["problems"] else "None",
            "AI problem": r["ai"]["problems"][0] if r["ai"]["problems"] else "None",
            "Match": r["agreement"]["overall"],
        } for r in golden["rows"]])
        st.dataframe(grow, use_container_width=True, hide_index=True)
    except Exception as e:
        st.info(f"Validation report not available yet: {e}")

# 10. AI Evidence Log
with tabs[9]:
    st.subheader("AI Evidence Log (auditable insights)")
    st.caption("Source link · original verbatim quote · extracted insight · timestamp · confidence · validation result.")
    e = filtered.copy()
    if not e.empty:
        only_relevant = st.checkbox("Show only records related to shared expenses/settlements", value=True)
        if only_relevant and "relevant" in e.columns:
            e = e[e["relevant"] == True]
        e = e.sort_values("collected_at", ascending=False).head(200)
        log = pd.DataFrame({
            "Timestamp (UTC)": e["collected_at"].astype(str),
            "Source": e["source"].map(lambda x: SOURCE_LABELS.get(x, x)),
            "Source link": e["source_url"].map(lambda u: f"[Open source]({u})" if u else ""),
            "Original quote": e["evidence_quote"].fillna(""),
            "Extracted insight": e.apply(lambda r: (
                f"{r.get('what_actually_happened') or ''} | Delay: {r.get('why_settlement_delayed') or 'none stated'} | "
                f"Opportunity: {r.get('product_opportunity') or ''}"
            ).strip(" |"), axis=1),
            "7-day outcome": e["settlement_outcome"].fillna("unknown"),
            "Outcome evidence": e["outcome_evidence"].fillna(""),
            "Confidence": e["confidence"],
            "Mode": e["analysis_mode"].fillna(""),
            "Validation result": e.apply(lambda r: (
                f"relevant={r.get('relevant')} · outcome={r.get('settlement_outcome')} · "
                f"ambiguous={r.get('ambiguous')} · guardrail={r.get('guardrail_applied')} · "
                f"relevance_reason={str(r.get('relevance_reason') or '')[:90]}"
            ), axis=1),
        })
        st.dataframe(log, use_container_width=True, hide_index=True)

        st.markdown("#### Quote cards with source links")
        for _, row in e.head(30).iterrows():
            quote = row.get("evidence_quote") or (str(row.get("content",""))[:280])
            url = row.get("source_url") or ""
            src = SOURCE_LABELS.get(row.get('source'), row.get('source'))
            link = f" ([source]({url}))" if url else ""
            st.markdown(f"- **{src}** · {row.get('collected_at')} · confidence {row.get('confidence')} · "
                        f"outcome `{row.get('settlement_outcome')}` · {quote}{link}")
    else:
        st.info("No records yet.")


# Ops / Freshness
if admin_view:
    with tabs[10]:
        st.subheader("Source freshness & sync health")
        st.caption(f"Last manual refresh: {_fmt_refresh(get_last_refresh())} (today: {today.strftime('%d/%m/%Y')})")
        if not sync_df.empty:
            show_sync = sync_df.copy()
            if "source" in show_sync.columns:
                show_sync["source"] = show_sync["source"].map(lambda x: SOURCE_LABELS.get(x, x))
            st.dataframe(show_sync, use_container_width=True, hide_index=True)
        else:
            st.info("No sync state yet.")

        st.markdown("#### Scheduled jobs")
        st.write(scheduler_status())

        st.markdown("#### Action if a source shows 'failed'")
        st.markdown("""
| Source | Why it fails | Fix |
|---|---|---|
| Google Form | OAuth not completed / credentials missing | Run `scripts/google_oauth_setup.py` or configure service account + linked Sheet |
| Reddit | Missing official API credentials | Add REDDIT_CLIENT_ID/SECRET/USER_AGENT to .env and restart |
| YouTube | Missing YouTube Data API key | Add YOUTUBE_API_KEY to .env and restart |
| Play Store / App Store | Public source issue | Check error message; retry sync |
""")

st.markdown("---")
st.caption("Shared Expense Insights prototype | Live data from surveys, Reddit, YouTube, and app reviews.")
