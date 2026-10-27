"""Self-checks for the config loader: temp JSON files, never data/config.json."""

import json
import os

import pytest

from src.config import DEFAULTS, load_config


def _write(tmp_path, obj) -> str:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(obj))
    return str(path)


def test_missing_file_gives_defaults(tmp_path):
    assert load_config(str(tmp_path / "nope.json")) == DEFAULTS


def test_partial_file_keeps_other_defaults(tmp_path):
    cfg = load_config(_write(tmp_path, {"daily_cap": 5, "resume_style": {}}))
    assert cfg["daily_cap"] == 5
    assert cfg["roles"] == DEFAULTS["roles"]
    assert cfg["resume_style"] == DEFAULTS["resume_style"]


def test_resume_style_merges_one_level(tmp_path):
    cfg = load_config(_write(tmp_path, {"resume_style": {"avoid": ["colons"]}}))
    assert cfg["resume_style"] == {"avoid": ["colons"]}


def test_typo_key_raises_naming_it(tmp_path):
    with pytest.raises(ValueError, match="daily_capp"):
        load_config(_write(tmp_path, {"daily_capp": 5}))
    with pytest.raises(ValueError, match="avoids"):
        load_config(_write(tmp_path, {"resume_style": {"avoids": []}}))


@pytest.mark.parametrize("key, value", [
    ("roles", "swe"),
    ("exclude_title_words", [1]),
    ("us_only", "yes"),
    ("daily_cap", "15"),
    ("resume_style", {"avoid": "colons"}),
    ("resume_style", "x"),
])
def test_wrong_type_raises_naming_key(tmp_path, key, value):
    name = "avoid" if isinstance(value, dict) else key
    with pytest.raises(ValueError, match=name):
        load_config(_write(tmp_path, {key: value}))


def test_bad_skip_value_raises(tmp_path):
    with pytest.raises(ValueError, match="skip_postings_that_require"):
        load_config(_write(tmp_path, {"skip_postings_that_require": ["visa"]}))


@pytest.mark.parametrize("key", ["max_years_required", "daily_cap", "fit_min"])
def test_bool_rejected_for_int_keys(tmp_path, key):
    with pytest.raises(ValueError, match=key):
        load_config(_write(tmp_path, {key: True}))


def test_example_file_equals_defaults():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "..", "data", "config.example.json")) as f:
        assert json.load(f) == DEFAULTS


def test_load_config_returns_a_copy(tmp_path):
    cfg = load_config(str(tmp_path / "nope.json"))
    cfg["roles"].append("x")
    cfg["resume_style"]["avoid"].append("x")
    assert "x" not in DEFAULTS["roles"]
    assert "x" not in DEFAULTS["resume_style"]["avoid"]
