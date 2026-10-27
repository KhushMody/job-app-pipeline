"""
Setup check
===========
Input:  .env, data/profile.json, data/bullet_bank.json, data/config.json,
        data/target_companies.json (all under the repo root)
Output: one line per check, prefixed [ok], [warn] or [FIX], then a summary.
        Exit code 0 only if nothing needs fixing.

Run: python -m src.setup_check [--companies]
--companies also makes one request per company to confirm its job board exists
(the only network use). Secret values are never printed.
"""

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))

OK, WARN, FIX = "ok", "warn", "FIX"
TIERS = ("anchor", "supporting", "reserve")
ATS_NAMES = ("greenhouse", "lever", "ashby")
PROFILE_PLACEHOLDERS = {
    "name": "Your Name", "email": "you@example.com", "phone": "(555) 555-0100",
    "location": "City, ST",
}
COMPANY_EXAMPLE = '{"name": "Stripe", "ats": "greenhouse", "token": "stripe"}'


def _blank(value) -> bool:
    return not isinstance(value, str) or not value.strip()


def _plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def _load_json(root, rel, missing_hint=None):
    """(data, results). data is None when the file cannot be used."""
    path = os.path.join(root, rel)
    if not os.path.exists(path):
        hint = missing_hint or f"Copy it from {rel[:-5]}.example.json and fill it in."
        return None, [(FIX, f"{rel} is missing. {hint}")]
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f), []
    except UnicodeDecodeError:
        return None, [(FIX, f"{rel} is not saved as UTF-8 text. Re-save it as UTF-8.")]
    except json.JSONDecodeError as e:
        return None, [(FIX, f"{rel} is not valid JSON: {e.msg} on line {e.lineno}. "
                            "Check for a missing or extra comma or quote near that line.")]


def _env_value(raw: str) -> str:
    """Value as python-dotenv reads it, except text after an unquoted ' #' (or a
    leading #) counts as a comment, so 'KEY= # paste key' is blank."""
    raw = raw.strip()
    if raw[:1] in ("'", '"'):
        return raw[1:].split(raw[0])[0]
    return "" if raw.startswith("#") else re.split(r"\s+#", raw)[0].strip()


def check_env(root=ROOT) -> list:
    path = os.path.join(root, ".env")
    if not os.path.exists(path):
        return [(FIX, ".env is missing. Copy .env.example to .env and put your Anthropic key after ANTHROPIC_API_KEY=")]
    values = {}
    try:
        with open(path, encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return [(FIX, ".env could not be read (it may not be plain text, or it is a folder). "
                      "Delete it and re-create it from .env.example.")]
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        key = key[7:].strip() if key.startswith("export ") else key
        values[key] = _env_value(value)
    out = []
    if values.get("ANTHROPIC_API_KEY"):
        out.append((OK, "ANTHROPIC_API_KEY is set"))
    else:
        out.append((FIX, "ANTHROPIC_API_KEY is blank in .env. Paste your key after the = sign "
                         "(get one at https://console.anthropic.com, Settings > API Keys)."))
    out.append((OK, "APIFY_API_KEY is set") if values.get("APIFY_API_KEY")
               else (OK, "APIFY_API_KEY not set (optional, only for LinkedIn links)"))
    return out


def check_profile(root=ROOT) -> list:
    p, out = _load_json(root, "data/profile.json")
    if p is None:
        return out
    if not isinstance(p, dict):
        return [(FIX, "data/profile.json must be a single { ... } block")]
    start = len(out)
    for key in ("name", "email"):  # the resume header; skills is read by the fit gate
        if _blank(p.get(key)):
            out.append((FIX, f"data/profile.json: '{key}' is missing or blank. Fill it in."))
    for key in ("phone", "location"):
        if _blank(p.get(key)):
            out.append((WARN, f"data/profile.json: '{key}' is blank, so it will be left off your resume."))
    skills = p.get("skills")
    if not isinstance(skills, dict) or not all(
            isinstance(v, list) and all(isinstance(i, str) for i in v) for v in skills.values()):
        out.append((FIX, "data/profile.json: 'skills' should be groups with a list of skills each, "
                         'for example "Languages": ["Python", "SQL"].'))
    elif not any(skills.values()):
        out.append((WARN, "data/profile.json: 'skills' has no skills listed, so the resume will have nothing "
                          "in its Technical Skills section."))
    if "links" in p and not isinstance(p["links"], dict):
        out.append((FIX, 'data/profile.json: \'links\' should look like {"linkedin": "linkedin.com/in/you"}.'))
    edu = p.get("education")
    if not isinstance(edu, list) or not edu:
        out.append((WARN, "data/profile.json: 'education' is empty, so your resume will have no Education section."))
    elif not all(isinstance(e, dict) for e in edu):
        out.append((FIX, "data/profile.json: each 'education' entry should be a single { ... } block, "
                         'with "school", "degree", "dates" and "location".'))
    for key, placeholder in PROFILE_PLACEHOLDERS.items():
        if p.get(key) == placeholder:
            out.append((FIX, f"data/profile.json: '{key}' still says {placeholder!r}. Replace it with your own."))
    for e in edu if isinstance(edu, list) else []:
        if isinstance(e, dict) and e.get("school") == "Your University":
            out.append((FIX, "data/profile.json: education still says 'Your University'. Replace it with your own."))
        if isinstance(e, dict) and e.get("location") == "City, ST":
            out.append((FIX, "data/profile.json: an education 'location' still says 'City, ST'. Replace it."))
    if len(out) == start:
        out.append((OK, "data/profile.json looks complete"))
    return out


def _check_entry(label, b, seen, out, need_stack=False):
    """Fields shared by bullets and projects."""
    if _blank(b.get("id")):
        out.append((FIX, f"data/bullet_bank.json: {label} has no 'id'. Give it a short unique id."))
    elif b["id"] in seen:
        out.append((FIX, f"data/bullet_bank.json: id {b['id']!r} is used twice. Every id must be unique."))
    else:
        seen.add(b["id"])
        if b["id"].startswith("example_"):
            out.append((FIX, f"data/bullet_bank.json: id {b['id']!r} is still the example. Rename it."))
    name = b.get("id") or label
    if b.get("tier") not in TIERS:
        out.append((FIX, f"data/bullet_bank.json: {name} has tier {b.get('tier')!r}. "
                         "Use anchor, supporting or reserve."))
    if _blank(b.get("title")):
        out.append((FIX, f"data/bullet_bank.json: {name} has no 'title'. Add a short label."))
    tags = b.get("tags")
    if not isinstance(tags, list):
        out.append((FIX, f"data/bullet_bank.json: {name} needs 'tags', a list of words in square brackets, for example [\"python\"]. An empty list is fine."))
    else:
        for t in tags:
            if not isinstance(t, str):
                out.append((FIX, f"data/bullet_bank.json: {name} has a tag {t!r} that is not text. "
                                 "Each tag should be in quotes, like \"python\"."))
    if need_stack and _blank(b.get("stack")):
        out.append((FIX, f"data/bullet_bank.json: project {name} has no 'stack'. List its tools, for example \"Python, FastAPI\"."))
    v = b.get("resume_variants")
    if not isinstance(v, list) or not any(isinstance(x, str) and x.strip() for x in v):
        out.append((FIX, f"data/bullet_bank.json: {name} needs at least one non-blank line in 'resume_variants'."))


def check_bank(root=ROOT) -> list:
    bank, out = _load_json(root, "data/bullet_bank.json")
    if bank is None:
        return out
    if not isinstance(bank, dict):
        return [(FIX, "data/bullet_bank.json must be a single { ... } block")]
    start, seen = len(out), set()
    roles, projects = bank.get("roles"), bank.get("projects")
    if not isinstance(roles, list) or not roles:
        out.append((FIX, "data/bullet_bank.json: 'roles' needs at least one role with bullets."))
        roles = []
    if not isinstance(projects, list):
        out.append((FIX, "data/bullet_bank.json: 'projects' is missing. Add \"projects\": [] if you have none."))
        projects = []
    bullets = []
    for i, r in enumerate(roles, 1):
        if not isinstance(r, dict):
            out.append((FIX, f"data/bullet_bank.json: role number {i} should be a single {{ ... }} block"))
            continue
        label = f"role {r.get('role') or i}"
        for key in ("role", "company"):
            if _blank(r.get(key)):
                out.append((FIX, f"data/bullet_bank.json: {label} has no '{key}'. Fill it in."))
        if _blank(r.get("dates")):  # renderer tolerates it; the author's own bank has an undated role
            out.append((WARN, f"data/bullet_bank.json: {label} has no 'dates', so none show on the resume."))
        if r.get("company") == "Example Co":
            out.append((FIX, "data/bullet_bank.json: company still says 'Example Co'. Replace it with yours."))
        if isinstance(r.get("bullets"), list) and not r["bullets"]:
            out.append((WARN, f"data/bullet_bank.json: {label} has no bullets, so the resume will have nothing for it."))
            continue
        if not isinstance(r.get("bullets"), list):
            out.append((FIX, f"data/bullet_bank.json: {label} needs 'bullets', a list with at least one bullet."))
            continue
        for j, b in enumerate(r["bullets"], 1):
            if isinstance(b, dict):
                _check_entry(f"bullet {j} of {label}", b, seen, out)
                bullets.append(b)
            else:
                out.append((FIX, f"data/bullet_bank.json: bullet {j} of {label} should be a single {{ ... }} block"))
    for j, p in enumerate(projects, 1):
        if isinstance(p, dict):
            _check_entry(f"project {j}", p, seen, out, need_stack=True)
            bullets.append(p)
        else:
            out.append((FIX, f"data/bullet_bank.json: project {j} should be a single {{ ... }} block"))
    meta = bank.get("meta")
    if isinstance(meta, dict) and meta.get("owner") == "Your Name":
        out.append((FIX, "data/bullet_bank.json: meta 'owner' still says 'Your Name'. Put your name there."))
    if len(bullets) < 3:
        out.append((WARN, f"data/bullet_bank.json has only {_plural(len(bullets), 'bullet or project', 'bullets and projects')} in total. "
                          "Three or more gives the tailoring step more to choose from."))
    if bullets and not any(b.get("tier") == "anchor" for b in bullets):
        out.append((WARN, "data/bullet_bank.json has no 'anchor' bullet. Mark your strongest one as anchor "
                          "so it is kept when space is tight."))
    if len(out) == start:
        out.append((OK, f"data/bullet_bank.json looks complete ({_plural(len(bullets), 'bullet or project', 'bullets and projects')})"))
    return out


def check_config(root=ROOT) -> list:
    path = os.path.join(root, "data", "config.json")
    if not os.path.exists(path):
        return [(OK, "no data/config.json (using the author's default settings, see README)")]
    try:
        from src.config import load_config  # importing it also loads the repo's own data/config.json
        load_config(path)
    except ValueError as e:
        return [(FIX, str(e))]
    except OSError:
        return [(FIX, "data/config.json could not be read. Delete it, or re-create it from data/config.example.json.")]
    return [(OK, "data/config.json loads and every setting is valid")]


def check_companies(root=ROOT, fetch=False) -> list:
    rel = "data/target_companies.json"
    entries, out = _load_json(
        root, rel, "Create it as a list inside square brackets [ ], one entry per company, "
                   f"for example [{COMPANY_EXAMPLE}]")
    if entries is None:
        return out
    if not isinstance(entries, list):
        return [(FIX, f"{rel} must be a list inside square brackets [ ]")]
    if not entries:
        return [(FIX, f"{rel} is empty, so there is nothing to scrape. Add at least one company."),
                (WARN, "You can also skip scraping and paste job links into the dashboard instead.")]
    start, names, good = len(out), set(), []
    for i, c in enumerate(entries, 1):
        if not isinstance(c, dict):
            out.append((FIX, f"{rel}: entry {i} should be a single {{ ... }} block"))
            continue
        label = c.get("name") if not _blank(c.get("name")) else f"entry {i}"
        ok = True
        if _blank(c.get("name")):
            out.append((FIX, f"{rel}: entry {i} has no 'name'. Add the company name."))
            ok = False
        elif c["name"] in names:
            out.append((WARN, f"{rel}: {c['name']} appears more than once."))
        else:
            names.add(c["name"])
        if c.get("ats") not in ATS_NAMES:
            out.append((FIX, f"{rel}: {label} has ats {c.get('ats')!r}. Use greenhouse, lever or ashby."))
            ok = False
        if _blank(c.get("token")):
            out.append((FIX, f"{rel}: {label} has no 'token'. It is the company's name in its job board address."))
            ok = False
        cap = c.get("application_cap")
        if cap is not None and not (isinstance(cap, dict) and all(
                isinstance(cap.get(k), int) and not isinstance(cap.get(k), bool) for k in ("count", "days"))):
            out.append((FIX, f"{rel}: {label} 'application_cap' should look like "
                             '{"count": 5, "days": 180}, or be removed.'))
            ok = False
        if ok:
            good.append(c)
    if len(out) == start:
        out.append((OK, f"{rel} has {_plural(len(entries), 'company', 'companies')}"))
    if fetch:
        from src.scraper import ats_clients
        for c in good:
            try:
                n = len(ats_clients.fetch_company_jobs(c))
                out.append((OK, f"{c['name']}: {n} postings") if n else
                           (WARN, f"{c['name']}: 0 postings: the company may have none open, or the token may be wrong"))
            except Exception:
                out.append((FIX, f"{c['name']}: board not found or unreachable, check the ats and token"))
    return out


def main(argv=None, root=ROOT) -> int:
    argv = sys.argv[1:] if argv is None else argv
    results = (check_env(root) + check_profile(root) + check_bank(root)
               + check_config(root) + check_companies(root, fetch="--companies" in argv))
    for level, message in results:
        print(f"[{level}] {message}")
    n = {lv: sum(1 for r in results if r[0] == lv) for lv in (OK, WARN, FIX)}
    print(f"{n[OK]} ok, {n[WARN]} warn, {n[FIX]} FIX")
    if n[FIX]:
        print("Fix the lines marked [FIX] and run this check again.")
    return 1 if n[FIX] else 0


if __name__ == "__main__":
    sys.exit(main())
