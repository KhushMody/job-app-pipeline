"""
Generic Job URL Client
=======================
Fetches a job posting directly from a company's own careers page (not an
ATS API, not LinkedIn) -- a plain unauthenticated GET plus HTML stripping,
the same approach already used for SimplifyJobs listings in
simplify_client.py. Works for most company career sites -- confirmed
manually against Meta, ServiceNow, and Stripe's careers pages -- since they
aren't bot-gated anywhere near as aggressively as LinkedIn is (LinkedIn
specifically returns an unrelated bait page instead of erroring, confirmed
separately; that's why LinkedIn needs a different approach entirely, not
handled here).

No structured company/title/location extraction happens here -- the
downstream JD parser (src/jd_parser/parser.py) already extracts those via
an LLM call from raw text, so this module only needs to produce a
reasonably clean text blob and a stable filename slug derived from the URL
itself (company/title aren't known yet at fetch time).
"""

import hashlib
import html
import re
from urllib.parse import urlparse

from src.scraper.ats_clients import _get_text, _strip_html

# Labels that don't help identify the posting -- common subdomain/TLD noise.
_DROP_LABELS = {"www", "careers", "jobs", "job", "career", "boards", "com", "io", "co", "org"}

# A real JD is always much longer than this. Many ATS job pages (Workday,
# Ashby, etc.) are client-rendered SPAs -- the body a plain GET sees is an
# empty shell, with the actual description only present after JS runs.
MIN_CONTENT_CHARS = 200

# SPA job boards (Ashby confirmed) still embed the full JD text in this SEO
# meta tag even though the visible body is empty -- recovered as a fallback
# before giving up on a too-short body.
_META_DESC_RE = re.compile(r'<meta\s+name=["\']description["\']\s+content=["\'](.*?)["\']\s*/?>', re.IGNORECASE | re.DOTALL)


def slugify_url(url: str) -> str:
    """
    Deterministic, readable-ish filename slug from a URL alone -- domain
    name plus sanitized path, with a short hash of the full URL appended so
    two postings that happen to share a path prefix never collide.
    """
    parsed = urlparse(url)
    domain_parts = [p for p in parsed.netloc.lower().split(".") if p not in _DROP_LABELS]
    domain = domain_parts[0] if domain_parts else "job"

    path_slug = re.sub(r"[^a-z0-9]+", "_", parsed.path.lower()).strip("_")
    tail = hashlib.sha1(url.encode()).hexdigest()[:8]

    base = re.sub(r"_+", "_", f"{domain}_{path_slug}").strip("_")[:80]
    return f"{base}_{tail}"


def fetch_job_page(url: str) -> str:
    """
    Plain GET + HTML stripping for a single job posting URL, falling back to
    the SEO meta description if the rendered body is empty (see
    _META_DESC_RE). Raises whatever urllib raises on a hard failure (timeout,
    404, etc.), plus ValueError if neither source has real description text
    (see MIN_CONTENT_CHARS) -- callers should catch and surface either as the
    add-job error message.
    """
    raw = _get_text(url)
    text = _strip_html(raw)
    if len(text) < MIN_CONTENT_CHARS:
        m = _META_DESC_RE.search(raw)
        if m:
            text = html.unescape(m.group(1))
    if len(text) < MIN_CONTENT_CHARS:
        raise ValueError(
            "This page returned almost no text -- it's likely rendered by "
            "JavaScript (common for Workday postings), so a plain fetch can't "
            "see the job description. Open the posting, copy the description "
            "text, and run it through the pipeline manually instead."
        )
    return text


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        print("Usage: python url_client.py <job_posting_url>")
        sys.exit(1)

    text = fetch_job_page(sys.argv[1])
    print(f"slug: {slugify_url(sys.argv[1])}")
    print(f"{len(text)} chars fetched")
    print(text[:500])
