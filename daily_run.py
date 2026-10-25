"""
Daily entry point: scrape new job postings (data/target_companies.json,
capped/deduped per scrape.py), record each as a 'scraped' row in
data/tracker.db, score each with the fit gate (skipping poor fits), then run
the full tailoring pipeline (parse -> generate -> auto-review -> render) for
the rest, attaching the resume and flipping the row to 'tailored' as it
finishes.

Meant to be run once a day, e.g. via crontab:
    0 8 * * * cd /path/to/job-app-pipeline && ./.venv/bin/python daily_run.py >> data/daily_run.log 2>&1
"""

from datetime import datetime

from main import NotApplicableError, run_pipeline
from src.fit_gate.gate import run_gate
from src.scraper.scrape import scrape_new_jobs
from src.tracker.db import add_job, init_db, mark_not_applicable, mark_tailored

if __name__ == "__main__":
    init_db()

    new_jobs = scrape_new_jobs()
    if not new_jobs:
        print("No new matching jobs found today.")

    scraped_at = datetime.now().isoformat(timespec="seconds")
    for job in new_jobs:
        add_job(job, scraped_at)

    gate_tally = {"passed": 0, "low_fit": 0, "gate_error": 0}
    for job in new_jobs:
        print(f"\n=== {job['company']} - {job['title']} ===")
        try:
            with open(job["path"]) as f:
                outcome = run_gate(job["slug"], f.read())
        except Exception as e:
            print(f"  [GATE ERROR, continuing: {type(e).__name__}: {e}]")
            outcome = "gate_error"
        gate_tally[outcome] += 1
        if outcome == "low_fit":
            continue

        # A gate_error job still runs: an outage must not silently drop postings.
        try:
            resume_path = run_pipeline(job["path"], job["slug"])
            mark_tailored(job["slug"], resume_path)
            print(f"Resume written to {resume_path}")
        except NotApplicableError as e:
            mark_not_applicable(job["slug"], str(e))
            print(f"  [NOT APPLICABLE: {e}]")
        except Exception as e:
            print(f"  [FAILED: {e}]")

    if new_jobs:
        scored = gate_tally["passed"] + gate_tally["low_fit"]
        print(f"\nGate: {scored} scored ({gate_tally['passed']} passed, {gate_tally['low_fit']} low_fit), "
              f"{gate_tally['gate_error']} gate error")
