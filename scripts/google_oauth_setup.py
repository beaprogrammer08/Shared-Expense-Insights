"""
One-time OAuth 2.0 authorization for Google Forms responses.

Prerequisites:
1. Google Cloud Console -> Enable "Google Forms API".
2. APIs & Services -> Credentials -> Create Credentials -> OAuth client ID -> Desktop app.
3. Download JSON -> save as credentials/oauth_client.json.

Run:
    .venv/bin/python scripts/google_oauth_setup.py
A browser window opens for you to sign in and approve read-only access to your Form responses.
Token is saved to credentials/forms_oauth_token.json and auto-refreshed thereafter.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.db import init_db
from src.collectors.google_forms_oauth import get_oauth_credentials, GoogleFormsOAuthCollector

if __name__ == "__main__":
    init_db()
    creds = get_oauth_credentials(interactive=True)
    print("OAuth authorization successful. Now fetching form responses...")
    print(GoogleFormsOAuthCollector().sync(interactive=False))
