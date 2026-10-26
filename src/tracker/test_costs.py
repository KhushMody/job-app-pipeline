"""Self-checks for per-job cost: temp SQLite files and synthetic usage rows,
no network and never data/tracker.db."""

import pytest

from src.tracker import db
from src.tracker.costs import PRICES, format_usd, job_costs, stage_cost


def _path(tmp_path) -> str:
    path = str(tmp_path / "t.db")
    db.init_db(path)
    return path


def test_stage_cost_formula():
    assert stage_cost("claude-sonnet-5", 1_000_000, 100_000, 0, 0) == pytest.approx(3.0)
    assert stage_cost("claude-haiku-5-5", 30_592, 1_707, 0, 2) == pytest.approx(0.0239127)
    assert stage_cost("claude-haiku-5-5", 0, 0, 1_000_000, 0) == pytest.approx(0.01)
    assert stage_cost("claude-future-9", 1, 1, 1, 1) is None


def test_job_costs_sums_calls_and_groups_by_stage_and_model(tmp_path):
    path = _path(tmp_path)
    db.log_usage("a_1", "parse", "claude-sonnet-5", 1_000_000, 0, db_path=path)
    db.log_usage("a_1", "parse", "claude-sonnet-5", 500_000, 0, db_path=path)
    db.log_usage("a_1", "fit_gate", "claude-haiku-5-5", 1_000_000, 0, cache_read_tokens=1_000_000, db_path=path)
    db.log_usage("b_2", "parse", "claude-sonnet-5", 100_000, 0, db_path=path)
    costs = job_costs(path)

    a = costs["a_1"]
    assert [s["stage"] for s in a["stages"]] == ["fit_gate", "parse"]
    parse = a["stages"][1]
    assert parse["calls"] == 2 and parse["input"] == 1_500_000 and parse["cost"] == pytest.approx(3.0)
    assert a["stages"][0]["cost"] == pytest.approx(0.11)
    assert a["total"] == pytest.approx(3.11) and a["complete"] is True
    assert costs["b_2"]["total"] == pytest.approx(0.2)


def test_searches_are_priced_and_reported(tmp_path):
    path = _path(tmp_path)
    db.log_usage("a_1", "outreach", "claude-haiku-5-5", 0, 0, db_path=path, web_searches=2)
    stage = job_costs(path)["a_1"]["stages"][0]
    assert stage["searches"] == 2 and stage["cost"] == pytest.approx(0.02)


def test_stage_order_is_fixed_and_unknown_stages_follow_alphabetically(tmp_path):
    path = _path(tmp_path)
    for stage in ("outreach", "zzz", "generate", "fit_gate", "aaa", "parse", "outreach_shorten"):
        db.log_usage("a_1", stage, "claude-haiku-5-5", 1, 1, db_path=path)
    assert [s["stage"] for s in job_costs(path)["a_1"]["stages"]] == [
        "fit_gate", "parse", "generate", "outreach", "outreach_shorten", "aaa", "zzz",
    ]


def test_unknown_model_is_flagged_and_left_out_of_the_total(tmp_path):
    path = _path(tmp_path)
    db.log_usage("a_1", "parse", "claude-sonnet-5", 1_000_000, 0, db_path=path)
    db.log_usage("a_1", "generate", "claude-future-9", 1_000_000, 0, db_path=path)
    job = job_costs(path)["a_1"]
    assert job["complete"] is False and job["total"] == pytest.approx(2.0)
    assert [s["cost"] for s in job["stages"]] == [pytest.approx(2.0), None]


def test_jobs_without_rows_are_absent_and_rows_without_a_slug_are_ignored(tmp_path):
    path = _path(tmp_path)
    db.log_usage(None, "calibration", "claude-haiku-5-5", 1, 1, db_path=path)
    db.log_usage("a_1", "parse", "claude-sonnet-5", 1, 1, db_path=path)
    assert list(job_costs(path)) == ["a_1"]


def test_missing_table_gives_an_empty_result(tmp_path):
    assert job_costs(str(tmp_path / "empty.db")) == {}


def test_format_usd():
    assert format_usd(0.0512) == "$0.051"
    assert format_usd(0) == "$0.000"
    assert format_usd(0.0001) == "<$0.001"
    assert format_usd(0.0239127, 4) == "$0.0239"
    assert format_usd(0.00005, 4) == "<$0.0001"
    assert format_usd(1.2345, 2) == "$1.23"
    assert format_usd(None) == "?"


def test_every_model_in_use_has_a_price():
    from src.fit_gate import gate
    from src.generation import generator
    from src.jd_parser import parser
    from src.outreach import outreach

    for module in (parser, generator, gate, outreach):
        assert module.MODEL in PRICES, f"{module.__name__}.MODEL has no entry in PRICES"
