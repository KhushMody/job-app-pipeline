import pytest

from src.config import DEFAULTS
from src.fit_gate import calibrate, gate


@pytest.fixture(autouse=True)
def default_settings(monkeypatch):
    """Pin config-derived globals so a developer's own data/config.json cannot change results."""
    monkeypatch.setattr(gate, "FIT_MIN", DEFAULTS["fit_min"])
    monkeypatch.setattr(calibrate, "FIT_MIN", DEFAULTS["fit_min"])
    monkeypatch.setattr(gate, "BLOCKER_WORDS", gate._blocker_words(DEFAULTS["skip_postings_that_require"]))
