import json
from datetime import datetime, timedelta, timezone

import pandas as pd
import plotly.express as px
import streamlit as st

from src.config import (
    SYNC_FORM_MINUTES, SYNC_REDDIT_HOURS, SYNC_SOCIAL_HOURS, SYNC_REVIEWS_HOURS,
    OPENAI_API_KEY, GOOGLE_SHEET_ID, REDDIT_CLIENT_ID, YOUTUBE_API_KEY,
)
from src.db import init_db
from src.scheduler import get_scheduler, trigger_sync, scheduler_status
from src.ui.data_access import load_records, load_sync_state, get_form_link, save_form_link
from src.utils import extract_google_sheet_id

st.set_page_config(page_title="Shared Expense Research Engine (India)", layout="wide")
# Compact, left-aligned checkboxes inside filter dropdown popovers
st.markdown("""
<style>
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
    accent-color: #2f5fe0;
}
</style>
""", unsafe_allow_html=True)
init_db()

# Start scheduler once per process
@st.cache_resource
def _start_scheduler():
    return get_scheduler()

_start_scheduler()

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

c1, c2 = st.columns([1, 3])
with c1:
    if st.button("🔄 Refresh view", use_container_width=True):
        st.rerun()
with c2:
    st.caption("This view updates automatically when new data is collected. Use refresh to reload the latest results.")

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
            results = []
            for sname in ["google_form", "reddit", "youtube", "play_store", "app_store"]:
                results.append(trigger_sync(sname))
            st.session_state["last_sync_results"] = results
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
            "OpenAI key": bool(OPENAI_API_KEY),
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
3. **Analyze (beyond sentiment):** each new record is classified (group, expense, stage, method, role, problems) and structured fields are extracted (what happened/expected/actual, why delayed, workaround, opportunity). OpenAI used when configured; transparent rule-based fallback used in local demo.
4. **Identify themes:** problems are grouped into recurring themes (forgetfulness, awkward reminders, trust, incorrect balances, payment friction, disputes, etc.) and quantified by frequency/recency/source coverage.
5. **Compare opportunities:** themes are scored/prioritized by impact on the business metric (*reduce time-to-settle / increase settlement completion*).
6. **Validate:** "Evidence" tab provides the AI Evidence Log — original quote, source URL, extracted fields, confidence, analysis mode, and status for every record so insights can be audited.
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
- **Explicit “success” tracking:** records are classified by settlement stage (including *Completed/Marked settled*); the “What works” tab surfaces successful-settlement signals.
- **Evidence over opinion:** every insight shows the original quote, source link, timestamp, and analysis confidence/mode.
- **Consistency check across sources:** opportunities are prioritised by frequency + recency + *source coverage* (not volume from one noisy channel alone).
- **Permitted access only:** official APIs/public endpoints and user-consented Form access; no logged-in scraping. Missing sources are shown as unavailable.
- **Caution:** results are directional research signals, not a statistically representative sample of all Indian users.
""")
f1, f2, f3, f4, f5 = st.columns(5)
if not df.empty:
    min_date = pd.to_datetime(df["collected_at"]).min().date()
    max_date = pd.to_datetime(df["collected_at"]).max().date()
else:
    min_date = max_date = datetime.now().date()
with f1:
    st.markdown("**Date range**", help="Show records collected in this period.")
    date_range = st.date_input("Date range", value=(min_date, max_date), label_visibility="collapsed")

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
    cols = ["collected_at","source","title","evidence_quote","settlement_stage","why_settlement_delayed","product_opportunity","source_url"]
    cols = [c for c in cols if c in frame.columns]
    show = frame[cols].head(n).copy()
    if "source" in show.columns:
        show["source"] = show["source"].map(lambda x: SOURCE_LABELS.get(x, x))
    rename = {
        "collected_at":"Collected on",
        "source":"Source",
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
    c2.metric("New in last 24 hours", new_24h)
    c3.metric("Matching your filters", len(filtered))
    analyzed_pct = (filtered["analyzed"].mean() * 100) if not filtered.empty else 0
    c4.metric("AI-analyzed", f"{analyzed_pct:.0f}%")

    # Plain-language insights
    if not filtered.empty:
        probs = filtered.explode("problems")
        probs = probs[probs["problems"].notna() & (probs["problems"] != "")]
        top_problem = probs["problems"].value_counts().index[0] if not probs.empty else "No clear problem yet"
        top_problem_count = int(probs["problems"].value_counts().iloc[0]) if not probs.empty else 0

        delayed = filtered[filtered["settlement_stage"].isin(["Requested","Promised","Initiated","Added","Unknown"])]
        delayed_pct = human_pct(len(delayed), len(filtered))

        methods = filtered.explode("settlement_method")
        methods = methods[methods["settlement_method"].notna() & (methods["settlement_method"] != "")]
        top_method = methods["settlement_method"].value_counts().index[0] if not methods.empty else "Not clear"

        groups = filtered.explode("group_type")
        groups = groups[groups["group_type"].notna() & (groups["group_type"] != "")]
        top_group = groups["group_type"].value_counts().index[0] if not groups.empty else "Not clear"

        st.markdown("### Key insights (easy view)")
        i1, i2, i3 = st.columns(3)
        i1.success(f"**Most common problem:** {top_problem}\n\nSeen in {top_problem_count} records.")
        i2.warning(f"**Where money gets stuck:** {delayed_pct} of filtered records are not fully settled yet.\n\nMost mentioned method: {top_method}.")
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
        st.markdown("#### Evidence")
        show_evidence_table(r_df.sort_values("collected_at", ascending=False), n=30)
    else:
        st.info("No Reddit data yet. Add Reddit API credentials in .env and sync.")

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
        stuck = int(stage_counts[stage_counts["settlement_stage"].isin(["Added","Requested","Promised","Initiated","Unknown"])]["count"].sum())
        done = int(stage_counts[stage_counts["settlement_stage"].isin(["Completed","Marked settled"])]["count"].sum())
        st.info(f"**Insight:** {stuck} records show money still stuck/in progress, while {done} show completed settlement. The biggest drop-off points are the tallest bars before 'Completed'.")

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
        success = s[s["settlement_stage"].isin(["Completed","Marked settled"]) | s["content"].fillna("").str.lower().str.contains("settled|paid back|cleared", regex=True)]
        st.metric("Signals of successful/quick settlement", len(success))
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

# 8. Opportunity Matrix
with tabs[7]:
    st.subheader("Best product opportunities (prioritized)")
    st.caption("Goes beyond sentiment: problems are identified, quantified, and compared against a business metric (faster successful settlement).")

    st.markdown("""
**Business metric (target):** *Settlement completion rate / time-to-settle* for shared expenses (reduce delayed or stuck settlements).
**How to read scores:** Priority combines **frequency** (how often), **recency** (how current), and **source coverage** (seen across survey + public sources). This is directional evidence, not a statistically representative survey.
""")
    o = filtered.copy()
    if not o.empty:
        # Build opportunity scoring from problem frequency x recency x evidence availability
        probs = o.explode("problems")
        probs = probs[probs["problems"].notna() & (probs["problems"] != "")]
        if probs.empty:
            st.info("No classified problems yet for the selected filters.")
        else:
            now = pd.Timestamp.now(tz="UTC")
            probs["collected_at"] = pd.to_datetime(probs["collected_at"], utc=True, errors="coerce")
            probs["recency_days"] = (now - probs["collected_at"]).dt.total_seconds() / 86400.0
            probs["recency_weight"] = (1 / (1 + probs["recency_days"].clip(lower=0))).fillna(0.5)
            agg = probs.groupby("problems").agg(
                frequency=("problems", "size"),
                recency_score=("recency_weight", "sum"),
                sources=("source", "nunique"),
                sample_quote=("evidence_quote", "last"),
                sample_opportunity=("product_opportunity", "last"),
            ).reset_index()
            # normalize
            for col in ["frequency","recency_score","sources"]:
                mx = agg[col].max() or 1
                agg[col+"_n"] = agg[col] / mx
            agg["priority_score"] = (0.5*agg["frequency_n"] + 0.3*agg["recency_score_n"] + 0.2*agg["sources_n"]).round(3)
            agg = agg.sort_values(["priority_score","frequency"], ascending=False)
            top = agg.iloc[0]
            st.success(f"**Top opportunity:** Solve **{top['problems']}** first. It appears {int(top['frequency'])} times across {int(top['sources'])} source(s). Suggested direction: {top['sample_opportunity']}")
            show_agg = agg[["problems","priority_score","frequency","sources","sample_opportunity","sample_quote"]].rename(columns={
                "problems":"Problem",
                "priority_score":"Priority (0-1)",
                "frequency":"How often seen",
                "sources":"Sources covered",
                "sample_opportunity":"Product idea",
                "sample_quote":"Example user quote",
            })
            st.dataframe(show_agg, use_container_width=True, hide_index=True)
            st.plotly_chart(px.scatter(agg, x="frequency", y="sources", size="recency_score", color="priority_score",
                                       hover_name="problems", title="Opportunity matrix (frequency vs source coverage; size=recency)"),
                            use_container_width=True)
    else:
        st.info("No data yet.")

# 9. AI Evidence Log
with tabs[8]:
    st.subheader("Evidence (what users actually said)")
    st.caption("Every insight is backed by an original quote and source link.")
    e = filtered.copy()
    if not e.empty:
        cols = ["collected_at","source","source_url","title","evidence_quote","what_happened","what_user_expected",
                "what_actually_happened","why_settlement_delayed","workaround_used","product_opportunity","confidence","analyzed","analysis_error"]
        cols = [c for c in cols if c in e.columns]
        only_relevant = st.checkbox("Show only records related to shared expenses/settlements", value=True)
        if only_relevant and "relevant" in e.columns:
            e = e[e["relevant"] == True]
        st.dataframe(e[cols].sort_values("collected_at", ascending=False).head(200), use_container_width=True, hide_index=True)

        st.markdown("#### Quick quote cards")
        for _, row in e.sort_values("collected_at", ascending=False).head(30).iterrows():
            quote = row.get("evidence_quote") or (str(row.get("content",""))[:280])
            url = row.get("source_url") or ""
            src = SOURCE_LABELS.get(row.get('source'), row.get('source'))
            st.markdown(f"- **{src}:** {quote}")
            if url:
                st.caption(url)
    else:
        st.info("No records yet.")


# Ops / Freshness
if admin_view:
    with tabs[9]:
        st.subheader("Source freshness & sync health")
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
