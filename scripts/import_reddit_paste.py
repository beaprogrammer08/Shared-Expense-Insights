"""Import user-supplied Reddit text (copy-paste from Reddit) as Reddit records.

Rules:
- Imports ONLY user-authored posts, comments and verbatim user quotes shown in the paste.
- Excludes Reddit's AI-generated summary prose ("Responses are AI-generated...") and
  community directory/footer text.
- Does NOT fabricate permalinks or timestamps. source_url points to a real Reddit
  search URL for the exact title/quote; created_at_source is None when not in paste.
- Dedupes deterministically by content hash (source_id = manual_<sha256[:16]>), and
  preserves any official-API Reddit records in the database.
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.analysis.rule_based import analyze_rule_based  # noqa: E402
from src.db import get_db, Record, init_db, mark_analyzed, update_sync_state, upsert_record, utcnow  # noqa: E402

PROVENANCE = "user_pasted_reddit_text"

# Each item: (entry_kind, title, body, author, subreddit, url_kind, via_summary_quote)
ITEMS = [
    (
        "post",
        "Basic expense splitting shouldn’t need another subscription. Which splitwise alternative handles group trips well?",
        "6 of us are going to Porto in March and I said I’d sort the money side, which I’m already regretting. We used Splitwise last time and kept hitting the daily limit on the free version, so by day 3 there was a backlog of receipts in my notes app and nobody could remember who paid for the boat thing. Not paying monthly for something we use like twice a year. Any alternative where everyone can add expenses themselves and it works out who owes who at the end? Bonus if it does euros and pounds bc two of them are coming from Dublin. Doesn’t need to be pretty",
        "", "Just_Apps", "post", False,
    ),
    (
        "comment", "",
        "For a trip like Porto this is pretty much what I built sharepot for. No daily limit and no ads, and nobody needs an account: you create the group, send the link, and everyone adds their own expenses from their phone (iPhone and Android both work). At the end it shows who owes whom in as few transfers as possible.\n\nEuros and pounds work too: each expense can have its own currency, and the rate gets locked in when it's added, so the boat thing doesn't change value later.\n\nUp to three groups are free with equal splitting, so for twice a year you'd never need to pay. Uneven splits and a few extras are paid (yearly or one-time, if you hate subscriptions).",
        "", "Just_Apps", "comment", False,
    ),
    (
        "comment", "",
        "You have Spliit which is free and open source. But I don’t really like their UI, so I use wariwari instead. Just create a group and share the link with everyone. No account or app download needed, and it does multiple currencies too.\n\nYou can also connect it to ChatGPT and have it organize and record all the payments for you!\n\n(Disclosure: I’m the developer of wariwari)",
        "", "Just_Apps", "comment", False,
    ),
    (
        "comment", "",
        "I built Rachou. Everyone in the trip can add expenses, choose who shared each one and see who owes whom, so it doesn't all fall on the person organising. It's on iPhone and Android.\n\nThere is no daily expense limit, but the free allowance is 20 expenses per event across the whole group. After that, you can watch a video for each extra expense or use a one-time Event Pro purchase for that trip; a monthly subscription isn't required. For your currency question, balances stay separate by currency rather than being converted.\n\nhttps://rachou.tech/download",
        "", "Just_Apps", "comment", False,
    ),
    (
        "post",
        "I've been using Splitwise for a while and honestly, some parts of it just feel way more manual than they should be in 2026.",
        "I'm curious — what's the one thing about Splitwise that frustrates you the most?\n\nNot necessarily a missing feature. Just something about the experience that makes you think \"why do I have to do this?\"",
        "", "", "post", False,
    ),
    (
        "post",
        "Tired of Splitwise. Wanted an alternative",
        "So I've been tired of using Splitwise because of the paid tier and other issues. Everyone in the friends circle has their own UPI apps so it had become pretty hard to track longer beyond group splits, and WhatsApp did not have this feature either - hoping they'd do it sometime in the future. Wanted something without a lock-in.\n\nTried something as a PWA web app on beta - wanted some feedback on basic usage and how to go from here.\n\nSo here's Settl. (You can find it at settlmoney.in)\n\nFree and Open Source. Trying to make it self hostable.\n\nLet me know more usecases, feedback, suggestions and so, will add to roadmap and open up the GitHub repo so people can contribute as well",
        "", "", "post", False,
    ),
    # Verbatim user quotes displayed on Reddit's search page (AI prose excluded)
    (
        "comment", "",
        "I used to save up my expenses and then enter them all at once, once a month.",
        "krissyface", "personalfinance", "comment", True,
    ),
    (
        "comment", "",
        "Sometimes I’m sitting down to settle expenses with a group. It’s nice to be able to enter all of them in one sitting, and not have to do 3 now, then wait until tomorrow to enter the last two.",
        "", "", "comment", True,
    ),
    (
        "comment", "",
        "In general I find splitwise ui extremely easy to understand and use, alternative split options are nice to have. Simplify debt is a must.",
        "", "", "comment", True,
    ),
    (
        "comment", "",
        "I do like knowing what I owe without to calculate things by hand",
        "", "", "comment", True,
    ),
    (
        "comment", "",
        "Every expense being a little form: amount, payer, split, category, every single time.",
        "", "", "comment", True,
    ),
    (
        "comment", "",
        "I have used Splitwise for years. Don’t use Splitwise pay.",
        "", "", "comment", True,
    ),
    (
        "comment", "",
        "It’s free, has no ads or paywalls, and is designed for INR group expenses: flat/household ledgers, ongoing balances, shared subscriptions, and separating personal spending from shared splits.",
        "", "", "comment", True,
    ),
    (
        "comment", "",
        "Real task is moving all your friends to the new app. The inertia is real.",
        "", "", "comment", True,
    ),
    (
        "comment", "",
        "Tricount: probably the safest pick for a one-off trip. Free, everyone joins with a link and adds their own expenses, and it handles multiple currencies.",
        "", "", "comment", True,
    ),
    (
        "comment", "",
        "Splid: works offline (handy on the boat), with a one-time unlock instead of a subscription",
        "", "", "comment", True,
    ),
]


def reddit_search_url(text: str, url_kind: str) -> str:
    q = urllib.parse.quote(f'"{text[:120]}"')
    url = f"https://www.reddit.com/search/?q={q}"
    if url_kind == "comment":
        url += "&type=comment"
    return url


def main(dry_run: bool = False) -> None:
    init_db()
    inserted = 0
    skipped = 0
    with get_db() as db:
        for entry_kind, title, body, author, subreddit, url_kind, via_quote in ITEMS:
            content = f"{title}\n\n{body}".strip() if title else body
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
            source_id = f"manual_{digest}"
            query_text = (title or body).strip()
            url = reddit_search_url(query_text, url_kind)
            raw = {
                "provenance": PROVENANCE,
                "entry_kind": entry_kind,
                "subreddit": subreddit or None,
                "url_kind": "reddit_search_link",
                "quoted_in_reddit_ai_summary": via_quote,
                "permalink_available": False,
                "note": (
                    "Exact permalink and post date were not present in the user's pasted Reddit text. "
                    "Link opens Reddit search for the exact title/quote. Reddit AI-generated summary "
                    "sentences and community directory text were excluded."
                ),
            }
            if dry_run:
                a = analyze_rule_based(content, {"source": "reddit", "title": title, "url": url})
                print(f"[{digest[:6]}] rel={a['relevant']} out={a['settlement_outcome']} probs={a['problems']} :: {content[:80]}")
                continue

            ok = upsert_record(
                db, source="reddit", source_id=source_id, source_url=url,
                author=author, title=title or body[:120], content=content,
                created_at_source=None, raw_json=json.dumps(raw, ensure_ascii=False),
            )
            if not ok:
                skipped += 1
                continue
            inserted += 1
            row = db.query(Record).filter_by(source="reddit", source_id=source_id).one()
            analysis = analyze_rule_based(content, {"source": "reddit", "title": title, "url": url})
            mark_analyzed(db, row.id, analysis, error="")

        if not dry_run:
            reddit_total = db.query(Record).filter_by(source="reddit").count()
            # Keep API sync health honest: official Reddit API is still unauthenticated,
            # but manually pasted Reddit items are present and analysed.
            update_sync_state(
                db, "reddit",
                last_sync_at=utcnow(),
                last_status="failed",
                last_error=(
                    f"Reddit official API auto-sync unavailable (REDDIT_CLIENT_ID/SECRET not set). "
                    f"{reddit_total} user-pasted Reddit records imported manually from Reddit page text."
                ),
                records_total=reddit_total,
                records_last_run=inserted,
            )
    if not dry_run:
        print(f"Reddit manual import complete: inserted={inserted}, already_present={skipped}")


if __name__ == "__main__":
    main(dry_run="--dry-run" in sys.argv)
