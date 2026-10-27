# Config JSON Implementation Plan

**Goal:** Move the author-specific search settings (target roles, seniority, location, work-authorization rules, fit threshold, daily cap, resume punctuation style) out of Python constants into a per-user `data/config.json`, so other people can tailor the tool by editing data, not source.

**Branch:** `config-json` (started from `main`). Do not push. Commits use the repo-local identity (KhushMody) and end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

**Hard invariant:** with NO `data/config.json` present, behavior is identical to today. The existing 114 tests pass unchanged, and the LLM prompts (`RUBRIC` in `src/fit_gate/gate.py`, `SYSTEM_PROMPT` in `src/generation/generator.py`) are byte-identical to what `main` produces. Prompt caching and the fit-gate calibration depend on this.

## Config schema (defaults equal today's values)

```json
{
  "roles": ["software engineer", "swe", "backend engineer", "back-end engineer",
            "ai engineer", "ml engineer", "machine learning engineer", "applied scientist"],
  "exclude_title_words": ["senior", "sr", "staff", "principal", "lead", "manager",
                          "director", "architect", "intern", "internship", "co-op", "coop"],
  "max_years_required": 3,
  "us_only": true,
  "skip_postings_that_require": ["clearance", "citizenship", "no_sponsorship", "phd"],
  "daily_cap": 15,
  "fit_min": 3,
  "resume_style": {"avoid": ["em-dashes", "semicolons", "colons"]}
}
```

- `skip_postings_that_require` values: `clearance`, `citizenship`, `no_sponsorship`, `phd`. Each switches ONE existing check on or off (see Task 3).
- Keyword lists are plain strings. Code builds the regexes (word-boundary, case-insensitive, `re.escape`d).
- The company list stays in `data/target_companies.json` (already data).

## Task 1: Config loader (`src/config.py`)

Files: create `src/config.py`, `src/test_config.py`, `data/config.example.json`; edit `.gitignore` (add `data/config.json`).

- `DEFAULTS` dict = the schema above. `load_config(path=CONFIG_PATH)` returns DEFAULTS shallow-merged with the JSON file (missing file = DEFAULTS, a key missing from the file = its default, `resume_style` merged one level so `{}` keeps default `avoid`). Unknown keys raise `ValueError` naming the key (a typo like `daily_capp` must not be silently ignored). Wrong type for a known key raises `ValueError` naming the key.
- A module-level `CONFIG = load_config()` read once at import; modules import `CONFIG`. `CONFIG_PATH` is `data/config.json` resolved from `__file__`, same style as other modules' `HERE`/path constants.
- `data/config.example.json` is the schema above, and a test asserts it equals `DEFAULTS` exactly.
- Tests (pytest, tmp_path files): missing file, partial file, typo key, wrong type, example equals defaults.

## Task 2: Scraper reads config

Files: edit `src/scraper/scrape.py`; add tests to a new `src/scraper/test_scrape_config.py`.

- Build `TITLE_KEYWORDS`, `SENIOR_KEYWORDS`, `INTERN_KEYWORDS` (keep all three module-level names, grep the repo for other importers such as `simplify_client.py` first) from `roles` and `exclude_title_words`. Put the senior-coded words in `SENIOR_KEYWORDS` and the intern words (`intern`, `internship`, `co-op`, `coop`) in `INTERN_KEYWORDS`: split by exactly those four words, anything else a user adds goes to `SENIOR_KEYWORDS`.
- `MAX_MIN_YEARS = CONFIG["max_years_required"]`, `DAILY_CAP = CONFIG["daily_cap"]`.
- `is_us_location`: when `us_only` is false, return True.
- `CLEARANCE_CITIZENSHIP_RE`: split its alternation into a citizenship part (the two "citizen" alternatives) and a clearance part (the `clearance level:` alternative); include each only if `citizenship` / `clearance` is in `skip_postings_that_require`. If neither is included, `is_relevant` skips this check.
- Golden test: with default config, `is_relevant` and `is_us_location` give the same answers as the ORIGINAL regexes on a table of at least 25 titles/locations/texts (copy the original regex literals from `git show main:src/scraper/scrape.py` into the test as the oracle). Include "Sr. Software Engineer", "SWE Intern", "Software Engineer (Co-op)", "Staff ML Engineer", a "must be a U.S. citizen" text, a "clearance level: TS/SCI" text, and a 5-years-required text.
- Tests with a custom config: `us_only` false lets London through; removing `clearance` lets a clearance text through; a custom role matches.

## Task 3: Gate, main, generator read config; docs

Files: edit `src/fit_gate/gate.py`, `main.py`, `src/generation/generator.py`, `README.md`, `docs/architecture.md`, `docs/decisions.md`; add tests next to each module.

- `gate.py`: `FIT_MIN = CONFIG["fit_min"]`. Build `RUBRIC` from a function of the config: the `hard_blocker` paragraph's two cases are (a) clearance or citizenship, (b) no sponsorship, each included only if configured (`clearance`/`citizenship` for (a), `no_sponsorship` for (b)). With all defaults the result MUST equal today's `RUBRIC` byte for byte. With none of the three, replace the paragraph with a short instruction that `hard_blocker` is always null and the `If hard_blocker is set, score must be 1.` sentence is dropped. Keep `BLOCKER_WORDS` and the quote validation logic working.
- `main.py`: `CLEARANCE_CITIZENSHIP_RE` check applies only if `clearance` or `citizenship` is configured (match only the configured words); `PHD_REQUIRED_RE` check only if `phd` is configured.
- `generator.py`: render the `House style` line of `SYSTEM_PROMPT` from `resume_style.avoid` (default renders the exact current sentence; an empty list drops the line). Find the local post-check that scrubs em-dashes/semicolons/colons from `tailored_text` (the comment near "rare stylistic constraint") and make it scrub only the configured marks. Read the generator fully before editing; keep `{...}` formatting and anything else in the prompt untouched.
- Snapshot tests: sha256 of `RUBRIC` and `SYSTEM_PROMPT` at default config equals the sha256 of the strings on `main` (compute with a throwaway script from `git show main:<path>`, then hardcode the two hashes in the tests). Plus tests for the custom-config variants above.
- Docs: in `README.md`, rewrite the "Tailored to the author" table so each row points at `data/config.json` keys (and add "copy `data/config.example.json` to `data/config.json`" to Getting started as an optional step, defaults are the author's settings); one entry in `docs/decisions.md`; update the `docs/architecture.md` component table with `src/config.py`.

## Verification (every task)

`./.venv/bin/python -m pytest -q` passes in full, and each task commits separately.
