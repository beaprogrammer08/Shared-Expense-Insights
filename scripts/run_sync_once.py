"""Run one sync cycle manually (useful for cron/worker deployment)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.db import init_db
from src.scheduler import trigger_sync
from src.analysis.openai_analyzer import analyze_pending

def main():
    init_db()
    for s in ["google_form", "reddit", "youtube", "play_store", "app_store"]:
        print(trigger_sync(s))
    print(analyze_pending(limit=200))

if __name__ == "__main__":
    main()
