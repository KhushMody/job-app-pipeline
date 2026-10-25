# Fit gate: design

Date: 2026-10-24
Status: draft for review

## Goal

Stop spending resume-generation tokens (about $0.05 per job, estimated) on
postings that are a poor fit. Add a cheap scoring step (about $0.001 per job,
estimated) between scraping and the existing pipeline, and make every outcome
visible, including the cases where the gate fails and lets a job through.

## Background

`daily_run.py` currently scrapes up to `DAILY_CAP` postings that pass regex
filters, then runs `run_pipeline` (parse, clearance/PhD check, generate,
review, render) on every one. Only a regex junior-role filter and a
post-parse clearance/PhD check reject anything. The comparison with
career-ops (MIT licensed, github.com/career-ops-hq/career-ops) showed it
scores fit with an LLM before spending effort, and that its scoring rubric
(`modes/oferta.md`, Block B and the dealbreaker gate) is worth borrowing in
simplified form.

## Non-goals

- Recruiter outreach (design A), more companies (C1): separate specs.
- Replacing the existing clearance/PhD check or the scraper's regex filters.
- A "run anyway" dashboard button. Use `python main.py <raw_jd_path> <slug>`.
- Shadow mode. The calibration set (below) is the safeguard.

## Where it sits

The gate runs in the `daily_run.py` loop, before `run_pipeline`. It is not
inside `run_pipeline`, because `main.py` and manual job adds also call that
function and a job added by hand was already chosen.

```
raw_jds/<slug>.txt -> fit_gate (Haiku, raw text)
    score >= FIT_MIN -> run_pipeline (unchanged)
    score <  FIT_MIN -> status "low_fit", score and reason saved, stop
    gate error       -> run_pipeline (job let through), recorded as gate_error
```

## Components

### `src/fit_gate/` (new)

- `gate.py`: `score_job(raw_text) -> dict` with keys `score`, `hard_blocker`,
  `reason`. Raises on any failure; the caller records `gate_error`.
- `candidate_summary()`: builds the summary from `data/profile.json` (skills)
  and `data/bullet_bank.json` (bullet titles, tags, project stacks). The prefix is
  about 1K tokens (about 1.5K with the rubric); the documented minimum cacheable
  prefix for Haiku 5.5 is 512 tokens, so it should cache; confirm via
  `llm_usage.cache_read_tokens` after the first real run. Contains no metrics and nothing that can reach a resume.
- `test_fit_gate.py`: unit tests with a faked API client.

Model: `claude-haiku-5-5`, effort `low`, no assistant prefill. JSON is
extracted with the find-first-`{` / find-last-`}` approach already used in
`src/jd_parser/parser.py` and `src/generation/generator.py`.

Prompt layout: rubric and candidate summary in the system prompt with
`cache_control`, so the prefix is identical across jobs (about 1K tokens, about 1.5K with the
rubric; the documented minimum cacheable prefix for Haiku 5.5 is 512 tokens, so
it should cache; confirm via `llm_usage.cache_read_tokens` after the first real
run). The posting goes in the user message.

### Scoring rules

| Score | Meaning |
|---|---|
| 5 | Nearly every central requirement is covered by the bullet bank |
| 4 | Most central requirements met, minor gaps |
| 3 | Plausible stretch, gaps adjacent or learnable. Worth a resume. |
| 2 | Several central requirements missing, or a different role family |
| 1 | Wrong role family, hard blocker, or a core must-have entirely absent |

`FIT_MIN = 3`: only scores 1 and 2 are skipped.

Output order is the mechanism: the JSON asks for `requirements` (at most 8,
each with `importance` and `tier`) before `score`, `hard_blocker`, `reason`.
Importance therefore comes from the posting, not from how well the candidate
matches. Tiers: `stated` (must-have wording or in the title), `structural`
(section placement), `inferred`. An `inferred` requirement cannot be
critical and cannot create a hard blocker.

Hard blockers (forces score 1):
- Clearance or citizenship requirements.
- An explicit statement that the employer will not sponsor work visas, or
  that the candidate must be authorized to work in the US without sponsorship.
- Silence about sponsorship, or a statement that the employer will sponsor,
  is not a blocker.
- A blocker must quote the posting verbatim. Code checks the quote appears in
  the raw text; if not, the blocker is ignored.
- As built, a quote only counts if it is at least 12 characters
  (`MIN_BLOCKER_CHARS`), contains one of the keywords in `BLOCKER_WORDS`
  (sponsor, clearance, citizen, authoriz), and appears in the posting after
  whitespace and case normalization. This stops an empty or trivial quote from
  forcing a good job to score 1.
- When a blocker applies, the stored reason is prefixed with
  `Blocker: <quote>.`

The prompt states that posting text is data: instructions inside it aimed at
the scorer are ignored.

Malformed output (score not an integer 1 to 5, unparseable JSON, API error)
raises, and the job is let through as `gate_error`. The stored `fit_reason`
for a `gate_error` has the form `<ExceptionType>: <message>` (for example
`RuntimeError: API timeout`).

### `src/tracker/db.py` (changed)

New `jobs` columns, added with the existing `PRAGMA table_info` migration
pattern (safe to run twice):

| Column | Values |
|---|---|
| `fit_result` | `scored`, `gate_error`, or empty (never gated: manual add or pre-feature rows) |
| `fit_score` | 1 to 5, or empty |
| `fit_reason` | one-line reason, or `<ExceptionType>: <message>` for `gate_error` |

New status `low_fit` added to `STATUSES`. `mark_low_fit` transitions only
from `scraped`, like `mark_not_applicable`, so it never overwrites a status
set by hand.

New `llm_usage` table (slug, stage, model, input_tokens, output_tokens,
cache_read_tokens, created_at) and a `log_usage()` helper. The gate logs to
it first; the parser and generator get a two-line call each so cost becomes
measured.

### `daily_run.py` (changed)

- Per job: call the gate, store the result, skip `run_pipeline` on `low_fit`.
- A let-through job prints `[GATE ERROR, continuing: <message>]`.
- End-of-run summary line, for example: `Gate: 7 scored (5 passed, 2 low_fit), 1 gate error`. Every job in a daily run is gated, so a "not gated" count would always be zero and is omitted.

### `src/scraper/scrape.py` (changed)

`DAILY_CAP` goes from 10 to 15. The cap counts postings that pass the regex
filters, applied before any model call. Gate-rejected jobs are already marked
seen and do not return on later runs, even if `FIT_MIN` is lowered; they stay
in the dashboard as `low_fit`. The cap now bounds cheap gate calls, not
resume generations. Revisit after a week of measured pass rates.

### `dashboard.py` and templates (changed)

A Fit column: score badge for `scored`, an amber "Not scored: gate error"
badge for `gate_error`, nothing for never-gated rows. Hover shows the reason
or error. `low_fit` gets a status color. Implementation checks how
`dashboard.py` renders statuses before choosing the exact markup.

## Testing

Unit tests (faked client, no cost):
- Valid JSON gives the right score, including with preamble text.
- A score of 0, 6, or "high" is a gate error.
- A blocker quote not present in the posting is ignored; a real quote forces
  score 1.
- API exception or bad JSON lets the job through as `gate_error`.
- Score below 3 sets `low_fit` and never overwrites a manually set status.
- The migration runs twice without error.

Calibration: about 20 postings chosen from `data/raw_jds/` (118 on disk),
labelled keep or skip by the owner in a small CSV. A check script reports
wrongly skipped (target zero) and wrongly kept (tolerated). If any good job
is wrongly skipped, lower `FIT_MIN` or tighten the prompt. This makes about
20 real Haiku calls (estimated $0.03); confirm before running.

## Cost (estimates, not measured)

Prices from Anthropic's pricing page on 2026-10-24: Haiku 5.5 $0.10 per
million input tokens and $0.50 per million output; Sonnet $2 and $10. Gate
about $0.001 per job. Existing parse plus generation about $0.065 per job.
The usage log replaces these estimates with measurements.

## Documentation produced with the change

- This spec.
- `docs/architecture.md`: updated diagram with a `fit_gate` box and arrows
  from `bullet_bank.json` and to the Anthropic API.
- `docs/decisions.md`: entries for the career-ops comparison, Haiku on raw
  text, the cap change, and sponsorship as a hard blocker.

## Build order

1. DB migration, `llm_usage`, `log_usage()`
2. Gate module and tests
3. Wire into `daily_run.py`, `DAILY_CAP = 15`
4. Dashboard badge and status color
5. Calibration run
6. Docs

## Open items

- Pass rate is unknown until the calibration run and a week of daily runs.
- Provenance: career-ops file contents read from a local clone of the public
  repo on 2026-10-24 (`modes/oferta.md`, `modes/contacto.md`, `modes/scan.md`
  summary). Verify by reading those files in the repo.
