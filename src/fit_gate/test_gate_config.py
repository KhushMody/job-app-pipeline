import hashlib

from src.config import DEFAULTS
from src.fit_gate import gate

# sha256 of RUBRIC as produced by main (before config existed). Prompt caching and
# fit-gate calibration depend on it staying byte-identical at default config.
MAIN_RUBRIC_SHA256 = "c8a6878c41586464625e872db2a44d98f761b8cd703dfab8b3bc310a55067e53"
SPONSOR = "Silence about sponsorship"
BLOCKER = "hard_blocker: always null."
SCORE_1 = "score must be 1"


def rubric(*skip):
    return gate._build_rubric(list(skip))


def test_default_rubric_matches_main():
    assert hashlib.sha256(rubric(*DEFAULTS["skip_postings_that_require"]).encode()).hexdigest() == MAIN_RUBRIC_SHA256


def test_module_rubric_is_built_from_config():
    assert gate.RUBRIC == gate._build_rubric(gate.CONFIG["skip_postings_that_require"])


def test_without_no_sponsorship_keeps_clearance_case():
    r = rubric("clearance", "citizenship", "phd")
    assert SPONSOR not in r and "sponsor work visas" not in r
    assert "states a security clearance or US citizenship requirement." in r
    assert SCORE_1 in r


def test_only_citizenship():
    r = rubric("citizenship")
    assert "states a US citizenship requirement." in r
    assert "clearance" not in r.split("hard_blocker:")[1].split("reason:")[0]


def test_only_no_sponsorship():
    r = rubric("no_sponsorship")
    assert "states that the employer will not sponsor work visas" in r and "(a)" not in r


def test_none_means_hard_blocker_always_null():
    r = rubric("phd")
    assert BLOCKER in r and SCORE_1 not in r and SPONSOR not in r


def test_fit_min_is_used(monkeypatch):
    monkeypatch.setattr(gate, "score_job", lambda *a, **k: {"score": 3, "hard_blocker": None, "reason": "r"})
    monkeypatch.setattr(gate, "set_fit", lambda *a, **k: None)
    monkeypatch.setattr(gate, "mark_low_fit", lambda *a, **k: None)
    assert gate.run_gate("s1", "t") == "passed"
    monkeypatch.setattr(gate, "FIT_MIN", 4)
    assert gate.run_gate("s1", "t") == "low_fit"


def test_blocker_words_follow_config():
    assert gate._blocker_words(DEFAULTS["skip_postings_that_require"]) == ("sponsor", "clearance", "citizen", "authoriz")
    assert gate._blocker_words(["clearance", "phd"]) == ("clearance",)
    assert gate._blocker_words(["phd"]) == ()
