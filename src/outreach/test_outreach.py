"""Self-checks for outreach -- the Anthropic client is faked (no network, no
cost) and every name is synthetic. Candidate summary is passed in so no
personal data file is read."""

import json
from types import SimpleNamespace

from src.outreach.outreach import MAX_CHARS, find_contact, search_url
from src.tracker import db

JOB = {"id": 1, "slug": "acme_swe_1", "company": "Acme", "title": "Software Engineer", "url": "https://example.com/1"}
PROFILE = "https://www.linkedin.com/in/janedoe"
HIT = SimpleNamespace(type="web_search_result", url=PROFILE, title="Jane Doe - Engineering Manager - Acme | LinkedIn")
BODY = "I build backend services in Python and this role looks like a close fit. Open to a quick chat?"


def _contact(**over):
    c = {"name": "Jane Doe", "title": "Engineering Manager", "type": "hiring_manager",
         "profile_url": PROFILE, "source_url": PROFILE}
    c.update(over)
    return c


def _response(contact, body=BODY, results=(HIT,), searches=2, stop_reason="end_turn"):
    return SimpleNamespace(
        content=[
            SimpleNamespace(type="text", text="Searching."),
            SimpleNamespace(type="web_search_tool_result", content=list(results)),
            SimpleNamespace(type="text", text=json.dumps({"contact": contact, "body": body})),
        ],
        usage=SimpleNamespace(input_tokens=9000, output_tokens=300, cache_read_input_tokens=0,
                              server_tool_use=SimpleNamespace(web_search_requests=searches)),
        stop_reason=stop_reason,
    )


def _text_response(text):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=50, output_tokens=40, cache_read_input_tokens=0),
        stop_reason="end_turn",
    )


class FakeClient:
    """Replays the given replies in order; an Exception reply is raised."""

    def __init__(self, *replies):
        self._replies = list(replies)
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _db(tmp_path):
    path = str(tmp_path / "t.db")
    db.init_db(path)
    db.add_job(JOB, "2026-10-25T08:00:00", path)
    return path


def _run(path, *replies):
    client = FakeClient(*replies)
    out = find_contact(JOB, "Backend role posting text", client=client, db_path=path, summary="SKILLS\n- Languages: Python")
    return out, client


def test_verified_contact_is_found_and_saved(tmp_path):
    path = _db(tmp_path)
    out, _ = _run(path, _response(_contact()))
    assert out["result"] == "found"
    assert out["message"] == f"Hi Jane, {BODY}" and len(out["message"]) <= MAX_CHARS
    saved = db.list_contacts(path)["acme_swe_1"]
    assert saved["linkedin"] == PROFILE and saved["contact_type"] == "hiring_manager" and saved["title"] == "Engineering Manager"


def test_name_missing_from_results_is_not_found_and_scrubbed_from_message(tmp_path):
    path = _db(tmp_path)
    out, _ = _run(path, _response(_contact(name="Mallory Invented"), body="Mallory Invented, I would love to chat about backend work."))
    assert out["result"] == "not_found" and out["name"] == ""
    assert out["message"].startswith("Hi [Name], ") and "Mallory" not in out["message"]


def test_profile_url_not_in_results_is_rejected(tmp_path):
    path = _db(tmp_path)
    out, _ = _run(path, _response(_contact(profile_url="https://www.linkedin.com/in/someone-else")))
    assert out["result"] == "not_found" and out["linkedin"] == ""


def test_non_http_url_is_rejected_even_if_it_is_in_the_results(tmp_path):
    path = _db(tmp_path)
    bad = SimpleNamespace(type="web_search_result", url="javascript:alert(1)", title="Jane Doe - Engineering Manager")
    out, _ = _run(path, _response(_contact(profile_url="javascript:alert(1)", source_url="javascript:alert(1)"), results=(bad,)))
    assert out["result"] == "not_found"


def test_single_word_name_is_rejected(tmp_path):
    path = _db(tmp_path)
    hit = SimpleNamespace(type="web_search_result", url=PROFILE, title="Jane - Recruiter - Acme")
    out, _ = _run(path, _response(_contact(name="Jane"), results=(hit,)))
    assert out["result"] == "not_found"


def test_no_contact_is_not_found_with_placeholder_greeting(tmp_path):
    path = _db(tmp_path)
    out, _ = _run(path, _response(None))
    assert out["result"] == "not_found" and out["message"] == f"Hi [Name], {BODY}"


def test_unknown_contact_type_is_blanked(tmp_path):
    path = _db(tmp_path)
    out, _ = _run(path, _response(_contact(type="ceo")))
    assert out["result"] == "found" and out["contact_type"] == ""


def test_long_message_is_rewritten_once(tmp_path):
    path = _db(tmp_path)
    out, client = _run(path, _response(_contact(), body="x" * 195), _text_response("Short rewrite."))
    assert out["result"] == "found" and out["message"] == "Hi Jane, Short rewrite."
    assert len(client.calls) == 2 and "tools" not in client.calls[1]


def test_message_still_too_long_is_an_error_and_never_truncated(tmp_path):
    path = _db(tmp_path)
    out, _ = _run(path, _response(_contact(), body="x" * 195), _text_response("y" * 195))
    assert out["result"] == "error" and "OutreachError" in out["error"] and out["message"] == ""
    assert out["name"] == "Jane Doe"  # the verified contact is kept
    assert db.list_contacts(path)["acme_swe_1"]["result"] == "error"


def test_api_exception_is_saved_as_an_error(tmp_path):
    path = _db(tmp_path)
    out, _ = _run(path, RuntimeError("boom"))
    assert out["result"] == "error" and out["error"] == "RuntimeError: boom"
    assert db.list_contacts(path)["acme_swe_1"]["error"] == "RuntimeError: boom"


def test_paused_search_is_an_error(tmp_path):
    path = _db(tmp_path)
    out, _ = _run(path, _response(_contact(), stop_reason="pause_turn"))
    assert out["result"] == "error" and "paused" in out["error"]


def test_unparseable_reply_is_an_error(tmp_path):
    path = _db(tmp_path)
    out, _ = _run(path, _text_response("sorry, no json here"))
    assert out["result"] == "error" and "unparseable" in out["error"]


def test_second_lookup_replaces_the_first(tmp_path):
    path = _db(tmp_path)
    _run(path, _response(_contact()))
    _run(path, _response(None))
    rows = db.list_contacts(path)
    assert list(rows) == ["acme_swe_1"] and rows["acme_swe_1"]["result"] == "not_found"


def test_request_shape_and_usage_logging(tmp_path):
    path = _db(tmp_path)
    _, client = _run(path, _response(_contact(), searches=2))
    call = client.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["tools"] == [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}]
    assert "untrusted" in call["system"] and "Backend role posting text" not in call["system"]
    assert "Backend role posting text" in call["messages"][0]["content"]
    conn = db.get_conn(path)
    row = conn.execute("SELECT stage, web_searches FROM llm_usage").fetchone()
    conn.close()
    assert (row["stage"], row["web_searches"]) == ("outreach", 2)


def test_search_url_is_encoded():
    assert search_url("Acme & Sons") == "https://www.linkedin.com/search/results/people/?keywords=Acme+%26+Sons+recruiter"
