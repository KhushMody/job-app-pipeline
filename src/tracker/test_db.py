"""Self-checks for the fit-gate additions to the tracker DB -- each test uses
its own temp SQLite file, never data/tracker.db."""

from src.tracker import db

JOB = {"slug": "acme_swe_1", "company": "Acme", "title": "Software Engineer", "url": "https://example.com/1"}


def _fresh(tmp_path, name: str = "t.db") -> str:
    path = str(tmp_path / name)
    db.init_db(path)
    db.add_job(JOB, "2026-10-24T08:00:00", path)
    return path


def _row(path: str) -> dict:
    conn = db.get_conn(path)
    row = dict(conn.execute("SELECT * FROM jobs WHERE slug = ?", (JOB["slug"],)).fetchone())
    conn.close()
    return row


def test_init_db_migrates_old_db_once(tmp_path):
    import sqlite3

    path = str(tmp_path / "old.db")
    raw = sqlite3.connect(path)
    raw.execute(
        "CREATE TABLE jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT UNIQUE NOT NULL, "
        "company TEXT NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL, resume_path TEXT, "
        "status TEXT NOT NULL DEFAULT 'scraped', notes TEXT NOT NULL DEFAULT '', scraped_at TEXT NOT NULL)"
    )
    raw.execute(
        "INSERT INTO jobs (slug, company, title, url, scraped_at) VALUES (?, ?, ?, ?, ?)",
        (JOB["slug"], JOB["company"], JOB["title"], JOB["url"], "2026-10-01T08:00:00"),
    )
    raw.commit()
    raw.close()

    db.init_db(path)
    db.init_db(path)  # second run must not raise "duplicate column"
    conn = db.get_conn(path)
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(jobs)")]
    conn.close()
    for col in ("fit_result", "fit_score", "fit_reason"):
        assert cols.count(col) == 1
    row = _row(path)
    assert row["slug"] == JOB["slug"] and row["fit_result"] is None and row["fit_score"] is None and row["fit_reason"] is None


def test_new_job_has_no_fit_data(tmp_path):
    row = _row(_fresh(tmp_path))
    assert row["fit_result"] is None and row["fit_score"] is None


def test_set_fit_scored_and_gate_error(tmp_path):
    path = _fresh(tmp_path)
    db.set_fit(JOB["slug"], "scored", 4, "Strong backend match", path)
    row = _row(path)
    assert (row["fit_result"], row["fit_score"], row["fit_reason"]) == ("scored", 4, "Strong backend match")

    db.set_fit(JOB["slug"], "gate_error", None, "API timeout", path)
    row = _row(path)
    assert (row["fit_result"], row["fit_score"], row["fit_reason"]) == ("gate_error", None, "API timeout")


def test_mark_low_fit_moves_scraped_only(tmp_path):
    path = _fresh(tmp_path)
    db.mark_low_fit(JOB["slug"], path)
    assert _row(path)["status"] == "low_fit"

    # A status the user already set by hand must survive.
    path2 = _fresh(tmp_path, "t2.db")
    conn = db.get_conn(path2)
    conn.execute("UPDATE jobs SET status = 'applied'")
    conn.commit()
    conn.close()
    db.mark_low_fit(JOB["slug"], path2)
    assert _row(path2)["status"] == "applied"


def test_low_fit_is_a_known_status():
    assert "low_fit" in db.STATUSES


def test_log_usage_writes_row(tmp_path):
    path = _fresh(tmp_path)
    db.log_usage("acme_swe_1", "fit_gate", "claude-haiku-5-5", 5000, 300, 1900, path)
    conn = db.get_conn(path)
    row = dict(conn.execute("SELECT * FROM llm_usage").fetchone())
    conn.close()
    assert (row["slug"], row["stage"], row["input_tokens"], row["cache_read_tokens"]) == ("acme_swe_1", "fit_gate", 5000, 1900)


def test_log_usage_never_raises_when_table_missing(tmp_path):
    # Usage logging must never break the pipeline (e.g. main.py run before init_db).
    db.log_usage("x", "parse", "m", 1, 1, 0, str(tmp_path / "empty.db"))


def test_log_usage_never_raises_when_dir_missing(tmp_path):
    db.log_usage("x", "parse", "m", 1, 1, 0, str(tmp_path / "missing_dir" / "x.db"))


def test_log_response_usage_skips_without_slug_and_reads_cache_field(tmp_path):
    from types import SimpleNamespace

    path = _fresh(tmp_path)
    response = SimpleNamespace(usage=SimpleNamespace(input_tokens=10, output_tokens=2, cache_read_input_tokens=None))
    db.log_response_usage(None, "parse", "m", response, path)  # no slug: nothing written
    db.log_response_usage("acme_swe_1", "parse", "m", response, path)
    conn = db.get_conn(path)
    rows = [dict(r) for r in conn.execute("SELECT * FROM llm_usage")]
    conn.close()
    assert len(rows) == 1 and rows[0]["cache_read_tokens"] == 0
