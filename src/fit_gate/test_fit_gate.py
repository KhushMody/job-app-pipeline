"""Self-checks for the fit gate -- the Anthropic client is faked, no network
or API cost. Candidate summary is passed in so no personal data file is read."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.fit_gate.gate import GateError, candidate_summary, score_job
from src.tracker import db

POSTING = "Backend Engineer\nYou must hold an active TS/SCI clearance. We will not sponsor work visas."


class FakeClient:
    def __init__(self, text):
        self._text = text
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self._text)],
            usage=SimpleNamespace(input_tokens=5000, output_tokens=200, cache_read_input_tokens=0),
        )


def _reply(**over):
    body = {"requirements": [], "score": 4, "hard_blocker": None, "reason": "Good backend match"}
    body.update(over)
    return json.dumps(body)


def _score(text, posting=POSTING):
    return score_job(posting, client=FakeClient(text), summary="SKILLS\n- Languages: Python")


def test_valid_reply():
    result = _score(_reply())
    assert result == {"score": 4, "hard_blocker": None, "reason": "Good backend match"}


def test_reply_with_preamble_and_fences():
    result = _score("Here is my assessment:\n```json\n" + _reply(score=3) + "\n```")
    assert result["score"] == 3


@pytest.mark.parametrize("bad", [0, 6, "high", None, 3.5, True])
def test_invalid_score_raises(bad):
    with pytest.raises(GateError):
        _score(_reply(score=bad))


def test_unparseable_reply_raises():
    with pytest.raises(GateError):
        _score("I cannot score this posting.")


def test_real_blocker_quote_forces_score_one():
    quote = "We will not sponsor work visas."
    result = _score(_reply(score=4, hard_blocker=quote))
    assert result["score"] == 1 and result["hard_blocker"] == quote


def test_blocker_quote_matching_ignores_case_and_whitespace():
    result = _score(_reply(score=5, hard_blocker="we will  not sponsor\nwork visas."))
    assert result["score"] == 1


def test_invented_blocker_quote_is_ignored():
    result = _score(_reply(score=4, hard_blocker="Candidates must relocate to Mars."))
    assert result["score"] == 4 and result["hard_blocker"] is None


@pytest.mark.parametrize("bad", ["   ", "no", "e", "Backend Engineer"])
def test_trivial_blocker_quote_is_ignored(bad):
    result = _score(_reply(score=4, hard_blocker=bad))
    assert result["score"] == 4 and result["hard_blocker"] is None


def test_short_real_blocker_still_counts():
    result = _score(_reply(score=4, hard_blocker="must be a US citizen"), posting="Applicants must be a US citizen.")
    assert result["score"] == 1


def test_blocker_at_minimum_length_counts():
    quote = "citizen only"
    assert len(quote) == 12
    result = _score(_reply(score=4, hard_blocker=quote), posting="Must be citizen only.")
    assert result["score"] == 1


def test_thinking_only_reply_raises():
    client = FakeClient("")
    resp = SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking="")],
        usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0),
        stop_reason="max_tokens",
    )
    client.messages = SimpleNamespace(create=lambda **kw: resp)
    with pytest.raises(GateError, match="max_tokens"):
        score_job(POSTING, client=client, summary="s")


def test_null_reason_becomes_empty_string():
    assert _score(_reply(reason=None))["reason"] == ""


def test_blocker_is_recorded_in_reason():
    result = _score(_reply(score=4, hard_blocker="We will not sponsor work visas."))
    assert result["reason"].startswith("Blocker: ")


def test_request_shape():
    client = FakeClient(_reply())
    score_job(POSTING, client=client, summary="SKILLS\n- Languages: Python")
    call = client.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["output_config"] == {"effort": "low"}
    assert call["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "SKILLS" in call["system"][0]["text"]
    assert call["messages"] == [{"role": "user", "content": POSTING}]
    assert "thinking" not in call and "tool_choice" not in call


def test_candidate_summary_uses_titles_and_tags_not_bullet_text(tmp_path):
    profile = tmp_path / "profile.json"
    bank = tmp_path / "bank.json"
    profile.write_text(json.dumps({"skills": {"Languages": ["Python", "Go"]}}))
    bank.write_text(json.dumps({
        "roles": [{"role": "Engineer", "company": "Acme", "bullets": [
            {"title": "Pipeline speedup", "tags": ["sql", "perf"], "resume_variants": ["Cut runtime 8hr to 2hr"]}]}],
        "projects": [{"title": "Tracker", "stack": "Python, Flask", "tags": ["web"]}],
    }))
    text = candidate_summary(str(profile), str(bank))
    assert "Languages: Python, Go" in text
    assert "Pipeline speedup | sql, perf" in text
    assert "Tracker | Python, Flask | web" in text
    assert "8hr" not in text  # no metrics: nothing that could end up on a resume


def _job_db(tmp_path):
    path = str(tmp_path / "t.db")
    db.init_db(path)
    db.add_job({"slug": "s1", "company": "Acme", "title": "SWE", "url": "u"}, "2026-10-24T08:00:00", path)
    return path


def _row(path):
    conn = db.get_conn(path)
    row = dict(conn.execute("SELECT * FROM jobs WHERE slug = 's1'").fetchone())
    conn.close()
    return row


def test_run_gate_passed(tmp_path):
    from src.fit_gate.gate import run_gate

    path = _job_db(tmp_path)
    with patch("src.fit_gate.gate.score_job", return_value={"score": 4, "hard_blocker": None, "reason": "ok"}):
        assert run_gate("s1", "text", path) == "passed"
    row = _row(path)
    assert (row["status"], row["fit_result"], row["fit_score"]) == ("scraped", "scored", 4)


def test_run_gate_low_fit(tmp_path):
    from src.fit_gate.gate import run_gate

    path = _job_db(tmp_path)
    with patch("src.fit_gate.gate.score_job", return_value={"score": 2, "hard_blocker": None, "reason": "weak"}):
        assert run_gate("s1", "text", path) == "low_fit"
    assert _row(path)["status"] == "low_fit"


def test_run_gate_score_three_passes(tmp_path):
    from src.fit_gate.gate import run_gate

    path = _job_db(tmp_path)
    with patch("src.fit_gate.gate.score_job", return_value={"score": 3, "hard_blocker": None, "reason": "stretch"}):
        assert run_gate("s1", "text", path) == "passed"
    assert _row(path)["status"] == "scraped"


def test_run_gate_error_lets_job_through_and_records_it(tmp_path):
    from src.fit_gate.gate import run_gate

    path = _job_db(tmp_path)
    with patch("src.fit_gate.gate.score_job", side_effect=RuntimeError("API timeout")):
        assert run_gate("s1", "text", path) == "gate_error"
    row = _row(path)
    assert (row["status"], row["fit_result"], row["fit_score"], row["fit_reason"]) == ("scraped", "gate_error", None, "RuntimeError: API timeout")


def test_run_gate_does_not_overwrite_manual_status(tmp_path):
    from src.fit_gate.gate import run_gate

    path = _job_db(tmp_path)
    conn = db.get_conn(path)
    conn.execute("UPDATE jobs SET status = 'applied'")
    conn.commit()
    conn.close()
    with patch("src.fit_gate.gate.score_job", return_value={"score": 1, "hard_blocker": None, "reason": "x"}):
        run_gate("s1", "text", path)
    assert _row(path)["status"] == "applied"
