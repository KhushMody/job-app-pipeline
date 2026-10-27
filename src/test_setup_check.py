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


def test_env_directory_does_not_traceback(tmp_path):
    (tmp_path / ".env").mkdir()
    r = sc.check_env(tmp_path)
    assert r[0][0] == "FIX" and ".env.example" in r[0][1] and "could not be read" in r[0][1]


def test_env_non_utf8_does_not_traceback(tmp_path):
    (tmp_path / ".env").write_bytes(b"ANTHROPIC_API_KEY=\xff\xfe\x80\n")
    r = sc.check_env(tmp_path)
    assert r[0][0] == "FIX" and "could not be read" in r[0][1]


def test_env_export_prefix(tmp_path):
    (tmp_path / ".env").write_text(f"export ANTHROPIC_API_KEY={FAKE_KEY}\n")
    assert sc.check_env(tmp_path)[0] == ("ok", "ANTHROPIC_API_KEY is set")


@pytest.mark.parametrize("body", ["ANTHROPIC_API_KEY= # paste key\n", "ANTHROPIC_API_KEY=\r\n"])
def test_env_inline_comment_or_crlf_is_blank(tmp_path, body):
    (tmp_path / ".env").write_text(body)
    assert sc.check_env(tmp_path)[0][0] == "FIX"


@pytest.mark.parametrize("raw", [
    f"ANTHROPIC_API_KEY={FAKE_KEY}\r\nAPIFY_API_KEY=\r\n".encode(),
    b"\xef\xbb\xbfANTHROPIC_API_KEY=abc\n",
    b"ANTHROPIC_API_KEY = abc\n",
    b"ANTHROPIC_API_KEY=ab=c==\n",
    b'ANTHROPIC_API_KEY="abc #def"\n',
    b"ANTHROPIC_API_KEY=abc#def\n",
    b"ANTHROPIC_API_KEY=abc # my key\n",
])
def test_env_formats_that_count_as_set(tmp_path, raw):
    (tmp_path / ".env").write_bytes(raw)
    assert sc.check_env(tmp_path)[0] == ("ok", "ANTHROPIC_API_KEY is set")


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
                          "location": "City, ST", "education": [{"school": "Your University"}]})
    msg = text(sc.check_profile(root))
    for needle in ("'name'", "'email'", "'phone'", "'location'", "Your University", "'skills'"):
        assert needle in msg
    assert set(levels(sc.check_profile(root))) == {"FIX"}


def test_profile_missing_phone_is_only_warning(root):
    p = good_profile()
    del p["phone"]
    put(root, "profile", p)
    assert levels(sc.check_profile(root)) == ["warn"]


def test_profile_education_entry_must_be_object(root):
    p = good_profile()
    p["education"] = ["State U"]
    put(root, "profile", p)
    r = sc.check_profile(root)
    assert [lv for lv, m in r if "education" in m] == ["FIX"]


def test_profile_links_must_be_object(root):
    p = good_profile()
    p["links"] = ["linkedin.com/in/x"]
    put(root, "profile", p)
    r = sc.check_profile(root)
    assert [lv for lv, m in r if "'links'" in m] == ["FIX"]


@pytest.mark.parametrize("skills", [{}, {"Languages": []}])
def test_profile_empty_skills_is_warning(root, skills):
    p = good_profile()
    p["skills"] = skills
    put(root, "profile", p)
    r = sc.check_profile(root)
    assert levels(r) == ["warn"] and "nothing" in r[0][1]


@pytest.mark.parametrize("skills", ["Python", None])
def test_profile_skills_wrong_type_or_missing_is_fix(root, skills):
    p = good_profile()
    p["skills"] = skills
    put(root, "profile", p)
    assert levels(sc.check_profile(root)) == ["FIX"]
    del p["skills"]
    put(root, "profile", p)
    assert levels(sc.check_profile(root)) == ["FIX"]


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
    r = sc.check_bank(root)
    assert [lv for lv, m in r if "'roles' needs at least one" in m] == ["FIX"]
    assert [lv for lv, m in r if "'projects' is missing" in m] == ["FIX"]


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
    assert levels(r) == ["warn", "warn"] and "only 1 bullet or project" in r[0][1] and "anchor" in r[1][1]
    assert sc.main([], root) == 0


def test_bank_non_string_tag_is_fix(root):
    b = good_bank()
    b["roles"][0]["bullets"][0]["tags"] = ["ok", 5]
    b["projects"][0]["tags"] = [None]
    put(root, "bullet_bank", b)
    r = sc.check_bank(root)
    assert [lv for lv, m in r if "a1" in m and "tag" in m] == ["FIX"]
    assert [lv for lv, m in r if "p1" in m and "tag" in m] == ["FIX"]


def test_bank_role_with_no_bullets_is_warning(root):
    b = good_bank()
    b["roles"].append({"role": "Intern", "company": "Old Co", "dates": "2020", "bullets": []})
    put(root, "bullet_bank", b)
    r = sc.check_bank(root)
    assert levels(r) == ["warn"] and "nothing" in r[0][1]


def test_bank_role_without_bullets_key_is_fix(root):
    b = good_bank()
    b["roles"].append({"role": "Intern", "company": "Old Co", "dates": "2020"})
    put(root, "bullet_bank", b)
    r = sc.check_bank(root)
    assert [lv for lv, m in r if "needs 'bullets'" in m] == ["FIX"]
    assert levels(r) == ["FIX"]


def test_config_directory_does_not_traceback(root):
    (root / "data" / "config.json").mkdir()
    assert levels(sc.check_config(root)) == ["FIX"]


# config

def test_config_absent_ok(root):
    assert sc.check_config(root) == [("ok", "no data/config.json (using the author's default settings, see README)")]


def test_config_valid(root):
    put(root, "config", {"daily_cap": 5})
    assert levels(sc.check_config(root)) == ["ok"]


def test_config_typo_message_verbatim(root):
    put(root, "config", {"daily_capp": 5})
    r = sc.check_config(root)
    assert levels(r) == ["FIX"] and "daily_capp" in r[0][1]


# companies

def test_companies_ok_without_network(root, monkeypatch):
    monkeypatch.setattr(ats_clients, "fetch_company_jobs", lambda c: pytest.fail("network used"))
    assert levels(sc.check_companies(root)) == ["ok"]


def test_companies_bad_json_missing_empty(root):
    put(root, "target_companies", "[")
    assert "line 1" in text(sc.check_companies(root))
    put(root, "target_companies", {})
    assert "list inside square brackets" in text(sc.check_companies(root))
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
    assert r == [("ok", "Ok: 3 postings"),
                 ("warn", "Zero: 0 postings: the company may have none open, or the token may be wrong"),
                 ("FIX", "Boom: board not found or unreachable, check the ats and token")]
    assert calls == ["Ok", "Zero", "Boom"]


def test_main_companies_flag(root, monkeypatch, capsys):
    monkeypatch.setattr(ats_clients, "fetch_company_jobs", lambda c: (_ for _ in ()).throw(OSError()))
    assert sc.main(["--companies"], root) == 1
    assert "Acme: board not found" in capsys.readouterr().out


def test_missing_files_point_only_at_shipped_files(root):
    for f in ("profile", "bullet_bank", "target_companies"):
        (root / "data" / f"{f}.json").unlink()
    companies = text(sc.check_companies(root))
    assert "example.json" not in companies
    assert '{"name": "Stripe", "ats": "greenhouse", "token": "stripe"}' in companies
    assert "data/profile.example.json" in text(sc.check_profile(root))
    assert "data/bullet_bank.example.json" in text(sc.check_bank(root))
    for shipped in ("data/profile.example.json", "data/bullet_bank.example.json", ".env.example"):
        assert os.path.exists(os.path.join(sc.ROOT, shipped))
    assert ".env.example" in text(sc.check_env(root / "nope"))


def test_singular_grammar(root):
    assert "has 1 company" in text(sc.check_companies(root))
    b = good_bank()
    b["roles"][0]["bullets"] = [_bullet("a1")]
    b["projects"] = []
    put(root, "bullet_bank", b)
    assert "only 1 bullet or project in total" in text(sc.check_bank(root))


def test_wording_avoids_programmer_jargon(root):
    b = good_bank()
    b["roles"] = ["x"]
    put(root, "bullet_bank", b)
    put(root, "target_companies", {})
    msg = text(sc.check_bank(root)) + text(sc.check_companies(root))
    assert "single { ... } block" in msg and "square brackets [ ]" in msg and "starting with" not in msg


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
