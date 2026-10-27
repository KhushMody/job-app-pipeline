# Architecture

Update this file in the same change that adds or moves a component.

```mermaid
flowchart LR
  ATS[ATS boards<br/>Greenhouse, Lever, Ashby] --> scrape
  Simplify[SimplifyJobs feed] --> scrape
  daily[daily_run.py] --> scrape[scrape.py<br/>filter, dedup, daily cap]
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
  dash --> outreach[outreach<br/>Haiku + web search<br/>on demand]
  bank --> outreach
  outreach --> api
  outreach --> db
```

## Components

| Component | Where | Job |
|---|---|---|
| Config | `src/config.py` | Loads `data/config.json` (optional, gitignored) over built-in defaults that match the author's settings. Unknown keys and wrong types raise an error naming the file and key. Read by the scraper, fit gate, generator and `main.py`. |
| Setup command | `.claude/commands/setup.md` | Claude Code project command (`/setup`). Interviews a new user in plain language and writes their own `data/profile.json`, `data/bullet_bank.json`, `data/config.json` and `data/target_companies.json`, then runs the checker and, with permission, one real job. The bullet bank is written only after the user confirms every number. Never asks for the API key in chat, edits source files or changes git. Mac and Linux only. |
| Setup checker | `src/setup_check.py` | `python -m src.setup_check [--companies]`. Validates `.env` and the `data/*.json` files and prints `[ok]`, `[warn]` or `[FIX]` lines in plain language; exits 0 only when there is no `[FIX]`. `--companies` also contacts each company's job board once (the only network use). No model calls, no fees. |
| Scraper | `src/scraper/` | Fetch postings from ATS boards and the Simplify feed, apply regex filters, dedup, cap at `daily_cap` (15 by default) per run. No model calls, no fees. |
| Fit gate | `src/fit_gate/` | One Haiku call per scraped posting: score 1 to 5 against a compact candidate summary. Below `fit_min` (3 by default) the job becomes `low_fit` and stops. Any gate failure lets the job through and records `fit_result = 'gate_error'`. |
| JD parser | `src/jd_parser/` | Posting text to structured JSON. |
| Generator | `src/generation/` | Select and tailor bullets from the bullet bank, with a numbers-based fabrication check. |
| Review gate | `src/generation/review.py` | Human or auto approval; nothing skips it. |
| Renderer | `src/rendering/` | One-page docx from approved bullets. |
| Tracker | `src/tracker/db.py` | SQLite: `jobs` (status, fit fields), `contacts` (one outreach row per job), `llm_usage` (tokens and `web_searches` per model call). |
| Dashboard | `dashboard.py` | Flask UI: statuses, notes, resumes, gate badge, Low Fit tab, cost column. |
| Outreach | `src/outreach/` | On demand from a dashboard button: one Haiku call with web search (at most 3) finds one recruiter or hiring-team contact and drafts a message of at most 200 characters for copying. A contact is kept only if its two-word name appears as whole words in the text of the search result at its profile URL, and the profile and source URLs are http(s) URLs from the results (the stored URLs are the results' own). Saved as one `contacts` row per job (`found`, `not_found` or `error`). A search where every result is an error, a body that starts with a greeting, or a rewrite that is empty or cut off is saved as `error`. Nothing is ever truncated or sent. |
| Cost | `src/tracker/costs.py` | Per-job cost from `llm_usage` at list prices (a table keyed by model), computed when the dashboard loads. The Cost column shows the total with a click-to-expand breakdown by stage; jobs with no usage rows show a dash. Update `PRICES` when a model or price changes. |

## Where to look

- Why the gate exists and how it scores: `docs/superpowers/specs/2026-10-24-fit-gate-design.md`
- Decisions and rejected alternatives: `docs/decisions.md`
- Measured cost: `SELECT stage, model, SUM(input_tokens), SUM(output_tokens), SUM(cache_read_tokens), SUM(web_searches) FROM llm_usage GROUP BY stage, model;`
- Calibration: `python -m src.fit_gate.calibrate sample`, label the CSV, then `run`. `run` makes real, billed Haiku calls (about 20).
- Outreach design: `docs/superpowers/specs/2026-10-25-outreach-design.md`. One real lookup from the terminal (real, billed call): `python -m src.outreach.outreach <slug>`.
- Cost column design: `docs/superpowers/specs/2026-10-25-cost-column-design.md`
