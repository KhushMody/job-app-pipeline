import pytest

import main
from src.config import DEFAULTS


@pytest.fixture(autouse=True)
def default_settings(monkeypatch):
    use(monkeypatch, DEFAULTS["skip_postings_that_require"])


def use(monkeypatch, skip):
    clearance, phd = main._build_res(skip)
    monkeypatch.setattr(main, "CLEARANCE_CITIZENSHIP_RE", clearance)
    monkeypatch.setattr(main, "PHD_REQUIRED_RE", phd)


SKILLS = {
    "clearance": "Active security clearance",
    "citizenship": "US citizenship",
    "phd": "PhD in CS",
}


def blocked(skill):
    try:
        main._check_not_applicable({"required_skills": ["Python", skill]})
    except main.NotApplicableError:
        return True
    return False


@pytest.mark.parametrize("rule", SKILLS)
def test_rule_on_and_off(monkeypatch, rule):
    assert blocked(SKILLS[rule])
    others = [r for r in DEFAULTS["skip_postings_that_require"] if r != rule]
    use(monkeypatch, others)
    assert not blocked(SKILLS[rule])


def test_none_configured_allows_all(monkeypatch):
    use(monkeypatch, [])
    assert not any(blocked(s) for s in SKILLS.values())
