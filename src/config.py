"""
Config
======
Input:  data/config.json (optional, gitignored; see data/config.example.json)
Output: CONFIG, the per-user search settings: target roles, title exclusions,
        experience and work-authorization rules, fit threshold, daily cap and
        resume punctuation style.

Missing file or missing keys fall back to DEFAULTS, so a fresh checkout
behaves exactly as before. Unknown keys and wrong types raise ValueError, so a
typo like "daily_capp" fails loudly instead of being silently ignored.
"""

import copy
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.normpath(os.path.join(HERE, "..", "data", "config.json"))

DEFAULTS = {
    "roles": ["software engineer", "swe", "backend engineer", "back-end engineer",
              "ai engineer", "ml engineer", "machine learning engineer",
              "applied scientist"],
    "exclude_title_words": ["senior", "sr", "staff", "principal", "lead", "manager",
                            "director", "architect", "intern", "internship",
                            "co-op", "coop"],
    "max_years_required": 3,
    "us_only": True,
    "skip_postings_that_require": ["clearance", "citizenship", "no_sponsorship", "phd"],
    "daily_cap": 15,
    "fit_min": 3,
    "resume_style": {"avoid": ["em-dashes", "semicolons", "colons"]},
}

SKIP_VALUES = {"clearance", "citizenship", "no_sponsorship", "phd"}
AVOID_VALUES = {"em-dashes", "semicolons", "colons"}


def _check(path, key, value, default):
    """Raise ValueError unless value has the same type as default."""
    if isinstance(default, list):
        ok, kind = isinstance(value, list) and all(isinstance(v, str) for v in value), "a list of text strings"
    elif isinstance(default, bool):
        ok, kind = isinstance(value, bool), "true or false"
    else:
        ok, kind = isinstance(value, int) and not isinstance(value, bool), "a whole number"
    if not ok:
        raise ValueError(f"config: {path}: {key!r} should be {kind}, got {value!r}")


def load_config(path=CONFIG_PATH) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    if not os.path.exists(path):
        return cfg
    with open(path, encoding="utf-8-sig") as f:  # utf-8-sig: Windows Notepad adds a BOM
        try:
            user = json.load(f)
        except UnicodeDecodeError:
            raise ValueError(f"config: {path} is not saved as UTF-8 text. Re-save it as UTF-8.") from None
        except json.JSONDecodeError as e:
            raise ValueError(f"config: {path} is not valid JSON ({e}). "
                             "Check for a missing or extra comma or quote.") from None
    if not isinstance(user, dict):
        raise ValueError(f"config: {path} must be a JSON object starting with {{")
    style = user.pop("resume_style", {})
    if not isinstance(style, dict):
        raise ValueError(f"config: {path}: 'resume_style' should be a JSON object "
                         f"starting with {{, got {style!r}")
    for key, value in user.items():
        if key not in DEFAULTS:
            raise ValueError(f"config: {path}: unknown key {key!r}")
        _check(path, key, value, DEFAULTS[key])
        cfg[key] = value
    for key, value in style.items():
        if key not in DEFAULTS["resume_style"]:
            raise ValueError(f"config: {path}: unknown key 'resume_style.{key}'")
        _check(path, f"resume_style.{key}", value, DEFAULTS["resume_style"][key])
        cfg["resume_style"][key] = value
    for key, low, high in (("fit_min", 1, 5), ("daily_cap", 1, None), ("max_years_required", 0, None)):
        if cfg[key] < low or (high and cfg[key] > high):
            want = f"{low} to {high}" if high else f"at least {low}"
            raise ValueError(f"config: {path}: {key!r} should be {want}, got {cfg[key]!r}")
    if not any(r.strip() for r in cfg["roles"]):
        raise ValueError(f"config: {path}: 'roles' needs at least one non-blank role, got {cfg['roles']!r}")
    bad = set(cfg["skip_postings_that_require"]) - SKIP_VALUES
    if bad:
        raise ValueError(f"config: {path}: 'skip_postings_that_require' has unknown "
                         f"{sorted(bad)}, allowed: {sorted(SKIP_VALUES)}")
    bad = set(cfg["resume_style"]["avoid"]) - AVOID_VALUES
    if bad:
        raise ValueError(f"config: {path}: 'resume_style.avoid' has unknown "
                         f"{sorted(bad)}, allowed: {sorted(AVOID_VALUES)}")
    return cfg


CONFIG = load_config()
