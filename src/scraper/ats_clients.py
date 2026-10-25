"""
ATS Clients
===========
Thin wrappers around public job-board JSON APIs -- Greenhouse, Lever, Ashby --
the three ATS platforms companies in data/target_companies.json use. These
are the companies' own published APIs (same data their public careers page
shows), not scraping: no login, no anti-bot fragility, no ToS risk.

Each fetch_* function returns jobs in the same normalized shape so scrape.py
doesn't need to know which ATS a given company uses:
    {source_id, company, title, location, url, raw_text}
"""

import html
import json
import re
import urllib.request


def _get_text(url: str, timeout: int = 15) -> str:
    # Ashby 403s the default urllib user agent; a real one satisfies all three ATSes.
    req = urllib.request.Request(url, headers={"User-Agent": "job-app-pipeline/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode(resp.headers.get_content_charset() or "utf-8")


def _get_json(url: str):
    return json.loads(_get_text(url))


def _strip_html(raw: str) -> str:
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw or "")
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def fetch_greenhouse(company: str, token: str) -> list:
    jobs = _get_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true").get("jobs", [])
    return [
        {
            "source_id": f"greenhouse:{token}:{j['id']}",
            "company": company,
            "title": j["title"],
            "location": (j.get("location") or {}).get("name", ""),
            "url": j["absolute_url"],
            "raw_text": _strip_html(j.get("content", "")),
        }
        for j in jobs
    ]


def fetch_lever(company: str, token: str) -> list:
    jobs = _get_json(f"https://api.lever.co/v0/postings/{token}?mode=json")
    return [
        {
            "source_id": f"lever:{token}:{j['id']}",
            "company": company,
            "title": j["text"],
            "location": (j.get("categories") or {}).get("location", ""),
            "url": j["hostedUrl"],
            "raw_text": j.get("descriptionPlain") or _strip_html(j.get("description", "")),
        }
        for j in jobs
    ]


def fetch_ashby(company: str, token: str) -> list:
    jobs = _get_json(f"https://api.ashbyhq.com/posting-api/job-board/{token}").get("jobs", [])
    return [
        {
            "source_id": f"ashby:{token}:{j['id']}",
            "company": company,
            "title": j["title"],
            "location": j.get("location", ""),
            "url": j["jobUrl"],
            "raw_text": _strip_html(j.get("descriptionHtml", "")),
        }
        for j in jobs
    ]


FETCHERS = {"greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby}


def fetch_company_jobs(company: dict) -> list:
    return FETCHERS[company["ats"]](company["name"], company["token"])
