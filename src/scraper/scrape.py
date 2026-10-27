"""
Job Scraper
===========
Input:  data/target_companies.json (company name + ATS + board token)
Output: new job postings' JD text written to data/raw_jds/<slug>.txt, ready
        for main.py's run_pipeline; data/seen_jobs.json updated so the same
        posting is never re-fetched or re-tailored on a later run.

Pulls from each company's public ATS job-board API via ats_clients.py,
filters to the configured roles (title keywords) that don't read as senior, and caps
how many new jobs get written per run (daily_cap in data/config.json, default 15) -- each one turns into an
LLM call downstream, so an unbounded scrape would quietly burn tokens on a
daily cron.
"""

import json
import os
import re
from datetime import datetime, timedelta
from itertools import zip_longest

from src.config import CONFIG
from src.scraper.ats_clients import fetch_company_jobs
from src.scraper.simplify_client import fetch_simplify_jobs
from src.tracker.db import applied_count_since

HERE = os.path.dirname(os.path.abspath(__file__))
COMPANIES_PATH = os.path.join(HERE, "..", "..", "data", "target_companies.json")
SEEN_PATH = os.path.join(HERE, "..", "..", "data", "seen_jobs.json")
RAW_JD_DIR = os.path.join(HERE, "..", "..", "data", "raw_jds")

DAILY_CAP = CONFIG["daily_cap"]

# Simplify is one feed standing in for ~20k companies vs. ~10 named ones in
# target_companies.json -- capping it as a share of daily_cap (not a fixed
# count) keeps that balance stable if daily_cap changes later.
SIMPLIFY_SHARE = 0.5

# ponytail: deliberately conservative (only the clearest unambiguous
# phrasing) -- a false negative here just falls through to the stricter,
# higher-precision check in main.py (against the JD parser's own
# required_skills, after an LLM call), but a false positive here would
# silently drop a real job before ever looking at it. Does NOT bare-match
# "citizen" or "clearance" alone, since those also show up in EEO boilerplate
# ("race, color, ... citizenship, marital status...") and conditional
# phrasing ("clearance eligibility may be required depending on program")
# that isn't actually a hard requirement -- both seen in real scraped JDs.
# Alternatives are keyed by the skip_postings_that_require rule that enables them.
_SKIP_PATTERNS = {
    "citizenship": r"must be (?:a |an )?(?:u\.?s\.?|united states) citizen"
                   r"|applicants?[^.]{0,40}must be[^.]{0,20}citizens?",
    "clearance": r"clearance level:?\s*(?:ts/sci|top secret|secret|confidential|public trust)",
}
# Intern words get their own regex because simplify_client.py filters on
# SENIOR_KEYWORDS only; any other word a user adds is treated as seniority.
INTERN_WORDS = {"intern", "internship", "co-op", "coop"}


def _keyword_re(words):
    words = [w.strip() for w in words if w.strip()]
    # (?!) never matches, so no words rejects nothing instead of everything;
    # (?<!\w)/(?!\w) instead of \b so words like "c++" or ".net" can match
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, words)) + r")(?!\w)" if words else r"(?!)",
                      re.IGNORECASE)


def _build_filters(cfg):
    """(title, senior, intern, clearance/citizenship) regexes for a config dict."""
    exclude = cfg["exclude_title_words"]
    skip = "|".join(p for rule, p in _SKIP_PATTERNS.items() if rule in cfg["skip_postings_that_require"])
    return (_keyword_re(cfg["roles"]),
            _keyword_re([w for w in exclude if w.strip().lower() not in INTERN_WORDS]),
            _keyword_re([w for w in exclude if w.strip().lower() in INTERN_WORDS]),
            re.compile(skip or r"(?!)", re.IGNORECASE))


# ponytail: regex heuristics, not a real seniority classifier -- upgrade to
# an LLM seniority check on raw_text if these let too much through. Exact
# whole-word match only: "lead" does not match "leader" or "leadership", and
# multi-word entries need single spaces.
TITLE_KEYWORDS, SENIOR_KEYWORDS, INTERN_KEYWORDS, CLEARANCE_CITIZENSHIP_RE = _build_filters(CONFIG)

# Many companies post one experienced-hire req covering a wide band (e.g.
# "2-12+ years") and explicitly steer new grads elsewhere in a boilerplate
# note -- that note is a clearer entry-level signal than the number range.
NEW_GRAD_EXCLUDED_RE = re.compile(r"new grad[^.]{0,100}(?:do not apply|not eligible)", re.IGNORECASE)
MIN_YEARS_RE = re.compile(r"(\d{1,2})\+?\s*(?:-\s*\d{1,2}\+?\s*)?years?\s+of\s+(?:industry\s+|professional\s+)?(?:software\s+engineering\s+|work\s+)?experience", re.IGNORECASE)
MAX_MIN_YEARS = CONFIG["max_years_required"]  # reject if the stated minimum requirement exceeds this

# US-only: reject a listing only when its location string names a country/city
# clearly outside the US and gives no US option -- a multi-region posting
# (e.g. "London, UK, Chicago, IL") still passes since a US option exists.
# An ambiguous location (bare "San Francisco", no state token) is allowed
# rather than rejected, since a false "keep" costs nothing but a false reject
# silently drops a real US posting.
US_STATE_RE = re.compile(
    r"\b(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|"
    r"MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC)\b"
)
US_PHRASE_RE = re.compile(r"\bUSA\b|United States|U\.S\.|\bUS\b")
# ponytail: a blocklist of common non-US countries/tech-hub cities, not a
# geo database -- upgrade to a real geocoder if a gap here lets one through.
NON_US_LOCATION_RE = re.compile(
    r"\b(china|india|canada|united kingdom|uk|singapore|germany|france|ireland|"
    r"netherlands|australia|mexico|brazil|poland|ukraine|israel|japan|vietnam|"
    r"philippines|indonesia|malaysia|thailand|spain|italy|portugal|switzerland|"
    r"sweden|norway|denmark|finland|austria|belgium|new zealand|south korea|"
    r"hong kong|taiwan|dubai|uae|toronto|vancouver|montreal|london|bangalore|"
    r"bengaluru|mumbai|delhi|hyderabad|pune|chennai|sydney|melbourne|berlin|"
    r"munich|paris|tokyo|dublin|amsterdam|zurich)\b",
    re.IGNORECASE,
)

US_ONLY = CONFIG["us_only"]


def is_us_location(location: str) -> bool:
    if not US_ONLY:
        return True
    if US_STATE_RE.search(location) or US_PHRASE_RE.search(location):
        return True
    return not NON_US_LOCATION_RE.search(location)


def _load_json(path: str, default):
    if not os.path.exists(path):
        return default
    with open(path) as f:
        return json.load(f)


def _slugify(company: str, title: str, source_id: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", f"{company}_{title}".lower()).strip("_")
    tail = re.sub(r"[^a-z0-9]+", "", source_id.lower())[-8:]
    return f"{base}_{tail}"


def is_relevant(job: dict) -> bool:
    """Applies the configured filters: title matches a target role, has no
    excluded word, no unambiguous citizenship/clearance requirement (if
    configured), not explicitly steering new grads away, no stated
    years-of-experience minimum above MAX_MIN_YEARS, and US-based (or a US
    option, for multi-region postings) when US-only is on."""
    title, text = job["title"], job["raw_text"]
    if not TITLE_KEYWORDS.search(title) or SENIOR_KEYWORDS.search(title) or INTERN_KEYWORDS.search(title):
        return False
    if not is_us_location(job.get("location", "")):
        return False
    if CLEARANCE_CITIZENSHIP_RE.search(text):
        return False
    if NEW_GRAD_EXCLUDED_RE.search(text):
        return False
    min_years = [int(m.group(1)) for m in MIN_YEARS_RE.finditer(text)]
    return not min_years or min(min_years) <= MAX_MIN_YEARS


def _at_application_cap(company_name: str, cap: dict) -> bool:
    """
    True if this company's real-world application cap (e.g. OpenAI's 5 per
    180 days) is already used up in the rolling window -- stops burning LLM
    calls tailoring resumes for postings you couldn't submit anyway. Fails
    open (assumes not at cap) if the tracker DB isn't initialized yet, so a
    fresh checkout doesn't error on its first run.
    """
    try:
        cutoff = (datetime.now() - timedelta(days=cap["days"])).isoformat(timespec="seconds")
        return applied_count_since(company_name, cutoff) >= cap["count"]
    except Exception:
        return False


def scrape_new_jobs(companies_path: str = COMPANIES_PATH, seen_path: str = SEEN_PATH,
                     raw_jd_dir: str = RAW_JD_DIR, daily_cap: int = DAILY_CAP) -> list:
    """
    Fetch jobs from every configured company, skip anything already in
    seen_jobs.json or not title-relevant, write up to daily_cap new postings'
    JD text to raw_jd_dir, and mark only those as seen -- a company fetch
    failure or hitting the cap doesn't blacklist a job that was never looked
    at. Returns [{slug, path, company, title, url}] for jobs written.
    """
    companies = _load_json(companies_path, [])
    seen = _load_json(seen_path, {})
    # Some ATSes (confirmed on Palantir/Lever) repost the identical role under
    # a brand-new posting id instead of updating the existing one, so
    # source_id alone lets the same title back in indefinitely -- dedup on
    # (company, title) too, seeded from history and updated as this run goes.
    seen_titles = {(v["company"], v["title"]) for v in seen.values()}

    os.makedirs(raw_jd_dir, exist_ok=True)

    per_company = []
    for company in companies:
        cap = company.get("application_cap")
        if cap and _at_application_cap(company["name"], cap):
            print(f"  [SKIPPED {company['name']}, at application cap "
                  f"({cap['count']} per {cap['days']}d) -- no point tailoring more you can't submit]")
            per_company.append([])
            continue
        try:
            per_company.append(fetch_company_jobs(company))
        except Exception as e:
            print(f"  [SKIPPED {company['name']}, fetch failed: {e}]")
            per_company.append([])
    try:
        simplify_limit = max(1, round(daily_cap * SIMPLIFY_SHARE))
        per_company.append(fetch_simplify_jobs(seen, limit=simplify_limit))
    except Exception as e:
        print(f"  [SKIPPED Simplify feed, fetch failed: {e}]")
        per_company.append([])

    # Round-robin across companies (one job at a time per company) so the
    # daily cap doesn't get drained entirely by whichever company happens to
    # come first and has a lot of listings.
    written = []
    for round_jobs in zip_longest(*per_company):
        for job in round_jobs:
            if len(written) >= daily_cap:
                break
            title_key = (job["company"], job["title"]) if job else None
            if job is None or job["source_id"] in seen or title_key in seen_titles or not is_relevant(job):
                continue

            slug = _slugify(job["company"], job["title"], job["source_id"])
            raw_path = os.path.join(raw_jd_dir, f"{slug}.txt")
            with open(raw_path, "w") as f:
                f.write(f"{job['title']} at {job['company']}\n{job['location']}\n{job['url']}\n\n{job['raw_text']}")

            seen[job["source_id"]] = {"slug": slug, "company": job["company"], "title": job["title"]}
            seen_titles.add(title_key)
            written.append({
                "slug": slug, "path": raw_path,
                "company": job["company"], "title": job["title"], "url": job["url"],
            })
        if len(written) >= daily_cap:
            break

    with open(seen_path, "w") as f:
        json.dump(seen, f, indent=2)

    return written


if __name__ == "__main__":
    new_jobs = scrape_new_jobs()
    if not new_jobs:
        print("No new matching jobs found.")
    for j in new_jobs:
        print(f"  {j['company']} - {j['title']} -> {j['path']}")
    print(f"\n{len(new_jobs)} new job(s) written.")
