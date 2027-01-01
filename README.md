# Live AI-Powered Product Discovery Engine (India)
Shared expenses & delayed settlements research platform.

Continuously collects public/survey signals, stores them historically in SQLite, analyzes each new record with validated structured JSON (OpenAI when configured, deterministic fallback otherwise), and presents evidence-backed insights in both a live Streamlit dashboard and a static Vercel dashboard.

## Business metric & solution guardrails
- **Primary metric:** 7-day settlement completion rate = % of relevant shared expenses settled within 7 days. Each relevant record gets `settlement_outcome` (`within_7d`, `delayed`, `unknown`) with supporting `outcome_evidence`; unknown timing is excluded from the denominator.
- **Opportunity ranking:** `0.40 × frequency + 0.30 × 7-day delay lift + 0.15 × recency + 0.15 × source coverage`, scaled by average confidence. Delay lift compares a problem's delay rate to the baseline delay rate among relevant records.
- **Hard guardrails:** automated reminders/auto-nudges, monetary incentives/cashback/penalties, and changes to UPI or payment functionality are never proposed or prioritised (`src/analysis/guardrails.py` sanitises any such proposal into an allowed direction: balance clarity, reconciliation, trust, social comfort, user-controlled summaries).

## What it includes

### 1) Google Form (live) integration
- **Primary path — Forms API OAuth 2.0** (`src/collectors/google_forms_oauth.py`): reads responses directly from the Form ID using `forms.responses.readonly`. Google API keys cannot read private form responses (`401 API keys are not supported by this API`).
- **Alternative path — Sheets API service account**: link the Form to a Google Sheet, share it as Viewer with the service account, and paste the Sheet URL in the sidebar.
- Auto-detects new responses, dedupes by `responseId`, preserves history, syncs every 10 min and via a manual **“Sync Form now”** button.
- Question IDs are mapped to readable labels via `src/collectors/google_form_question_map.json` (plus inference fallback), so no coded IDs appear in the dashboard.

### 2) Continuous public research collection (permitted sources)
- **Reddit** (official API via PRAW): multi-subreddit search across Indian personal-finance, city, flatmate/roommate, travel and student communities using shared-expense/trip/rent/owed-money queries. Requires official Reddit script-app credentials. When credentials are unavailable, user-pasted Reddit text can be imported with `scripts/import_reddit_paste.py` — only user-authored posts/comments and verbatim user quotes are stored (Reddit AI-generated summary prose excluded), links point to Reddit search where exact permalinks were not in the paste, and Ops still reports that live API auto-sync is unauthenticated.
- **YouTube** (official Data API v3): videos/comments about bill splitting, shared expenses, group travel and UPI settlements in India, with political/news "split" noise filtered out.
- **Google Play Store & Apple App Store**: newest public reviews for Google Pay, PhonePe and Splitwise; deduped by review ID.
- **Strict relevance gating** (`src/analysis/relevance.py`): generic UPI/payment failures, refunds, cashback, login bugs, and Splitwise subscription/daily-entry-limit complaints are excluded from shared-expense insights.

**Not auto-scraped (permission limits):** X/Instagram/Facebook/WhatsApp logged-in or private-group scraping is not used. Unavailable/restricted sources are explicitly marked as failed in the dashboard with their error message.

### 3) Automatic updates / scheduling
Background jobs (APScheduler, runs while app is running): Form every 10 min, Reddit every 6 h, YouTube every 24 h, app reviews every 24 h. Incremental checkpoints + DB unique constraint prevent duplicates; history is never overwritten. Ops/Freshness shows last success, next sync, new records and errors.

Both dashboards show a **🔄 Refresh · dd/mm/yyyy** button labelled with today's date and allow the date filter to include today. In Streamlit, clicking it syncs all sources up to today and regenerates the static snapshot; on the static Vercel site it reloads the latest published snapshot (`data/insights.json`) without cache.

### 4) Structured analysis engine
`src/analysis/openai_analyzer.py` (primary when `OPENAI_API_KEY` is configured) produces schema-validated JSON via a purpose-built system prompt: group/expense/stage/method/role/problems, 7-day outcome, what happened/expected/actual, why delayed, workaround, product opportunity, verbatim evidence quote, calibrated confidence and explicit ambiguous-record handling. `src/analysis/rule_based.py` is a transparent fallback using the same relevance, outcome and guardrail modules.

### 5) Golden dataset validation
`data/golden_dataset.json` contains **20 manually labelled records** (Survey, Play Store, App Store, YouTube, Reddit) with relevance, 7-day outcome, primary problem and prohibited-solution labels. Run:
```bash
PYTHONPATH=. .venv/bin/python scripts/evaluate_golden.py
```
This writes `data/golden_evaluation.json` (agreement % per dimension and overall) and is surfaced in the **Validation** tab alongside `data/golden_error_log.json`, which documents 3 real incorrect AI insights and the exact corrections applied.

### 6) Dashboards
- **Streamlit (live):** `streamlit_app.py` with Overview, Survey, Reddit, YouTube, App Reviews, Why delays happen, What works, Opportunities (7-day metric), Validation, AI Evidence Log, and Ops/Freshness.
- **Vercel (static):** `public/` with the same evidence-backed insight sections and filter dropdowns (source label shows “All sources selected”, source name for one, “Multiple selected (N)” otherwise).
- **AI Evidence Log** shows source link, verbatim quote, extracted insight, timestamp, confidence, analysis mode and validation result for each record.

## Setup

### 1. Install
```bash
cd /Users/dupeshbansal/final_project
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.streamlit.txt
```

### 2. Configure environment
```bash
cp .env.example .env
```
Fill in:
- `OPENAI_API_KEY` (real key enables live OpenAI structured analysis)
- `GOOGLE_FORM_ID` and OAuth Desktop client JSON at `credentials/oauth_client.json`, then run `.venv/bin/python scripts/google_oauth_setup.py`
- Optional service-account path (`GOOGLE_SERVICE_ACCOUNT_FILE`) + linked Sheet ID
- `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT` (official Reddit script app)
- `YOUTUBE_API_KEY` (YouTube Data API v3)

### 3. Run live collection + dashboard
```bash
streamlit run streamlit_app.py
```
Refresh the static snapshot after syncing new data:
```bash
PYTHONPATH=. .venv/bin/python scripts/export_for_vercel.py
git add public/data/insights.json && git commit -m "Refresh insights snapshot" && git push
```

### 4. Deploy the static dashboard on Vercel
Import `https://github.com/beaprogrammer08/Shared-Expense-Insights.git`. `vercel.json` sets `outputDirectory: public` and `.vercelignore` allowlists only `public/`, `vercel.json`, `package.json`, so Vercel builds it as a pure static site (no Python entrypoint detection). If Vercel shows a stale `[PYTHON_ENTRYPOINT_NOT_FOUND]` build error from an early commit, redeploy/re-import from current `main` with build cache cleared.

For continuous collection, keep `streamlit_app.py` running locally or on a persistent host (Streamlit Community Cloud / Render / Railway) with persistent storage for `data/` and secret storage for `.env` and `credentials/`.

## Project structure
```text
streamlit_app.py                    # Live Streamlit dashboard + scheduler
public/                             # Static Vercel dashboard + data/insights.json
scripts/export_for_vercel.py        # Stdlib-only SQLite → JSON export (email redaction)
scripts/evaluate_golden.py          # 20-record human-vs-AI agreement evaluation
scripts/run_sync_once.py            # One manual sync cycle
scripts/google_oauth_setup.py       # One-time Google Forms OAuth consent
data/golden_dataset.json            # 20 manually labelled records
data/golden_evaluation.json         # Agreement report
data/golden_error_log.json          # 3 documented AI errors + corrections
src/config.py                       # Env vars, subreddits/queries, app IDs
src/db.py                           # SQLite models, dedupe, sync state
src/scheduler.py                    # APScheduler orchestration
src/collectors/                     # Forms OAuth, Sheets, Reddit, YouTube, Play/App Store
src/analysis/relevance.py           # Strict relevance gate + 7-day outcome detection
src/analysis/guardrails.py          # Prohibited-solution detection & sanitisation
src/analysis/opportunities.py       # 7-day metric opportunity ranking
src/analysis/openai_analyzer.py     # Validated OpenAI structured JSON engine
src/analysis/rule_based.py          # Deterministic fallback analyzer
src/ui/data_access.py               # Dashboard data access
```
