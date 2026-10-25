"""
LinkedIn Client
===============
Fetches a single LinkedIn job posting via the Apify "bebity/linkedin-jobs-scraper"
actor. A direct unauthenticated fetch of a LinkedIn job URL doesn't work --
confirmed by testing: LinkedIn's anti-bot wall silently returns an unrelated
generic search-results page instead of erroring, which is worse than a clean
403. Apify runs a real browser session behind the scenes to get past that.

Setup: create an Apify account, generate an API token (Settings ->
Integrations), add it to .env as APIFY_API_KEY. Costs ~$0.001-0.0015 per job
looked up -- negligible for pasting one link at a time.

Returns a job in the same normalized shape as ats_clients.py:
    {source_id, company, title, location, url, raw_text}
"""

import json
import os
import urllib.request

from dotenv import load_dotenv

from src.scraper.ats_clients import _strip_html

load_dotenv()

ACTOR_ID = "bebity~linkedin-jobs-scraper"
RUN_SYNC_URL = f"https://api.apify.com/v2/acts/{ACTOR_ID}/run-sync-get-dataset-items"


def fetch_linkedin_job(url: str, timeout: int = 280) -> dict:
    """
    Run the Apify actor synchronously against a single LinkedIn job URL and
    return its one result in the normalized job shape. Raises RuntimeError
    (not a bare exception) with a message fit to show directly in the
    dashboard -- missing token, no results (expired/private posting), or a
    request failure all need to surface clearly to someone pasting a link
    from their phone, not just a stack trace.
    """
    token = os.environ.get("APIFY_API_KEY")
    if not token:
        raise RuntimeError("APIFY_API_KEY not set in .env -- see linkedin_client.py docstring for setup.")

    payload = json.dumps({"startUrls": [{"url": url}]}).encode()
    req = urllib.request.Request(
        f"{RUN_SYNC_URL}?token={token}",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            results = json.load(resp)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Apify request failed ({e.code}): {e.read().decode(errors='replace')[:300]}") from e

    if not results:
        raise RuntimeError(f"Apify returned no results for {url} -- posting may be expired, private, or removed.")

    job = results[0]
    raw_text = job.get("descriptionText") or _strip_html(job.get("descriptionHtml", ""))
    return {
        "source_id": f"linkedin:{job.get('id', url)}",
        "company": job.get("companyName", ""),
        "title": job.get("title", ""),
        "location": job.get("location", ""),
        "url": job.get("link", url),
        "raw_text": raw_text,
    }


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        print("Usage: python linkedin_client.py <linkedin_job_url>")
        sys.exit(1)

    found = fetch_linkedin_job(sys.argv[1])
    print(f"{found['company']} - {found['title']} ({found['location']})")
    print(f"{len(found['raw_text'])} chars of JD text")
