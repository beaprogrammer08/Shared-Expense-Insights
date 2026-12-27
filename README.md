# Live AI-Powered Product Discovery Engine (India)
Shared expenses & delayed settlements research platform.

This project continuously collects public/survey signals, stores them historically in SQLite, analyzes each new record with OpenAI, and shows insights in a Streamlit dashboard.

## What it includes

### 1) Google Form (live) integration
- Paste your **Google Form link** or the **linked Google Sheet URL/ID** in the dashboard sidebar.
- Connects via **Google Sheets API** using a **service account** (OAuth-based Google auth).
- Auto-detects new rows (survey submissions).
- Imports incrementally (hash-based dedupe) — **no manual CSV uploads**.
- Updates DB + AI analysis on each sync.
- Preserves historical responses (no overwrites).
- Scheduled sync every **5–15 minutes** (default 10).
- Manual sync button: **"Sync Form now"**.

> Important: Google Forms responses must be linked to a Google Sheet. Share that sheet with the service account email as Viewer.

### 2) Continuous public research collection (permitted sources)
- **Reddit** (official API via PRAW): Indian personal finance / roommate / travel / campus communities + Splitwise/UPI dues queries.
- **YouTube** (official YouTube Data API v3): public videos/comments about splitting bills, shared expenses, UPI settlements in India.
- **Google Play Store**: public reviews for Splitwise / Google Pay / PhonePe (configurable).
- **Apple App Store**: public RSS review feed for relevant apps (configurable).

**Not auto-scraped (availability/permission limits):** X/Instagram/Facebook/WhatsApp logged-in/public-group scraping is not used. Only permitted APIs/official/public endpoints are used. The architecture supports adding an authorized provider adapter when credentials are available.

### 3) Automatic updates / scheduling
Background jobs (APScheduler, runs while app is running):
- Google Form: every 10 min (configurable)
- Reddit: every 6 hours
- YouTube: daily (configurable; default 24h)
- Play/App Store reviews: daily

Incremental ingestion:
- Uses source IDs/timestamps/continuation checkpoints.
- DB unique constraint prevents duplicates.
- Historical data is never overwritten.

Dashboard shows last success, next scheduled sync, new records last run, failures, and freshness.

### 4) OpenAI analysis engine
For every new record, extracts structured JSON:
- Group type, expense type, settlement stage, method, user role
- Problems (forgetfulness, awkward reminders, trust, incorrect balances, friction, disputes, etc.)
- What happened / expected / actual / why delayed / workaround / product opportunity
- Evidence quote + source URL preserved

### 5) Streamlit dashboard
Tabs: Overview, Survey Analysis, Reddit Insights, Social Media Insights, App Reviews, Behaviour Analysis, Successful Settlements, Opportunity Matrix, AI Evidence Log, Ops/Freshness.
Filters: date, source, group type, expense type, problem.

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
- `OPENAI_API_KEY`
- `GOOGLE_SERVICE_ACCOUNT_FILE` and share the target sheet with the service account email
- `GOOGLE_SHEET_ID` (or paste link in the dashboard)
- Reddit credentials (`REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT`)
- `YOUTUBE_API_KEY` (optional but recommended)

### 3. Google Sheets API (service account) steps
1. Google Cloud Console -> create/select project.
2. Enable **Google Sheets API** (and Drive API).
3. Create **Service Account** -> create JSON key.
4. Save key to `credentials/service_account.json`.
5. Open the Google Sheet linked to your Form -> **Share** -> add service account email (Viewer).
6. Paste the Sheet URL into the dashboard sidebar and click **Save link**.

### 4. Run the live local collector + Streamlit dashboard
```bash
streamlit run streamlit_app.py
```

### 5. Deploy the insights dashboard on Vercel
Vercel hosts the **static insights dashboard** (`public/`) built from a snapshot of the analyzed SQLite data. This avoids trying to run a long-running Streamlit server inside Vercel's serverless environment.

- `vercel.json` sets `outputDirectory: public` and `.vercelignore` excludes all Python sources so Vercel treats this as a pure static site (no `app.py` / WSGI detection).
- The script exports `data/research.db` → `public/data/insights.json` (stdlib only; redacts emails). On Vercel there is no local DB, so the committed snapshot in `public/data/insights.json` is served directly.
- After collecting new data locally, refresh the snapshot and push it:
  ```bash
  python3 scripts/export_for_vercel.py
  git add public/data/insights.json && git commit -m "Refresh insights snapshot" && git push
  ```
- For **continuous live collection**, run `streamlit_app.py` (local or on a persistent host such as Streamlit Community Cloud / Render / Railway with persistent storage for `data/` and secure secret storage for `.env` and `credentials/`).
- A correct Vercel deployment builds from a commit with `vercel.json` + `.vercelignore` and shows a build time after the static dashboard commits — never the initial `Initial research dashboard prototype` commit.

## Notes
- SQLite DB is stored at `data/research.db` by default.
- The scheduler runs inside the Streamlit process; keep it running for continuous updates.
- For production, split collectors/analysis into a separate worker process/container.
- Secrets should stay in `.env` / `credentials/` (gitignored).

## Project structure
```text
streamlit_app.py           # Live Streamlit dashboard + background collectors
public/                    # Vercel static insights dashboard (index.html, styles.css, app.js, data/insights.json)
scripts/export_for_vercel.py # Export SQLite snapshot to public/data/insights.json
vercel.json                # Vercel static build config
src/
  config.py                # env/config
  db.py                    # SQLite models & helpers
  scheduler.py             # APScheduler jobs
  collectors/              # source collectors
  analysis/openai_analyzer.py
  ui/data_access.py
```
