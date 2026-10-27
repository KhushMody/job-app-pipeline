# /setup Command Implementation Plan

**Goal:** A new user clones the repo, opens Claude Code in it, types `/setup`, and ends with a working, tailored install: their own `data/profile.json`, `data/bullet_bank.json`, `data/config.json`, `data/target_companies.json`, a working `.env`, a passing test suite, and one real job taken end to end.

**Branch:** `setup-command` (started from `main`). Do not push. Commits use the repo-local identity (KhushMody) and end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

**Design (decided):**
- `/setup` is a Claude Code project slash command: `.claude/commands/setup.md`, a prompt that interviews the user one topic at a time and writes their data files.
- A small deterministic checker, `python -m src.setup_check`, validates everything the interview writes, so a model-drafted file that is subtly wrong fails loudly instead of silently breaking the pipeline. The command runs it after each stage.
- Settings go in `data/config.json` (already built, `src/config.py`); the command never edits Python source.
- The user's own facts are never invented. The bullet bank is drafted from the resume the user supplies, and every number is confirmed by the user, because the fabrication check only protects them if the source numbers are real.
- Out of scope: hosted onboarding, a Python wizard, editing prompts or resume layout, the fixed scraper behavior listed in the README.

## Task 1: Setup checker (`src/setup_check.py`)

Files: create `src/setup_check.py`, `src/test_setup_check.py`.

`python -m src.setup_check [--companies]` prints one line per check and exits 0 only if all required checks pass; each failing line says exactly what to fix, in plain language (a non-programmer reads it). Never prints secret values.

Checks, each a small function returning `(ok, message)`:
1. `.env`: exists and `ANTHROPIC_API_KEY` is set and non-blank (print "set", never the value). `APIFY_API_KEY` optional: report "not set (optional)".
2. `data/profile.json`: valid JSON, has every key the code reads. Derive the required keys by reading the consumers (`src/rendering/renderer.py`, `src/fit_gate/gate.py` `candidate_summary`, `src/outreach/outreach.py`) and the example `data/profile.example.json`; do not guess. Placeholder detection: fail if values still equal the example's placeholders ("Your Name", "you@example.com", "Your University").
3. `data/bullet_bank.json`: valid JSON; roles and projects have the fields the generator and renderer read (read `src/generation/generator.py`, `src/rendering/renderer.py`, `gate.candidate_summary`); ids unique across the whole bank; `tier` in anchor/supporting/reserve; every bullet has at least one non-blank `resume_variants` entry; at least one role; placeholder detection (an id starting `example_`, or "Example Co"). Warn (not fail) if there are fewer than 3 bullets, or no anchor tier.
4. `data/config.json`: absent is fine ("using the author's defaults, see README"); present must load via `src.config.load_config` (report its ValueError text verbatim).
5. `data/target_companies.json`: valid JSON list; each entry has `name`, `ats` in greenhouse/lever/ashby, non-blank `token`; duplicates warn. With `--companies`, also call the real board fetch for each entry (use the existing function in `src/scraper/ats_clients.py`, one request each, catch every exception) and report "N postings" or "board not found, check the token". Network only with the flag.
6. Output format: `[ok]`, `[FIX]`, `[warn]` prefixes; a final summary line.
- TDD with pytest and `tmp_path`; the module takes a `root` directory parameter so tests never touch the real `data/`. Tests must pass whether or not the developer has their own data files.
- Style: match `src/config.py` (short docstring, sparse comments, stdlib only, no classes).

## Task 2: The `/setup` command (`.claude/commands/setup.md`)

Files: create `.claude/commands/setup.md`.

A prompt written for Claude, addressed to Claude, with a frontmatter `description`. It must:
- Open with what will happen and how long it takes, then work through stages in order, finishing each (including its check) before the next. After each stage run `./.venv/bin/python -m src.setup_check` (or the stage's part) and fix `[FIX]` lines before moving on.
- Stage 0, environment: confirm Python 3.11+, create `.venv`, `pip install -r requirements.txt pytest`, run the suite. Tell the user to put their Anthropic API key in `.env` themselves (copy `.env.example`); Claude must never ask for the key in chat, never print it, and never read the `.env` value back; verify only through the checker.
- Stage 1, profile: ask for the resume (pasted text or a file path) and the contact details; write `data/profile.json` from it, following `data/profile.example.json`.
- Stage 2, bullet bank: draft `data/bullet_bank.json` from the resume following the example: tiers, tags, two or three `resume_variants` per bullet. Then show the user EVERY number and tool name and ask them to confirm each one against reality; never invent a metric; leave `star_narrative` fields empty rather than fabricate. Explain in one sentence why (generation may only reword what is in the bank).
- Stage 3, job search settings: ask in plain language about target roles, seniority (years of experience, internships ok or not), US-only or not, work authorization (explain each of clearance, citizenship, no_sponsorship, phd in one phrase and ask which postings they must avoid), how many jobs per day (explain cost: roughly half a cent per job). Write only the keys that differ from defaults into `data/config.json` (use the keys in `data/config.example.json`; never edit Python files). Read back the result.
- Stage 4, companies: ask for target companies; find each one's job board (Greenhouse, Lever or Ashby) and token with web search or by fetching the company careers page, write `data/target_companies.json`, then run the checker with `--companies` and fix not-found entries. Say plainly that companies using other systems (Workday, custom sites) are not supported yet and can be added by pasting a posting link in the dashboard.
- Stage 5, first run: have the user paste one real job posting URL (or text saved to a file) and run it through `python main.py`, then show the resulting resume path and the requirement coverage; explain the human review gate. Then start the dashboard (`./.venv/bin/python dashboard.py`) and say where to open it.
- Stage 6, wrap-up: print what was created, what to run daily (`daily_run.py`, and the cron line from its docstring), the list of things still fixed in code (point to the README section), and that the fit gate can be calibrated later with `python -m src.fit_gate.calibrate sample`.
- Rules for the command itself: ask one topic at a time and wait; offer a default for every question; never overwrite an existing `data/*.json` without showing a diff and asking; never touch `.env` values, source files, or git (no commits, no pushes); do not read the author's files; no em-dashes in anything written into the user's files or said to them; if a step fails, show the checker line and fix or ask, never skip.

## Task 3: Docs and persona dry run

Files: edit `README.md` (a "Fastest way: run `/setup`" lead-in in Getting started, manual steps kept below it as the fallback), `docs/architecture.md` (add `src/setup_check.py` and the command), `docs/decisions.md` (dated 2026-10-26 entry: why a command plus a deterministic checker, what was rejected: a Python wizard, a hosted flow, letting Claude edit source).

Then a verification run (by the controller, via a fresh subagent playing a brand-new user, in a scratch clone of the branch under the scratchpad, never the real repo): follow `.claude/commands/setup.md` literally with a fabricated fictional resume (a made-up person, no real data), stub out only what needs a real API key (stop before Stage 5's LLM calls and report that), and report every place the instructions were ambiguous, wrong, or made the agent guess. Fix those in the command.

## Verification (every task)

`./.venv/bin/python -m pytest -q` passes in full (225 tests before this plan), each task commits separately, and no personal data or absolute local paths appear in the diff.
