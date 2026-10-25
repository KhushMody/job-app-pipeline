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


OUT = {
    "result": "found", "name": "Jane Doe", "title": "Engineering Manager", "contact_type": "hiring_manager",
    "linkedin": "https://www.linkedin.com/in/janedoe", "source_url": "https://www.linkedin.com/in/janedoe",
    "message": "Hi Jane, hello", "error": "",
}


def test_init_db_adds_outreach_columns_and_runs_twice(tmp_path):
    path = _fresh(tmp_path)
    db.init_db(path)  # a second run must not fail
    conn = db.get_conn(path)
    contact_cols = {r["name"] for r in conn.execute("PRAGMA table_info(contacts)")}
    usage_cols = {r["name"] for r in conn.execute("PRAGMA table_info(llm_usage)")}
    conn.close()
    assert {"job_slug", "result", "contact_type", "title", "source_url", "message", "error", "created_at"} <= contact_cols
    assert "web_searches" in usage_cols


def test_save_contact_replaces_the_previous_lookup(tmp_path):
    path = _fresh(tmp_path)
    db.save_contact("acme_swe_1", "Acme", OUT, path)
    db.save_contact("acme_swe_1", "Acme", {**OUT, "result": "not_found", "name": "", "message": "Hi [Name], hello"}, path)
    rows = db.list_contacts(path)
    assert list(rows) == ["acme_swe_1"]
    assert rows["acme_swe_1"]["result"] == "not_found"
    conn = db.get_conn(path)
    assert conn.execute("SELECT count(*) FROM contacts").fetchone()[0] == 1
    conn.close()


def test_list_contacts_ignores_rows_that_are_not_tied_to_a_job(tmp_path):
    path = _fresh(tmp_path)
    conn = db.get_conn(path)
    conn.execute("INSERT INTO contacts (name) VALUES ('Old Row')")
    conn.commit()
    conn.close()
    assert db.list_contacts(path) == {}


def test_get_job(tmp_path):
    path = _fresh(tmp_path)
    assert db.get_job("acme_swe_1", path)["company"] == "Acme"
    assert db.get_job("missing", path) is None


def _usage_response(**server_tool_use):
    from types import SimpleNamespace

    usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0)
    if server_tool_use:
        usage.server_tool_use = SimpleNamespace(**server_tool_use)
    return SimpleNamespace(usage=usage)


def test_log_response_usage_records_web_searches(tmp_path):
    path = _fresh(tmp_path)
    db.log_response_usage("acme_swe_1", "outreach", "m", _usage_response(web_search_requests=2), path)
    conn = db.get_conn(path)
    assert conn.execute("SELECT web_searches FROM llm_usage").fetchone()["web_searches"] == 2
    conn.close()


def test_log_response_usage_without_search_info_logs_zero(tmp_path):
    path = _fresh(tmp_path)
    db.log_response_usage("acme_swe_1", "fit_gate", "m", _usage_response(), path)
    conn = db.get_conn(path)
    assert conn.execute("SELECT web_searches FROM llm_usage").fetchone()["web_searches"] == 0
    conn.close()
