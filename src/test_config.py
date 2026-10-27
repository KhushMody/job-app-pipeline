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
    with pytest.raises(ValueError, match="resume_style.avoids"):
        load_config(_write(tmp_path, {"resume_style": {"avoids": []}}))


@pytest.mark.parametrize("key, value, kind", [
    ("roles", "swe", "a list of text strings"),
    ("exclude_title_words", [1], "a list of text strings"),
    ("us_only", "yes", "true or false"),
    ("daily_cap", "15", "a whole number"),
])
def test_wrong_type_says_expected_and_found(tmp_path, key, value, kind):
    with pytest.raises(ValueError, match=rf"'{key}' should be {kind}, got"):
        load_config(_write(tmp_path, {key: value}))


def test_resume_style_wrong_types(tmp_path):
    with pytest.raises(ValueError, match="'resume_style.avoid' should be a list of text strings"):
        load_config(_write(tmp_path, {"resume_style": {"avoid": "colons"}}))
    with pytest.raises(ValueError, match="'resume_style' should be a JSON object"):
        load_config(_write(tmp_path, {"resume_style": "x"}))


def test_malformed_json_names_file_and_hint(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"daily_cap": 5,}')
    with pytest.raises(ValueError, match=r"config\.json is not valid JSON .*comma or quote"):
        load_config(str(path))


def test_top_level_list_rejected(tmp_path):
    with pytest.raises(ValueError, match="must be a JSON object"):
        load_config(_write(tmp_path, ["roles"]))


def test_bad_skip_value_raises(tmp_path):
    with pytest.raises(ValueError, match="allowed: .*clearance"):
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


def test_unknown_avoid_value_is_an_error(tmp_path):
    with pytest.raises(ValueError, match=r"resume_style.avoid.*unknown.*hyphens"):
        load_config(_write(tmp_path, {"resume_style": {"avoid": ["colons", "hyphens"]}}))


def test_default_path_is_clean():
    from src.config import CONFIG_PATH
    assert ".." not in CONFIG_PATH


def test_bom_is_tolerated(tmp_path):
    path = tmp_path / "config.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"daily_cap": 5}).encode())
    assert load_config(str(path))["daily_cap"] == 5


def test_non_utf8_file_is_an_error(tmp_path):
    path = tmp_path / "config.json"
    path.write_bytes('{"roles": ["caf\xe9"]}'.encode("utf-16"))
    with pytest.raises(ValueError, match="not saved as UTF-8"):
        load_config(str(path))


@pytest.mark.parametrize("key,value", [("fit_min", 0), ("fit_min", 6), ("daily_cap", 0),
                                       ("max_years_required", -1), ("roles", []), ("roles", ["", "  "])])
def test_out_of_range_values_raise(tmp_path, key, value):
    with pytest.raises(ValueError, match=rf"config: .*{key}"):
        load_config(_write(tmp_path, {key: value}))


def test_range_edges_are_allowed(tmp_path):
    load_config(_write(tmp_path, {"fit_min": 1, "daily_cap": 1, "max_years_required": 0, "exclude_title_words": []}))
    load_config(_write(tmp_path, {"fit_min": 5}))
