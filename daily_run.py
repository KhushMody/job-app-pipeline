"""
Daily entry point: scrape new job postings (data/target_companies.json,
capped/deduped per scrape.py), record each as a 'scraped' row in
data/tracker.db, then run the full tailoring pipeline (parse -> generate ->
auto-review -> render) for each one, attaching the resume and flipping its
row to 'tailored' as it finishes.

Meant to be run once a day, e.g. via crontab:
    0 8 * * * cd /path/to/job-app-pipeline && ./.venv/bin/python daily_run.py >> data/daily_run.log 2>&1
"""

from datetime import datetime

from main import NotApplicableError, run_pipeline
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

    for job in new_jobs:
        print(f"\n=== {job['company']} - {job['title']} ===")
        try:
            resume_path = run_pipeline(job["path"], job["slug"])
            mark_tailored(job["slug"], resume_path)
            print(f"Resume written to {resume_path}")
        except NotApplicableError as e:
            mark_not_applicable(job["slug"], str(e))
            print(f"  [NOT APPLICABLE: {e}]")
        except Exception as e:
            print(f"  [FAILED: {e}]")
