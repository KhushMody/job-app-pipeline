# Architecture

Update this file in the same change that adds or moves a component.

```mermaid
flowchart LR
  ATS[ATS boards<br/>Greenhouse, Lever, Ashby] --> scrape
  Simplify[SimplifyJobs feed] --> scrape
  daily[daily_run.py] --> scrape[scrape.py<br/>filter, dedup, cap 15]
  scrape --> raw[raw_jds/ + seen_jobs.json]
  daily --> gate[fit_gate<br/>Haiku on raw text]
  bank[bullet_bank.json<br/>profile.json] --> gate
  gate --> api[Anthropic API]
  gate -->|score 3 or more, or gate error| parser[jd_parser]
  gate -->|score below 3| db[(tracker.db)]
  parser --> gen[generator]
  gen --> review[review gate]
  review --> render[renderer]
  render --> out[resumes_generated/]
  daily --> db
  gate --> db
  dash[dashboard.py] --> db
```

## Components

| Component | Where | Job |
|---|---|---|
| Scraper | `src/scraper/` | Fetch postings from ATS boards and the Simplify feed, apply regex filters, dedup, cap at `DAILY_CAP` (15) per run. No model calls, no fees. |
| Fit gate | `src/fit_gate/` | One Haiku call per scraped posting: score 1 to 5 against a compact candidate summary. Below `FIT_MIN` (3) the job becomes `low_fit` and stops. Any gate failure lets the job through and records `fit_result = 'gate_error'`. |
| JD parser | `src/jd_parser/` | Posting text to structured JSON. |
| Generator | `src/generation/` | Select and tailor bullets from the bullet bank, with a numbers-based fabrication check. |
| Review gate | `src/generation/review.py` | Human or auto approval; nothing skips it. |
| Renderer | `src/rendering/` | One-page docx from approved bullets. |
| Tracker | `src/tracker/db.py` | SQLite: `jobs` (status, fit fields), `contacts`, `llm_usage` (tokens per model call). |
| Dashboard | `dashboard.py` | Flask UI: statuses, notes, resumes, gate badge, Low Fit tab. |

## Where to look

- Why the gate exists and how it scores: `docs/superpowers/specs/2026-10-24-fit-gate-design.md`
- Decisions and rejected alternatives: `docs/decisions.md`
- Measured cost: `SELECT stage, model, SUM(input_tokens), SUM(output_tokens), SUM(cache_read_tokens) FROM llm_usage GROUP BY stage, model;`
- Calibration: `python -m src.fit_gate.calibrate sample`, label the CSV, then `run`. `run` makes real, billed Haiku calls (about 20).
