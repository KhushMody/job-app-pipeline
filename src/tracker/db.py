"""
Application Tracker DB
=======================
Single SQLite file (data/tracker.db), source of truth for the dashboard: one
row per scraped job whose status progresses scraped -> tailored -> applied
-> interviewing -> offer/rejected, editable from the dashboard. daily_run.py
only ever inserts new rows and flips scraped -> tailored once a resume
renders; every other status change and all notes come from the dashboard UI.

Also holds a contacts table: one outreach lookup per job (src/outreach/), shown
in the dashboard's Outreach column.
"""

import os
import sqlite3
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "..", "..", "data", "tracker.db")

STATUSES = ["scraped", "tailored", "not_applicable", "low_fit", "applied", "interviewing", "offer", "rejected"]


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
        CREATE TABLE IF NOT EXISTS llm_usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            slug TEXT,
            stage TEXT NOT NULL,
            model TEXT NOT NULL,
            input_tokens INTEGER NOT NULL,
            output_tokens INTEGER NOT NULL,
            cache_read_tokens INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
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

    # Fit-gate columns: fit_result is 'scored' or 'gate_error' (NULL = never
    # gated: manual add or a row from before the gate existed), so a job the
    # gate failed on and let through stays distinguishable from a scored one.
    for col_def in ("fit_result TEXT", "fit_score INTEGER", "fit_reason TEXT"):
        if col_def.split()[0] not in cols:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {col_def}")

    # Outreach: one contacts row per job lookup, and a search counter so web
    # search charges are measured alongside tokens.
    contact_cols = [row["name"] for row in conn.execute("PRAGMA table_info(contacts)")]
    for col_def in ("job_slug TEXT", "result TEXT", "contact_type TEXT", "title TEXT",
                    "source_url TEXT", "message TEXT", "error TEXT", "created_at TEXT"):
        if col_def.split()[0] not in contact_cols:
            conn.execute(f"ALTER TABLE contacts ADD COLUMN {col_def}")
    usage_cols = [row["name"] for row in conn.execute("PRAGMA table_info(llm_usage)")]
    if "web_searches" not in usage_cols:
        conn.execute("ALTER TABLE llm_usage ADD COLUMN web_searches INTEGER NOT NULL DEFAULT 0")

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


def set_fit(slug: str, fit_result: str, fit_score, fit_reason: str, db_path: str = DB_PATH):
    """Record the gate outcome: ('scored', 1-5, reason) or ('gate_error',
    None, error message). Doesn't touch status -- mark_low_fit does that."""
    conn = get_conn(db_path)
    conn.execute(
        "UPDATE jobs SET fit_result = ?, fit_score = ?, fit_reason = ? WHERE slug = ?",
        (fit_result, fit_score, fit_reason, slug),
    )
    conn.commit()
    conn.close()


def mark_low_fit(slug: str, db_path: str = DB_PATH):
    """Like mark_not_applicable: only transitions from 'scraped' so it never
    clobbers a status the user already changed by hand."""
    conn = get_conn(db_path)
    conn.execute("UPDATE jobs SET status = 'low_fit' WHERE slug = ? AND status = 'scraped'", (slug,))
    conn.commit()
    conn.close()


def get_job(slug: str, db_path: str = DB_PATH):
    conn = get_conn(db_path)
    row = conn.execute("SELECT * FROM jobs WHERE slug = ?", (slug,)).fetchone()
    conn.close()
    return dict(row) if row else None


def save_contact(slug: str, company: str, out: dict, db_path: str = DB_PATH):
    """One outreach row per job: a new lookup replaces the previous one.
    `out` carries result, name, title, contact_type, linkedin, source_url,
    message, error (see src/outreach/outreach.py)."""
    conn = get_conn(db_path)
    conn.execute("DELETE FROM contacts WHERE job_slug = ?", (slug,))
    conn.execute(
        "INSERT INTO contacts (name, company, linkedin, job_slug, result, contact_type, title, "
        "source_url, message, error, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (out["name"], company, out["linkedin"], slug, out["result"], out["contact_type"], out["title"],
         out["source_url"], out["message"], out["error"], datetime.now().isoformat(timespec="seconds")),
    )
    conn.commit()
    conn.close()


def list_contacts(db_path: str = DB_PATH) -> dict:
    """Outreach rows keyed by job slug (rows not tied to a job are skipped)."""
    conn = get_conn(db_path)
    rows = conn.execute("SELECT * FROM contacts WHERE job_slug IS NOT NULL").fetchall()
    conn.close()
    return {r["job_slug"]: dict(r) for r in rows}


def log_usage(slug, stage: str, model: str, input_tokens: int, output_tokens: int,
              cache_read_tokens: int = 0, db_path: str = DB_PATH, web_searches: int = 0):
    """Append one model call's token counts to llm_usage. Swallows DB errors
    on purpose: cost logging must never break the pipeline (main.py can run
    before init_db has created the table)."""
    conn = None
    try:
        conn = get_conn(db_path)
        conn.execute(
            "INSERT INTO llm_usage (slug, stage, model, input_tokens, output_tokens, cache_read_tokens, "
            "web_searches, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (slug, stage, model, input_tokens, output_tokens, cache_read_tokens, web_searches,
             datetime.now().isoformat(timespec="seconds")),
        )
        conn.commit()
    except sqlite3.Error as e:
        print(f"  [usage log skipped: {e}]")
    finally:
        if conn:
            conn.close()


def log_response_usage(slug, stage: str, model: str, response, db_path: str = DB_PATH):
    """log_usage from an Anthropic response object. No slug means a one-off
    call (e.g. calibration) that shouldn't be logged."""
    if not slug:
        return
    u = response.usage
    searches = getattr(getattr(u, "server_tool_use", None), "web_search_requests", 0) or 0
    log_usage(slug, stage, model, u.input_tokens, u.output_tokens,
              getattr(u, "cache_read_input_tokens", 0) or 0, db_path, web_searches=searches)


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
