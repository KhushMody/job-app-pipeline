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


def _page(jobs, tab="active"):
    with patch("dashboard.list_jobs", return_value=jobs):
        return dashboard.app.test_client().get(f"/?tab={tab}").get_data(as_text=True)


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
