"""
Simplify Jobs Client
====================
Fetches the community-maintained New-Grad-Positions feed (same data behind
simplify.jobs / swelist.com) -- a firehose across ~20k companies, unlike
ats_clients.py which is driven per-company by data/target_companies.json.

The feed's own entries have no JD body text, only metadata, so raw_text is
fetched from each listing's posting URL (page HTML, tags stripped) -- but
only for listings that already look relevant by title, since fetching
hundreds of pages a run would be slow and mostly wasted on titles scrape.py
would reject anyway.

Returns jobs in the same normalized shape as ats_clients.py:
    {source_id, company, title, location, url, raw_text}
"""

from src.scraper.ats_clients import _get_json, _get_text, _strip_html

LISTINGS_URL = "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"
RELEVANT_CATEGORIES = {"Software", "Software Engineering"}

# ponytail: a plain length gate, not real content detection -- catches the
# two failure modes generic page-scraping hits: a JS-shell page with no
# server-rendered JD text (too short), and a page that dumps unrelated bulk
# text/data past stripped <script> blocks (too long). Upgrade to sniffing
# for actual JD-shaped content if this lets junk through.
MIN_JD_CHARS = 200
MAX_JD_CHARS = 20_000


def _title_prefilter(title: str) -> bool:
    # Imported lazily: scrape.py imports this module, so a top-level import
    # here would be circular.
    from src.scraper.scrape import SENIOR_KEYWORDS, TITLE_KEYWORDS

    return bool(TITLE_KEYWORDS.search(title)) and not SENIOR_KEYWORDS.search(title)


def fetch_simplify_jobs(seen: dict, limit: int) -> list:
    """
    Active Software/Software Engineering listings not already in `seen`
    (source_ids), title-prefiltered before fetching each posting's page text.
    A single listing's page fetch failing (dead link, JS-only page) is
    skipped rather than raised -- one broken listing shouldn't kill the feed.

    Stops once `limit` jobs are collected -- scrape.py's round-robin never
    draws more than the overall daily cap from any one source anyway, so
    fetching every title-matching listing's page (hundreds of real HTTP
    requests, some hitting a 15s timeout on dead links) is wasted work past
    that point, not just slow for no benefit.
    """
    listings = _get_json(LISTINGS_URL)

    jobs = []
    for entry in listings:
        if len(jobs) >= limit:
            break
        source_id = f"simplify:{entry['id']}"
        if (not entry["active"] or entry["category"] not in RELEVANT_CATEGORIES
                or source_id in seen or not _title_prefilter(entry["title"])):
            continue
        try:
            raw_text = _strip_html(_get_text(entry["url"]))
        except Exception:
            continue
        if not (MIN_JD_CHARS <= len(raw_text) <= MAX_JD_CHARS):
            continue
        jobs.append({
            "source_id": source_id,
            "company": entry["company_name"],
            "title": entry["title"],
            "location": ", ".join(entry.get("locations") or []),
            "url": entry["url"],
            "raw_text": raw_text,
        })
    return jobs


if __name__ == "__main__":
    found = fetch_simplify_jobs(seen={}, limit=10)
    print(f"{len(found)} relevant active listing(s) with fetched JD text.")
    for j in found[:5]:
        print(f"  {j['company']} - {j['title']} ({len(j['raw_text'])} chars)")
