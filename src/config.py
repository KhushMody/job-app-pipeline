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
CONFIG_PATH = os.path.join(HERE, "..", "data", "config.json")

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


def _check(key, value, default):
    """Raise ValueError unless value has the same type as default."""
    if isinstance(default, list):
        ok = isinstance(value, list) and all(isinstance(v, str) for v in value)
    elif isinstance(default, bool):
        ok = isinstance(value, bool)
    else:
        ok = isinstance(value, int) and not isinstance(value, bool)
    if not ok:
        raise ValueError(f"config: {key!r} has the wrong type")


def load_config(path=CONFIG_PATH) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    if not os.path.exists(path):
        return cfg
    with open(path) as f:
        user = json.load(f)
    style = user.pop("resume_style", {})
    if not isinstance(style, dict):
        raise ValueError("config: 'resume_style' has the wrong type")
    for key, value in user.items():
        if key not in DEFAULTS:
            raise ValueError(f"config: unknown key {key!r}")
        _check(key, value, DEFAULTS[key])
        cfg[key] = value
    for key, value in style.items():
        if key not in DEFAULTS["resume_style"]:
            raise ValueError(f"config: unknown resume_style key {key!r}")
        _check(key, value, DEFAULTS["resume_style"][key])
        cfg["resume_style"][key] = value
    bad = set(cfg["skip_postings_that_require"]) - SKIP_VALUES
    if bad:
        raise ValueError(f"config: skip_postings_that_require has unknown {sorted(bad)}")
    return cfg


CONFIG = load_config()
