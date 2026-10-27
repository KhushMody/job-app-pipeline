# Job Application Pipeline

Automated pipeline for tailoring resumes to job descriptions, built on a
structured "bullet bank" of my own experience (RAG-style retrieval +
constrained generation, same pattern as NorthStar/BrewParts).

## Getting started

**Fastest way: run `/setup`.** You need two things: Claude Code (the command-line tool from Anthropic; see
https://claude.com/claude-code for install steps) and an Anthropic API key (from console.anthropic.com).
Clone the repo, open a terminal in the folder, start Claude Code with `claude`, and type `/setup`. It
asks you questions in plain language and does the rest:

- checks the install
- builds your profile and bullet bank from your resume, and asks you to confirm every number
- asks about the jobs you want and your work-authorization situation
- finds the job boards for your target companies
- runs a health check on your files
- optionally runs one real job end to end

It never asks for your API key in chat (you paste it into `.env` yourself), never edits the code, and never
runs git. It supports Mac and Linux (on Windows, use WSL, the Linux terminal built into Windows). Expect
roughly 30 to 45 minutes, mostly spent confirming resume numbers (an estimate, not measured). It is safe to
stop and run `/setup` again; it picks up where it left off.

The manual steps below remain as the fallback. You can run `./.venv/bin/python -m src.setup_check` at any
time to see what is missing.

**Manual steps**

Needs Python 3.11+. Tested on a fresh clone (macOS, Python 3.13): install, then the test suite passes.

```bash
git clone <repo-url> && cd job-app-pipeline
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt pytest

cp .env.example .env                                    # then paste your ANTHROPIC_API_KEY
cp data/profile.example.json data/profile.json          # your name, contact, education, skills
cp data/bullet_bank.example.json data/bullet_bank.json  # your experience, see "The bullet bank" below
cp data/config.example.json data/config.json            # optional: defaults are the author's settings, edit to taste;
                                                        # typos give an error naming the file and key

./.venv/bin/python -m pytest -q                         # sanity check, no API calls
./.venv/bin/python dashboard.py                         # open the URL it prints (http://127.0.0.1:5000)
```

**First run, one job (cheapest way to see it work):** in the dashboard, paste a job posting URL into
the add-job box. It parses the posting, tailors a resume, and shows the result for review.

**Daily run:** `./.venv/bin/python daily_run.py` scrapes new postings, scores them, and tailors up to
`daily_cap` (15 by default) per run. Cost was about $0.005 per job for the author ($0.62 across 133 jobs, shown
per job in the dashboard cost column). Yours will vary with the size of your bullet bank.

**Optional extras**
- `APIFY_API_KEY` in `.env`: only for pasting LinkedIn links. Other URLs and the scraper work without it.
- LibreOffice (`soffice` on PATH): gives an exact one-page check on the rendered resume. Without it
  the renderer falls back to a conservative estimate.

### The bullet bank

`data/bullet_bank.json` is the source of truth. Generation may only reword what is in it, and every
number in a generated bullet is checked against it, so write each fact with a real, sourced metric.
Each bullet has a tier: `anchor` (strongest, used first), `supporting`, or `reserve` (niche, used
only on a strong match). Give each bullet two or three `resume_variants` with different emphasis.
Start from `data/bullet_bank.example.json`.

## Tailored to the author (change these for yourself)

This project was built around one person's job search. Most of the author's settings live in
`data/config.json` (optional, gitignored; start from `data/config.example.json`). Without that file
you get the author's settings. These are the places that encode them, in the order you are most
likely to need to change them:

| What | Where | Author's setting |
|---|---|---|
| Your experience and skills | `data/profile.json`, `data/bullet_bank.json` (both gitignored) | The author's own. The fit gate and outreach messages read the skills and bullet titles from here. |
| Target roles | `roles` in `data/config.json` | Software engineer, backend, AI/ML engineer, applied scientist |
| Seniority | `exclude_title_words`, `max_years_required` in `data/config.json` | Entry-level only: drops senior/staff/lead titles and internships, and drops postings asking for more than 3 years |
| Location | `us_only` in `data/config.json` | US-only |
| Companies | `data/target_companies.json` | A short list of ~10 (Greenhouse, Lever, Ashby boards). Add yours; the `application_cap` field on OpenAI mirrors their real application limit. |
| Work authorization | `skip_postings_that_require` in `data/config.json` (any of `clearance` = security clearance, `citizenship` = US citizenship required, `no_sponsorship` = the employer will not sponsor a work visa, `phd` = PhD required) | Postings that require a clearance or citizenship, refuse visa sponsorship, or require a PhD are skipped. **If those do not apply to you, remove them from the list, or you will lose valid jobs.** |
| Fit threshold | `fit_min` in `data/config.json` | 3 of 5. Calibrate against your own labels with `python -m src.fit_gate.calibrate sample` (see `docs/superpowers/specs/2026-10-24-fit-gate-design.md`). |
| Daily volume | `daily_cap` in `data/config.json` | 15 new jobs per run |
| Resume writing style | `resume_style.avoid` in `data/config.json` (punctuation to avoid: any of `em-dashes`, `semicolons`, `colons`; a misspelled value gives an error); the rest of `SYSTEM_PROMPT` in `src/generation/generator.py` | No em-dashes, semicolons, or colons in bullets; one page; before/after numbers may be re-expressed as an exact multiplier. Also has a rule for a special role named "Reserve roles (older / niche-fit, not continuous work history)", which only matters if your bank has a role with that exact name. |
| Resume layout | `src/rendering/renderer.py` | One-page `.docx` in the author's section order and formatting |
| Models and prices | `MODEL` constants in each stage, price table in `src/tracker/costs.py` | Sonnet for parse and generate, Haiku for the fit gate and outreach. If you change a model, add its price to `costs.py` or its cost shows as unknown. |

Matching has a ceiling: keyword lists match whole words (so "lead" does not match "leader"), and the
work-authorization rules in the scraper use fixed phrasing.

Still fixed in the scraper code, not in the config:
- Postings that tell new grads not to apply are always dropped (`NEW_GRAD_EXCLUDED_RE` in `src/scraper/scrape.py`).
- The SimplifyJobs feed is the New-Grad-Positions list, limited to the Software and Software Engineering categories (`src/scraper/simplify_client.py`), so it returns nothing for roles outside software. If you target mid-level or non-software roles, leave Simplify out or edit those two places.

Not hardcoded to the author: the scraper's ATS clients (Greenhouse, Lever, Ashby), the review gate, the tracker, and the
dashboard.

## Pipeline stages

```
data/target_companies.json (ATS)  ─┐
SimplifyJobs listings feed         ─┼─► src/scraper/  -- find + dedup new postings
                                    ┘        │
                                              ▼
raw JD text (data/raw_jds/)
    │
    ▼
src/fit_gate/        -- Haiku scores fit 1-5 on the raw posting; below 3 -> status low_fit, stop
    │                   (a gate error lets the job through and is flagged, never silent)
    ▼
src/jd_parser/       -- extract JD into structured schema (skills, seniority, responsibilities)
    │
    ▼
src/generation/       -- select + tailor bullets to JD terminology, anti-fabrication
    │                     validation, requirement-coverage mapping
    │                     + human review gate (review.py) -- nothing skips this
    ▼
src/rendering/         -- assemble + render to docx
    │
    ▼
data/resumes_generated/<slug>.docx
    │
    ▼
src/tracker/ + dashboard.py  -- status tracking (scraped -> tailored -> applied ->
                                 interviewing -> offer/rejected), resume download,
                                 per-job requirement-coverage view
```

`src/autofill/` is a placeholder for later -- browser-based application
autofill, kept separate since it's a different problem (form-filling, not
resume generation) with different dependencies (browser automation).

## Status

All stages below are built and have run end-to-end against real postings.

- [x] `data/bullet_bank.json` -- structured source-of-truth for experience/projects
- [x] `src/jd_parser/` -- LLM extraction into structured schema (skills, seniority, responsibilities, etc.)
- [x] `src/generation/` -- LLM selection + tailoring against the bullet bank in one call
      (bank is small enough to fit in one prompt, no separate retrieval index),
      local regex fabrication check, requirement-coverage mapping
- [x] `src/generation/review.py` -- human review gate (interactive or auto-approve mode);
      non-negotiable, nothing reaches rendering without passing through here
- [x] `src/rendering/` -- renders approved bullets to a one-page `.docx` resume
- [x] `src/scraper/` -- pulls junior-friendly SWE/backend/AI roles (0-2 yrs) from:
  - Greenhouse / Lever / Ashby company boards (`data/target_companies.json`)
  - SimplifyJobs' New-Grad-Positions feed (`src/scraper/simplify_client.py`)
- [x] `src/tracker/` + `dashboard.py` -- Flask + SQLite app: status tracking,
      resume download, notes, and a per-job requirement-coverage page
- [x] `daily_run.py` -- daily entry point: scrape all sources -> tailor each new
      posting -> update tracker; meant to run via cron
- [x] `src/fit_gate/` -- cheap Haiku fit score before generation; `daily_cap` in `data/config.json` is 15 by default
- [x] `src/outreach/` -- dashboard "Find contact" button: one Haiku call with web search finds a
      recruiter or hiring-team contact and drafts a message of at most 200 characters to copy
      (never sent; names are checked against the search results)
- [x] Cost column in the dashboard -- per-job cost from `llm_usage` at list prices, with a
      click-to-expand breakdown by stage (`src/tracker/costs.py`)
- [ ] `src/autofill/` -- not started, deprioritized

## Decisions made (and why)

- **Human review gate is non-negotiable.** No generated resume reaches
  `data/resumes_generated/` without passing through `src/generation/review.py`.
  Auto-review mode still exists for unattended daily runs, but it *drops*
  (doesn't silently ship) any bullet that fails the fabrication check.
- **Honest framing over keyword stuffing.** Generation is constrained to never
  add claims, metrics, or tools not present in the source bullet bank entry.
  A local regex pass (not another LLM call) flags any number in a generated
  bullet that isn't traceable to its source variant -- numbers are the
  cheapest fabrication risk to catch mechanically.
- **Local-first, no hosted infra.** No vector DB service; the bullet bank is
  small enough that one LLM call does selection + tailoring together instead
  of maintaining a separate retrieval index.
- **Requirement coverage is two different questions, not one.** `generator.py`
  tracks both: (1) `uncovered_requirements` -- is anything in the *whole bank*
  a genuine miss for this JD (a bank-content gap), and (2) `requirement_coverage`
  -- of what actually got *selected* onto this resume, which requirement does
  each bullet address (a this-resume-specific view, filtered to bullets that
  survived the fabrication check). The dashboard's coverage page renders (2);
  only a hard bank gap shows up under (1). Built because manually eyeballing
  JD vs. resume to check this was error-prone and didn't scale.
- **Scraper caps and rounds-robins across companies** so one company with a
  lot of listings can't drain the whole daily cap before others get a look.
- **SimplifyJobs integration fetches page text only for title-plausible
  listings.** The feed itself (`listings.json`, ~20k entries) has no JD body
  text -- only ~1k are `active` + Software-category, and only those whose
  title clears the same junior-friendly regex the ATS scraper uses get an
  actual page fetch. Fetching every active listing's page would be slow and
  mostly wasted on titles that'd get rejected anyway.
- **Generic page-scrape text needs its own sanitization**, distinct from the
  ATS clients' JSON APIs (which return clean HTML `content` fields). Fixed a
  real bug here: `_strip_html` stripped tags but not `<script>`/`<style>`
  *contents*, so a JS-heavy careers page (e.g. Google's) could dump >1MB of
  embedded page-state JSON into what the pipeline treated as JD text. Now
  strips those blocks first, and `simplify_client.py` gates fetched text to a
  200-20,000 char range -- below that usually means a JS-shell page with no
  server-rendered content, above it usually means leftover noise, either way
  not worth an LLM parse call.
- **Rejected HackerRank's open-sourced ATS (`interviewstreet/hiring-agent`)
  as a resume-scoring benchmark.** It's real and its rubric is public, but it
  scores GitHub/OSS presence over JD-fit, and has a documented reliability
  problem (identical resumes scoring 66-99 on the same rubric). A benchmark
  that disagrees with itself isn't a benchmark; our own requirement-coverage
  check already answers the "does this resume fit this JD" question more
  directly.
- **Dashboard redesigned** with a warm cream/terracotta theme, status-colored
  left-border accent per row, and no new dependencies (plain CSS/inline JS).

## Open threads / next up

- **Backfill `requirement_coverage` for already-generated resumes.** Only
  jobs generated after this feature landed have it; older `generated_bullets/*.json`
  files render an empty (but non-erroring) coverage page. Re-running
  generation for each old slug costs one LLM call apiece -- not yet done.
- **Bullet bank gap analysis vs. deep-systems JDs (from Sep 9 session).**
  Assessed the bank against six technical domains (C/C++/Rust, distributed
  algorithms/MPI/NCCL, Linux systems programming, computer architecture,
  system development, complexity analysis) for an OpenAI systems-heavy JD.
  Bank is Python/product-systems-centric; strong on end-to-end system
  development, documented gaps in the other five. Decision on whether to
  backfill bullets or reposition is conditional on how heavily a specific
  target JD weights those gaps -- not yet resolved for a concrete role.
- **`src/autofill/`** -- still deprioritized, no work started.

## More documentation

- `docs/architecture.md` -- diagram and component table (update with every component change)
- `docs/decisions.md` -- dated decisions and rejected alternatives
- `docs/superpowers/specs/` and `docs/superpowers/plans/` -- design specs and implementation plans
