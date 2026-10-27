import json
import os

import pytest

from src import setup_check as sc
from src.scraper import ats_clients

FAKE_KEY = "sk-ant-FAKE-secret-123456"
DATA = os.path.join(sc.ROOT, "data")


def _bullet(id="a1", **kw):
    return {"id": id, "tier": "anchor", "title": "T", "tags": ["x"], "resume_variants": ["Did a thing."], **kw}


def good_bank():
    return {"meta": {"owner": "Jo Real"},
            "roles": [{"role": "Engineer", "company": "Acme", "location": "NYC", "dates": "2022 - 2024",
                       "bullets": [_bullet("a1"), _bullet("a2", tier="supporting")]}],
            "projects": [{"id": "p1", "tier": "reserve", "title": "P", "tags": [], "stack": "Python",
                          "resume_variants": ["Built it."]}]}


def good_profile():
    return {"name": "Jo Real", "email": "jo@real.com", "phone": "(213) 555-0000", "location": "LA, CA",
            "education": [{"school": "State U", "location": "LA, CA"}], "skills": {"Languages": ["Python"]}}


@pytest.fixture
def root(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / ".env").write_text(f"ANTHROPIC_API_KEY={FAKE_KEY}\n")
    for name, obj in (("profile", good_profile()), ("bullet_bank", good_bank()),
                      ("target_companies", [{"name": "Acme", "ats": "lever", "token": "acme"}])):
        put(tmp_path, name, obj)
    return tmp_path


def put(root, name, obj):
    (root / "data" / f"{name}.json").write_text(obj if isinstance(obj, str) else json.dumps(obj))


def levels(results):
    return [lv for lv, _ in results]


def text(results):
    return " ".join(m for _, m in results)


def test_all_valid_exit_zero(root, capsys):
    assert sc.main([], root) == 0
    out = capsys.readouterr().out
    assert "[FIX]" not in out and "0 FIX" in out and "run this check again" not in out


def test_any_fix_exit_one_with_last_line(root, capsys):
    (root / ".env").unlink()
    assert sc.main([], root) == 1
    assert capsys.readouterr().out.strip().splitlines()[-1] == "Fix the lines marked [FIX] and run this check again."


def test_secret_never_printed(root, capsys):
    sc.main([], root)
    assert FAKE_KEY not in capsys.readouterr().out
    assert "ANTHROPIC_API_KEY is set" in text(sc.check_env(root))


# .env

def test_env_missing(tmp_path):
    assert levels(sc.check_env(tmp_path)) == ["FIX"]


@pytest.mark.parametrize("body", ["ANTHROPIC_API_KEY=\n", "ANTHROPIC_API_KEY=''\n", "# ANTHROPIC_API_KEY=x\n", "\n"])
def test_env_blank_key(tmp_path, body):
    (tmp_path / ".env").write_text(body)
    assert sc.check_env(tmp_path)[0][0] == "FIX"


def test_env_comments_and_quotes(tmp_path):
    (tmp_path / ".env").write_text(f'# note\n\nANTHROPIC_API_KEY="{FAKE_KEY}"\nAPIFY_API_KEY=\n')
    r = sc.check_env(tmp_path)
    assert r == [("ok", "ANTHROPIC_API_KEY is set"),
                 ("ok", "APIFY_API_KEY not set (optional, only for LinkedIn links)")]


# profile

def test_profile_ok(root):
    assert sc.check_profile(root) == [("ok", "data/profile.json looks complete")]


def test_profile_missing_and_bad_json_names_line(root):
    (root / "data" / "profile.json").unlink()
    assert "missing" in text(sc.check_profile(root))
    put(root, "profile", '{\n "name": "x",\n "email": }\n')
    r = sc.check_profile(root)
    assert levels(r) == ["FIX"] and "line 3" in r[0][1]


def test_profile_placeholders_and_missing_keys(root):
    put(root, "profile", {"name": "Your Name", "email": "you@example.com", "phone": "(555) 555-0100",
                          "location": "City, ST", "education": [{"school": "Your University"}], "skills": {}})
    msg = text(sc.check_profile(root))
    for needle in ("'name'", "'email'", "'phone'", "'location'", "Your University", "'skills'"):
        assert needle in msg
    assert set(levels(sc.check_profile(root))) == {"FIX"}


def test_profile_missing_phone_is_only_warning(root):
    p = good_profile()
    del p["phone"]
    put(root, "profile", p)
    assert levels(sc.check_profile(root)) == ["warn"]


# bank

def test_bank_ok(root):
    assert levels(sc.check_bank(root)) == ["ok"]


def test_bank_bad_json_and_missing(root):
    put(root, "bullet_bank", "{")
    assert "line 1" in text(sc.check_bank(root))
    (root / "data" / "bullet_bank.json").unlink()
    assert "missing" in text(sc.check_bank(root))


def test_bank_duplicate_ids_across_roles_and_projects(root):
    b = good_bank()
    b["projects"][0]["id"] = "a1"
    put(root, "bullet_bank", b)
    assert "'a1' is used twice" in text(sc.check_bank(root))


def test_bank_bad_tier_and_empty_variants(root):
    b = good_bank()
    b["roles"][0]["bullets"][0]["tier"] = "gold"
    b["roles"][0]["bullets"][1]["resume_variants"] = ["  "]
    b["projects"][0]["resume_variants"] = []
    put(root, "bullet_bank", b)
    msg = text(sc.check_bank(root))
    assert "tier 'gold'" in msg and "a2 needs at least one" in msg and "p1 needs at least one" in msg


def test_bank_no_roles_and_missing_projects(root):
    put(root, "bullet_bank", {"roles": []})
    msg = text(sc.check_bank(root))
    assert "'roles' needs at least one" in msg and "'projects' is missing" in msg


def test_bank_role_and_project_fields(root):
    b = good_bank()
    del b["roles"][0]["company"]
    b["roles"][0]["bullets"][0]["title"] = ""
    del b["projects"][0]["stack"]
    put(root, "bullet_bank", b)
    msg = text(sc.check_bank(root))
    assert "no 'company'" in msg and "no 'title'" in msg and "no 'stack'" in msg


def test_bank_placeholders(root):
    b = good_bank()
    b["meta"]["owner"] = "Your Name"
    b["roles"][0]["company"] = "Example Co"
    b["roles"][0]["bullets"][0]["id"] = "example_001"
    put(root, "bullet_bank", b)
    msg = text(sc.check_bank(root))
    assert "Example Co" in msg and "example_001" in msg and "Your Name" in msg


def test_bank_missing_dates_is_only_warning(root):
    b = good_bank()
    del b["roles"][0]["dates"]
    put(root, "bullet_bank", b)
    assert levels(sc.check_bank(root)) == ["warn"]


def test_bank_warnings_do_not_fail(root, capsys):
    b = good_bank()
    b["roles"][0]["bullets"] = [_bullet("a1", tier="supporting")]
    b["projects"] = []
    put(root, "bullet_bank", b)
    r = sc.check_bank(root)
    assert levels(r) == ["warn", "warn"] and "only 1 bullets" in r[0][1] and "anchor" in r[1][1]
    assert sc.main([], root) == 0


# config

def test_config_absent_ok(root):
    assert sc.check_config(root) == [("ok", "no data/config.json (using the author's default settings, see README)")]


def test_config_valid(root):
    put(root, "config", {"daily_cap": 5})
    assert levels(sc.check_config(root)) == ["ok"]


def test_config_typo_message_verbatim(root):
    from src.config import load_config
    put(root, "config", {"daily_capp": 5})
    path = str(root / "data" / "config.json")
    with pytest.raises(ValueError) as e:
        load_config(path)
    assert sc.check_config(root) == [("FIX", str(e.value))]
    assert "daily_capp" in str(e.value)


# companies

def test_companies_ok_without_network(root, monkeypatch):
    monkeypatch.setattr(ats_clients, "fetch_company_jobs", lambda c: pytest.fail("network used"))
    assert levels(sc.check_companies(root)) == ["ok"]


def test_companies_bad_json_missing_empty(root):
    put(root, "target_companies", "[")
    assert "line 1" in text(sc.check_companies(root))
    put(root, "target_companies", {})
    assert "must be a JSON list" in text(sc.check_companies(root))
    put(root, "target_companies", [])
    r = sc.check_companies(root)
    assert levels(r) == ["FIX", "warn"] and "dashboard" in r[1][1]
    (root / "data" / "target_companies.json").unlink()
    assert "missing" in text(sc.check_companies(root))


def test_companies_bad_entries(root):
    put(root, "target_companies", [
        {"name": "A", "ats": "workday", "token": "a"},
        {"name": "B", "ats": "lever", "token": " "},
        {"name": "C", "ats": "lever", "token": "c", "application_cap": {"count": "6", "days": 1}},
        {"name": "D", "ats": "lever", "token": "d", "application_cap": {"count": 6, "days": 180}},
        {"name": "D", "ats": "lever", "token": "d"},
    ])
    r = sc.check_companies(root)
    msg = text(r)
    assert "A has ats 'workday'" in msg and "B has no 'token'" in msg and "C 'application_cap'" in msg
    assert [m for lv, m in r if lv == "warn"] == ["data/target_companies.json: D appears more than once."]
    assert levels(r).count("FIX") == 3


def test_companies_fetch_found_zero_and_raises(root, monkeypatch):
    put(root, "target_companies", [{"name": n, "ats": "lever", "token": n.lower()} for n in ("Ok", "Zero", "Boom")])
    calls = []

    def fake(c):
        calls.append(c["name"])
        if c["name"] == "Boom":
            raise OSError("404")
        return [{}] * (0 if c["name"] == "Zero" else 3)

    monkeypatch.setattr(ats_clients, "fetch_company_jobs", fake)
    r = sc.check_companies(root, fetch=True)[-3:]
    assert r == [("ok", "Ok: 3 postings"), ("ok", "Zero: 0 postings"),
                 ("FIX", "Boom: board not found or unreachable, check the ats and token")]
    assert calls == ["Ok", "Zero", "Boom"]


def test_main_companies_flag(root, monkeypatch, capsys):
    monkeypatch.setattr(ats_clients, "fetch_company_jobs", lambda c: (_ for _ in ()).throw(OSError()))
    assert sc.main(["--companies"], root) == 1
    assert "Acme: board not found" in capsys.readouterr().out


# the shipped examples are placeholders by design

def test_real_examples_fail_placeholder_checks(tmp_path):
    (tmp_path / "data").mkdir()
    for name in ("profile", "bullet_bank"):
        with open(os.path.join(DATA, f"{name}.example.json")) as f:
            (tmp_path / "data" / f"{name}.json").write_text(f.read())
    prof, bank = text(sc.check_profile(tmp_path)), text(sc.check_bank(tmp_path))
    for needle in ("Your Name", "you@example.com", "(555) 555-0100", "City, ST", "Your University"):
        assert needle in prof
    for needle in ("example_001", "example_proj_001", "Example Co", "Your Name"):
        assert needle in bank
