"""Dashboard rendering for the fit gate -- list_jobs is patched, no DB or
network needed."""

from unittest.mock import patch

import dashboard


def _job(**over):
    row = {
        "id": 1, "slug": "acme_1", "company": "Acme", "title": "SWE", "url": "https://example.com/1",
        "resume_path": None, "status": "scraped", "notes": "", "scraped_at": "2026-10-24T08:00:00",
        "fit_result": None, "fit_score": None, "fit_reason": None,
    }
    row.update(over)
    return row


def _page(jobs, tab="active", contacts=None, costs=None):
    with patch("dashboard.list_jobs", return_value=jobs), patch("dashboard.list_contacts", return_value=contacts or {}), \
            patch("dashboard.job_costs", return_value=costs or {}):
        return dashboard.app.test_client().get(f"/?tab={tab}").get_data(as_text=True)


def _cost(**over):
    cost = {
        "total": 0.0729, "complete": True,
        "stages": [
            {"stage": "parse", "model": "claude-sonnet-5", "calls": 1, "input": 1787, "output": 805,
             "cache_read": 0, "searches": 0, "cost": 0.0116},
            {"stage": "generate", "model": "claude-sonnet-5", "calls": 1, "input": 7023, "output": 2332,
             "cache_read": 0, "searches": 0, "cost": 0.0374},
            {"stage": "outreach", "model": "claude-haiku-5-5", "calls": 1, "input": 30592, "output": 1707,
             "cache_read": 0, "searches": 2, "cost": 0.0239},
        ],
    }
    cost.update(over)
    return cost


def _contact_row(**over):
    row = {
        "id": 1, "name": "Jane Doe", "company": "Acme", "linkedin": "https://www.linkedin.com/in/janedoe",
        "job_slug": "acme_1", "result": "found", "contact_type": "hiring_manager", "title": "Engineering Manager",
        "source_url": "https://www.linkedin.com/in/janedoe", "message": "Hi Jane, hello there", "error": "",
        "created_at": "2026-10-25T09:00:00",
    }
    row.update(over)
    return row


def test_scored_job_shows_gate_badge_with_reason():
    html = _page([_job(fit_result="scored", fit_score=4, fit_reason="Strong backend match")])
    assert "Gate 4/5" in html and "Strong backend match" in html


def test_gate_error_job_is_visibly_flagged():
    html = _page([_job(fit_result="gate_error", fit_reason="API timeout")])
    assert "Not scored: gate error" in html and "API timeout" in html


def test_gate_error_reason_shows_inline_for_phones():
    html = _page([_job(fit_result="gate_error", fit_reason="RuntimeError: API timeout")])
    assert '<span class="score-detail">RuntimeError: API timeout</span>' in html


def test_never_gated_job_has_no_gate_badge():
    html = _page([_job()])
    assert "Gate " not in html and "gate error" not in html


def test_low_fit_job_appears_under_its_own_tab_only():
    job = _job(status="low_fit", fit_result="scored", fit_score=2, fit_reason="Different role family")
    assert "Different role family" in _page([job], tab="low_fit")
    assert "Different role family" not in _page([job], tab="active")
    assert "Low Fit" in _page([job], tab="active")  # the tab itself is listed, with its count


def test_found_contact_shows_name_link_title_and_copyable_message():
    html = _page([_job()], contacts={"acme_1": _contact_row()})
    assert 'href="https://www.linkedin.com/in/janedoe"' in html and "Jane Doe" in html
    assert "Engineering Manager" in html and "hiring manager" in html
    assert '<textarea class="outreach-msg" readonly rows="4">Hi Jane, hello there</textarea>' in html
    assert "Copy" in html and "20/200" in html


def test_not_found_shows_the_search_link_and_placeholder_message():
    row = _contact_row(result="not_found", name="", linkedin="", title="", contact_type="", message="Hi [Name], hello")
    html = _page([_job()], contacts={"acme_1": row})
    assert "No contact confirmed" in html and "search/results/people" in html and "Hi [Name], hello" in html


def test_failed_lookup_shows_the_error():
    row = _contact_row(result="error", name="", linkedin="", title="", contact_type="", message="", error="RuntimeError: boom")
    html = _page([_job()], contacts={"acme_1": row})
    assert "Lookup failed" in html and "RuntimeError: boom" in html


def test_button_says_find_contact_then_find_again():
    assert "Find contact" in _page([_job()]) and "Find again" not in _page([_job()])
    assert "Find again" in _page([_job()], contacts={"acme_1": _contact_row()})


def test_contact_route_runs_the_lookup_and_returns_to_the_row():
    job = _job()
    with patch("dashboard.get_job", return_value=job), patch("dashboard.posting_text", return_value="posting"), \
            patch("dashboard.find_contact") as find:
        resp = dashboard.app.test_client().post("/jobs/acme_1/contact", data={"tab": "active"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("#job-1")
    find.assert_called_once_with(job, "posting")


def test_contact_route_unknown_job_is_404():
    with patch("dashboard.get_job", return_value=None):
        assert dashboard.app.test_client().post("/jobs/missing/contact").status_code == 404


def test_error_row_that_kept_a_contact_still_shows_lookup_failed():
    row = _contact_row(result="error", message="", error="OutreachError: message is 230 characters, limit is 200")
    html = _page([_job()], contacts={"acme_1": row})
    assert "Lookup failed" in html and "Jane Doe" in html and "OutreachError: message is 230" in html


def test_cost_cell_shows_the_total_and_a_breakdown_by_stage():
    html = _page([_job()], costs={"acme_1": _cost()})
    assert '<details class="cost-detail">' in html and "$0.073" in html
    assert "claude-sonnet-5, 1 call, 1,787 in, 805 out" in html
    assert "claude-haiku-5-5, 1 call, 30,592 in, 1,707 out, 2 searches" in html
    assert "$0.0116" in html and "$0.0239" in html and "Total: $0.0729" in html


def test_job_without_cost_data_shows_a_dash_not_zero():
    html = _page([_job()])
    assert '<td data-label="Cost">&mdash;</td>' in html and "<details" not in html


def test_unpriced_stage_says_price_unknown_and_the_total_says_at_least():
    stages = [{"stage": "parse", "model": "claude-future-9", "calls": 1, "input": 10, "output": 5,
               "cache_read": 0, "searches": 0, "cost": None}]
    html = _page([_job()], costs={"acme_1": _cost(total=0.0116, complete=False, stages=stages)})
    assert "price unknown" in html and "at least $0.012" in html


def test_subtitle_shows_the_tabs_total_spend():
    jobs = [_job(), _job(id=2, slug="acme_2")]
    html = _page(jobs, costs={"acme_1": _cost(total=0.5), "acme_2": _cost(total=0.25)})
    assert "2 job(s), $0.75 spent" in html


def test_subtitle_total_says_at_least_when_any_cost_is_incomplete():
    jobs = [_job(), _job(id=2, slug="acme_2")]
    html = _page(jobs, costs={"acme_1": _cost(total=0.5), "acme_2": _cost(total=0.25, complete=False)})
    assert "2 job(s), at least $0.75 spent" in html


def test_subtitle_has_no_total_when_no_job_has_cost_data():
    assert "1 job(s)</p>" in _page([_job()])


def test_job_with_only_unpriced_models_says_price_unknown_not_zero():
    stages = [{"stage": "parse", "model": "claude-future-9", "calls": 1, "input": 10, "output": 5,
               "cache_read": 0, "searches": 0, "cost": None}]
    html = _page([_job()], costs={"acme_1": _cost(total=0.0, complete=False, stages=stages)})
    assert "<summary>price unknown</summary>" in html and "Total: price unknown" in html
    assert "at least $0.000" not in html and "1 job(s), cost unknown</p>" in html
