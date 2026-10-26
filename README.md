# Job Application Pipeline

Automated pipeline for tailoring resumes to job descriptions, built on a
structured "bullet bank" of my own experience (RAG-style retrieval +
constrained generation, same pattern as NorthStar/BrewParts).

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
- [x] `src/fit_gate/` -- cheap Haiku fit score before generation; `DAILY_CAP` is 15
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
- First-time setup: copy `data/profile.example.json` to `data/profile.json` and `data/bullet_bank.example.json` to `data/bullet_bank.json`, then fill them in.
