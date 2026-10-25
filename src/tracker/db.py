"""
Application Tracker DB
=======================
Single SQLite file (data/tracker.db), source of truth for the dashboard: one
row per scraped job whose status progresses scraped -> tailored -> applied
-> interviewing -> offer/rejected, editable from the dashboard. daily_run.py
only ever inserts new rows and flips scraped -> tailored once a resume
renders; every other status change and all notes come from the dashboard UI.

Also creates a contacts table for the future cold-email list -- schema only
for now, no dashboard UI until that list actually exists.
"""

import os
import sqlite3
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "..", "..", "data", "tracker.db")

STATUSES = ["scraped", "tailored", "not_applicable", "applied", "interviewing", "offer", "rejected"]


def get_conn(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str = DB_PATH):
    conn = get_conn(db_path)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            slug TEXT UNIQUE NOT NULL,
            company TEXT NOT NULL,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            resume_path TEXT,
            status TEXT NOT NULL DEFAULT 'scraped',
            notes TEXT NOT NULL DEFAULT '',
            scraped_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS contacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            company TEXT,
            email TEXT,
            linkedin TEXT,
            status TEXT NOT NULL DEFAULT 'not_contacted',
            notes TEXT NOT NULL DEFAULT ''
        );
    """)

    # Added after initial release -- migrate existing DBs rather than require
    # a fresh one. Backfilled to scraped_at for pre-existing rows since the
    # real status-change date isn't known for those; only an approximation,
    # but better than leaving per-company application-cap checks blind.
    cols = [row["name"] for row in conn.execute("PRAGMA table_info(jobs)")]
    if "status_updated_at" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN status_updated_at TEXT")
        conn.execute("UPDATE jobs SET status_updated_at = scraped_at WHERE status_updated_at IS NULL")

    conn.commit()
    conn.close()


def add_job(job: dict, scraped_at: str, db_path: str = DB_PATH):
    """Insert a newly-scraped job. Ignored if the slug is already tracked --
    scrape.py's own seen_jobs.json dedup should prevent this, this is a
    second guard against inserting the same job twice."""
    conn = get_conn(db_path)
    conn.execute(
        "INSERT OR IGNORE INTO jobs (slug, company, title, url, status, scraped_at) VALUES (?, ?, ?, ?, 'scraped', ?)",
        (job["slug"], job["company"], job["title"], job["url"], scraped_at),
    )
    conn.commit()
    conn.close()


def mark_tailored(slug: str, resume_path: str, db_path: str = DB_PATH):
    """Attach the rendered resume and advance status, but only from
    'scraped' -- doesn't clobber a status the user already changed by hand."""
    conn = get_conn(db_path)
    conn.execute(
        "UPDATE jobs SET resume_path = ?, status = 'tailored' WHERE slug = ? AND status = 'scraped'",
        (resume_path, slug),
    )
    conn.commit()
    conn.close()


def mark_not_applicable(slug: str, reason: str, db_path: str = DB_PATH):
    """Like mark_tailored, but for a JD that turned out to be a hard no
    after parsing (e.g. requires security clearance/citizenship) -- only
    transitions from 'scraped' so it doesn't clobber a status the user
    already changed by hand."""
    conn = get_conn(db_path)
    conn.execute(
        "UPDATE jobs SET status = 'not_applicable', notes = ? WHERE slug = ? AND status = 'scraped'",
        (reason, slug),
    )
    conn.commit()
    conn.close()


def update_job(job_id: int, status: str = None, notes: str = None, db_path: str = DB_PATH):
    """Only stamps status_updated_at on an actual status change -- re-saving
    notes without changing the status dropdown shouldn't refresh an
    "applied" timestamp that per-company application-cap checks rely on."""
    conn = get_conn(db_path)
    if status is not None:
        current = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if current and current["status"] != status:
            conn.execute(
                "UPDATE jobs SET status = ?, status_updated_at = ? WHERE id = ?",
                (status, datetime.now().isoformat(timespec="seconds"), job_id),
            )
        else:
            conn.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, job_id))
    if notes is not None:
        conn.execute("UPDATE jobs SET notes = ? WHERE id = ?", (notes, job_id))
    conn.commit()
    conn.close()


APPLIED_STATUSES = ("applied", "interviewing", "offer", "rejected")


def applied_count_since(company: str, cutoff_iso: str, db_path: str = DB_PATH) -> int:
    """
    Count of this company's jobs that reached an actually-applied status
    (applied/interviewing/offer/rejected -- a rejection still used up one of
    a limited application slot) since cutoff_iso. Used for per-company
    application caps like OpenAI's 5-per-180-days policy -- keyed off
    status_updated_at, not scraped_at, since that's when the status (and
    the real-world application) actually happened.
    """
    conn = get_conn(db_path)
    placeholders = ",".join("?" * len(APPLIED_STATUSES))
    count = conn.execute(
        f"SELECT count(*) FROM jobs WHERE company = ? AND status IN ({placeholders}) AND status_updated_at >= ?",
        (company, *APPLIED_STATUSES, cutoff_iso),
    ).fetchone()[0]
    conn.close()
    return count


def list_jobs(db_path: str = DB_PATH) -> list:
    conn = get_conn(db_path)
    rows = conn.execute("SELECT * FROM jobs ORDER BY scraped_at DESC, id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]
