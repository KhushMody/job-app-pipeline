import hashlib

import pytest

from src.config import DEFAULTS
from src.generation import generator

# sha256 of SYSTEM_PROMPT as produced by main (before config existed).
MAIN_PROMPT_SHA256 = "36586bf03f92e40bc8419b29332aab871c74a44657299caca5889317df4c8a29"


@pytest.fixture(autouse=True)
def default_settings(monkeypatch):
    monkeypatch.setattr(generator, "AVOID", DEFAULTS["resume_style"]["avoid"])


def test_default_prompt_matches_main():
    prompt = generator._build_system_prompt(DEFAULTS["resume_style"]["avoid"])
    assert hashlib.sha256(prompt.encode()).hexdigest() == MAIN_PROMPT_SHA256


def test_module_prompt_is_built_from_config():
    assert generator.SYSTEM_PROMPT == generator._build_system_prompt(generator.CONFIG["resume_style"]["avoid"])


@pytest.mark.parametrize("avoid,phrase", [
    (["colons"], "do NOT use colons anywhere"),
    (["em-dashes", "colons"], "do NOT use em-dashes or colons anywhere"),
    (["em-dashes", "semicolons", "colons"], "do NOT use em-dashes, semicolons, or colons anywhere"),
])
def test_style_line(avoid, phrase):
    prompt = generator._build_system_prompt(avoid)
    assert phrase in prompt and "- House style:" in prompt


def test_empty_avoid_drops_bullet():
    prompt = generator._build_system_prompt([])
    assert "House style" not in prompt and "@@" not in prompt
    assert "Reword in place, don't add a tail.\n\nAlso check" in prompt


@pytest.mark.parametrize("avoid,expected", [
    (["em-dashes"], "a, b; c: d"),
    (["semicolons"], "a — b, c: d"),
    (["colons"], "a — b; c, d"),
    ([], "a — b; c: d"),
    (["em-dashes", "semicolons", "colons"], "a, b, c, d"),
])
def test_scrub_only_configured_marks(monkeypatch, avoid, expected):
    monkeypatch.setattr(generator, "AVOID", avoid)
    assert generator._declutter_punctuation("a — b; c: d") == expected
