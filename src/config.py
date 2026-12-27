import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")

def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

GOOGLE_SERVICE_ACCOUNT_FILE = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "credentials/service_account.json")
GOOGLE_SHEET_ID = os.getenv("GOOGLE_SHEET_ID", "")
GOOGLE_SHEET_WORKSHEET = os.getenv("GOOGLE_SHEET_WORKSHEET", "")
GOOGLE_FORM_LINK = os.getenv("GOOGLE_FORM_LINK", "")
GOOGLE_OAUTH_CLIENT_FILE = os.getenv("GOOGLE_OAUTH_CLIENT_FILE", "credentials/oauth_client.json")
GOOGLE_FORMS_OAUTH_TOKEN_FILE = os.getenv("GOOGLE_FORMS_OAUTH_TOKEN_FILE", "credentials/forms_oauth_token.json")
GOOGLE_FORM_ID = os.getenv("GOOGLE_FORM_ID", "1NOC44ixaUyFzQhK150KMFt-QcCehlYNA8klM1XvjTBg")

REDDIT_CLIENT_ID = os.getenv("REDDIT_CLIENT_ID", "")
REDDIT_CLIENT_SECRET = os.getenv("REDDIT_CLIENT_SECRET", "")
REDDIT_USER_AGENT = os.getenv("REDDIT_USER_AGENT", "expense-research-bot/0.1")

YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "")

PLAY_STORE_APP_IDS = [x.strip() for x in os.getenv(
    "PLAY_STORE_APP_IDS",
    "com.Splitwise.SplitwiseMobile,com.google.android.apps.nbu.paisa.user,com.phonepe.app"
).split(",") if x.strip()]
APP_STORE_APP_IDS = [x.strip() for x in os.getenv(
    "APP_STORE_APP_IDS", "458023433,1193357041,1170055821"
).split(",") if x.strip()]
APP_STORE_COUNTRY = os.getenv("APP_STORE_COUNTRY", "in")

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(BASE_DIR / 'data' / 'research.db').as_posix()}")
SYNC_FORM_MINUTES = _int("SYNC_FORM_MINUTES", 10)
SYNC_REDDIT_HOURS = _int("SYNC_REDDIT_HOURS", 6)
SYNC_SOCIAL_HOURS = _int("SYNC_SOCIAL_HOURS", 24)
SYNC_REVIEWS_HOURS = _int("SYNC_REVIEWS_HOURS", 24)
TIMEZONE = os.getenv("TIMEZONE", "Asia/Kolkata")

# Research scope
REDDIT_SUBREDDITS = [
    # Personal finance & India-wide communities
    "india", "personalfinanceindia", "IndiaInvestments", "IndianStudents",
    # Cities / flatmates / rent / roommates
    "bangalore", "mumbai", "delhi", "Chennai", "Hyderabad", "pune",
    # Travel & shared trip expenses
    "travelindia", "backpacking", "solotravel", "IncredibleIndia",
    # Shared living / campus
    "Indiangamers", "developersIndia",
]
REDDIT_SUBREDDITS = [s.strip() for s in REDDIT_SUBREDDITS if s.strip()]

REDDIT_QUERIES = [
    # Flatmates / roommates / rent
    "roommate rent split",
    "flatmate expenses shared",
    "roommate owes money",
    "rent split UPI",
    # Travel / trips
    "trip expenses split friends",
    "Goa trip split money",
    "travel group settle expenses",
    # Shared expenses / settlement delay / awkward reminders
    "splitwise india friends",
    "split bill UPI friends",
    "friend owes money india",
    "pending dues roommate",
    "awkward asking money back",
    "settle up delayed payment friends",
    "shared expenses flatmates",
]

YOUTUBE_EXCLUDED_TERMS = [
    "delimitation", "india bloc", "congress", "bjp", "rjd", "rahul gandhi", "politics",
    "election", "lok sabha", "alliance",
]

YOUTUBE_QUERIES = [
    "splitwise india review",
    "split bills app india",
    "UPI split expenses friends",
    "roommate expenses india",
    "settle expenses app india",
]

APP_NAME_MAP = {
    "com.Splitwise.SplitwiseMobile": "Splitwise (Android)",
    "com.google.android.apps.nbu.paisa.user": "Google Pay (Android)",
    "com.phonepe.app": "PhonePe (Android)",
    "458023433": "Splitwise (iOS)",
    "1193357041": "Google Pay (iOS)",
    "1170055821": "PhonePe (iOS)",
}
