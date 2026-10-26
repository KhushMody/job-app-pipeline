"""
Dashboard
=========
Local Flask app over data/tracker.db: every scraped job with its status
(scraped -> tailored -> applied -> interviewing -> offer/rejected), a link to
the original posting, a download link for its tailored resume once one
exists, and free-text notes. This UI is the only place status/notes change;
daily_run.py only ever inserts new rows and flips scraped -> tailored.

Also serves a per-job requirement-coverage page: which required/preferred
skills from the parsed JD are actually addressed by a bullet on the final
(reviewed) resume, vs. left uncovered -- reads data straight from
data/generated_bullets/ and data/reviewed/, no separate storage.

Also has a "paste a job URL" form (a company's own careers-page link, not
LinkedIn -- LinkedIn blocks a direct unauthenticated fetch, confirmed
separately; most company career sites aren't gated anywhere near that
aggressively) that runs the whole parse -> generate -> review -> render
pipeline synchronously and drops the result straight into the tracker.
Meant for pasting a single link you found browsing on your phone, not bulk
scraping.

Run with: python dashboard.py, then open http://127.0.0.1:5000
"""

import datetime
import json
import os
import re
import traceback

from flask import Flask, abort, redirect, render_template, request, send_from_directory, url_for

from main import NotApplicableError, run_pipeline
from src.scraper.url_client import fetch_job_page, slugify_url
from src.outreach.outreach import find_contact, posting_text, search_url
from src.tracker.costs import format_usd, job_costs
from src.tracker.db import (
    STATUSES, add_job, get_job, init_db, list_contacts, list_jobs, mark_not_applicable, mark_tailored, update_job,
)

HERE = os.path.dirname(os.path.abspath(__file__))
RAW_JD_DIR = os.path.join(HERE, "data", "raw_jds")
RESUMES_DIR = os.path.join(HERE, "data", "resumes_generated")
GENERATED_DIR = os.path.join(HERE, "data", "generated_bullets")
REVIEWED_DIR = os.path.join(HERE, "data", "reviewed")
PARSED_DIR = os.path.join(HERE, "data", "parsed_jds")

# ponytail: a simple cap, not a relevance ranker -- required skills (the
# company's own stated bar) always show in full; preferred skills fill
# whatever's left and are the first thing trimmed if a JD lists enough of
# them to make the page more noise than signal.
MAX_COVERAGE_ROWS = 20

# Which statuses show up under each dashboard tab -- keeps "applied onward"
# out of the working view once you've actually applied, and gives
# not-a-real-fit jobs (e.g. a scraped posting that turns out to require a
# PhD) somewhere to go besides cluttering the active list or getting deleted.
# low_fit holds jobs the fit gate skipped, kept visible so a wrong skip is reviewable.
TABS = {
    "active": ["scraped", "tailored"],
    "applied": ["applied", "interviewing", "offer", "rejected"],
    "not_applicable": ["not_applicable"],
    "low_fit": ["low_fit"],
}
DEFAULT_TAB = "active"

app = Flask(__name__)
app.jinja_env.filters["usd"] = format_usd


def _coverage_rows(slug: str):
    """
    Every requirement for `slug` with which (post-review) bullets address it,
    unsorted and untrimmed -- shared by the coverage page (which sorts/caps
    for display) and the dashboard's coverage score (which just counts).
    Returns None if this slug was never run through generation.
    """
    generated_path = os.path.join(GENERATED_DIR, f"{slug}.json")
    if not os.path.exists(generated_path):
        return None

    with open(generated_path) as f:
        generated = json.load(f)

    reviewed_path = os.path.join(REVIEWED_DIR, f"{slug}.json")
    approved_ids = None  # None = no review run yet, don't filter
    if os.path.exists(reviewed_path):
        with open(reviewed_path) as f:
            approved_ids = {b["id"] for b in json.load(f)}

    required_skills = set()
    parsed_path = os.path.join(PARSED_DIR, f"{slug}.json")
    if os.path.exists(parsed_path):
        with open(parsed_path) as f:
            required_skills = set(json.load(f).get("required_skills", []))

    text_by_id = {b["id"]: b["tailored_text"] for b in generated["bullets"]}

    rows = []
    for rc in generated.get("requirement_coverage", []):
        covered_ids = rc.get("covered_by", [])
        if approved_ids is not None:
            covered_ids = [i for i in covered_ids if i in approved_ids]
        rows.append({
            "requirement": rc["requirement"],
            "bullets": [text_by_id[i] for i in covered_ids if i in text_by_id],
            "is_required": rc["requirement"] in required_skills,
        })
    return rows


# Eligibility statements (degree, age, work authorization, clearance) get
# parsed into required_skills alongside actual technical requirements, but
# no bullet can ever "cover" them -- scoring them as 0% coverage isn't a
# skills gap, it's a category error. Excluded from the score only, not from
# the coverage page listing, which still shows them for transparency.
ELIGIBILITY_RE = re.compile(
    r"degree|years? of age|authorized to work|work authorization|citizenship|"
    r"security clearance|legally (?:able|eligible)|sponsorship|visa",
    re.IGNORECASE,
)


def _coverage_score(rows: list) -> dict:
    """
    Required-skill coverage is the headline score -- those are the company's
    own stated bar, so how many of THOSE a bullet actually addresses is a
    much sharper fit signal than blending in preferred (nice-to-have) skills.
    Preferred coverage is kept alongside as a secondary number, not merged
    into one blended score that would hide which kind of gap you have.
    """
    scoreable = [r for r in rows if not ELIGIBILITY_RE.search(r["requirement"])]
    required = [r for r in scoreable if r["is_required"]]
    preferred = [r for r in scoreable if not r["is_required"]]

    def pct(group):
        return round(100 * sum(1 for r in group if r["bullets"]) / len(group)) if group else None

    return {
        "required_pct": pct(required),
        "required_covered": sum(1 for r in required if r["bullets"]),
        "required_total": len(required),
        "preferred_pct": pct(preferred),
    }


@app.route("/")
def index():
    tab = request.args.get("tab", DEFAULT_TAB)
    if tab not in TABS:
        tab = DEFAULT_TAB

    all_jobs = list_jobs()
    contacts = list_contacts()
    costs = job_costs()
    # list_jobs() orders by scraped_at DESC, so one daily_run (or one
    # paste-a-link add) is a contiguous block sharing the same scraped_at --
    # toggling a color each time it changes marks run boundaries with just 2
    # colors instead of a distinct one per run.
    prev_scraped_at, parity = None, 0
    for job in all_jobs:
        if job["scraped_at"] != prev_scraped_at:
            if prev_scraped_at is not None:
                parity ^= 1
            prev_scraped_at = job["scraped_at"]
        job["run_parity"] = parity

        job["resume_filename"] = os.path.basename(job["resume_path"]) if job["resume_path"] else None
        rows = _coverage_rows(job["slug"])
        job["has_coverage"] = rows is not None
        job["coverage"] = _coverage_score(rows) if rows is not None else None
        contact = contacts.get(job["slug"])
        job["contact"] = {**contact, "search_url": search_url(job["company"])} if contact else None
        job["cost"] = costs.get(job["slug"])

    counts = {name: sum(1 for j in all_jobs if j["status"] in statuses) for name, statuses in TABS.items()}
    jobs = [j for j in all_jobs if j["status"] in TABS[tab]]
    # Jobs with no usage rows add nothing: unknown is not free.
    costed = [j["cost"] for j in jobs if j["cost"]]
    tab_cost = sum(c["total"] for c in costed) if costed else None
    tab_cost_complete = all(c["complete"] for c in costed)

    return render_template(
        "index.html", tab_cost=tab_cost, tab_cost_complete=tab_cost_complete, jobs=jobs, statuses=STATUSES, tabs=TABS, current_tab=tab, counts=counts,
        add_job_error=request.args.get("add_job_error"),
    )


@app.route("/jobs/add", methods=["POST"])
def add_job_from_url():
    """
    Paste-a-link entry point: fetch a company careers-page job posting with
    a plain GET (not LinkedIn -- that needs a different approach entirely,
    not handled here), then run it through the same
    parse -> generate -> review -> render pipeline as the daily scraper.
    Runs synchronously -- fine for one link at a time from a phone, not
    meant for bulk use. Any failure (unreachable URL, dead posting,
    generation error) redirects back with a message instead of a bare stack
    trace, since this is meant to be usable from a phone browser.

    Company/title aren't known until after the JD parser (an LLM call
    inside run_pipeline) extracts them, so the slug is derived from the URL
    itself rather than from job fields the way the ATS/Simplify scrapers do
    it -- and the tracker row is added only after parsing, reading company/
    title back out of the parsed JD it just wrote.
    """
    url = request.form.get("url", "").strip()
    if not url:
        return redirect(url_for("index"))

    slug = slugify_url(url)
    try:
        raw_text = fetch_job_page(url)

        os.makedirs(RAW_JD_DIR, exist_ok=True)
        raw_path = os.path.join(RAW_JD_DIR, f"{slug}.txt")
        with open(raw_path, "w") as f:
            f.write(f"{url}\n\n{raw_text}")

        resume_path = run_pipeline(raw_path, slug)
        finalize = lambda: mark_tailored(slug, resume_path)
    except NotApplicableError as e:
        reason = str(e)
        finalize = lambda: mark_not_applicable(slug, reason)
    except Exception as e:
        traceback.print_exc()
        return redirect(url_for("index", add_job_error=str(e)))

    with open(os.path.join(PARSED_DIR, f"{slug}.json")) as f:
        parsed = json.load(f)
    add_job(
        {"slug": slug, "company": parsed.get("company") or "Unknown",
         "title": parsed.get("role_title") or "Unknown", "url": url},
        datetime.datetime.now().isoformat(timespec="seconds"),
    )
    finalize()

    return redirect(url_for("index"))


@app.route("/jobs/<slug>/coverage")
def coverage(slug):
    rows = _coverage_rows(slug)
    if rows is None:
        abort(404)

    with open(os.path.join(GENERATED_DIR, f"{slug}.json")) as f:
        generated = json.load(f)

    # Required rows always shown in full; preferred rows fill the remaining
    # slots and are trimmed first if the combined list runs long -- a stable
    # sort keeps each group in its original JD order.
    rows.sort(key=lambda r: not r["is_required"])
    omitted_count = max(0, len(rows) - MAX_COVERAGE_ROWS)
    rows = rows[:MAX_COVERAGE_ROWS]

    return render_template(
        "coverage.html", slug=slug, rows=rows, omitted_count=omitted_count,
        uncovered_requirements=generated.get("uncovered_requirements", []),
    )


@app.route("/jobs/<slug>/contact", methods=["POST"])
def contact_lookup(slug):
    """One synchronous outreach lookup (a few seconds, one Haiku call plus up
    to 3 searches). find_contact saves its own outcome, errors included, so
    this just returns to the row."""
    job = get_job(slug)
    if job is None:
        abort(404)
    find_contact(job, posting_text(job))
    return redirect(url_for("index", tab=request.form.get("tab", DEFAULT_TAB), _anchor=f"job-{job['id']}"))


@app.route("/jobs/<int:job_id>/update", methods=["POST"])
def update(job_id):
    update_job(job_id, status=request.form.get("status"), notes=request.form.get("notes", ""))
    return redirect(url_for("index", tab=request.form.get("tab", DEFAULT_TAB)))


@app.route("/resumes/<path:filename>")
def resume(filename):
    return send_from_directory(RESUMES_DIR, filename)


if __name__ == "__main__":
    init_db()
    # threaded=True so a slow /jobs/add pipeline run (LLM calls + rendering,
    # tens of seconds) doesn't block other requests (status updates, resume
    # downloads) in the meantime.
    app.run(debug=True, threaded=True)
