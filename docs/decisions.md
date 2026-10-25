# Decisions

One entry per decision, newest first: what, why, what we rejected.

## 2026-10-24: Fit gate before resume generation
- **Decision:** Score each scraped posting with Haiku before parse and generate; skip scores below 3 (`FIT_MIN`).
- **Why:** Generation costs about 50 times what a gate call costs (estimates; see `llm_usage` for measured numbers), and the pipeline previously tailored a resume for every posting that passed regex filters.
- **Rejected:** Scoring the parsed JD (every job pays for the parse first); a shadow-mode rollout (the labelled calibration set is the safeguard instead).
- **Spec:** `docs/superpowers/specs/2026-10-24-fit-gate-design.md`

## 2026-10-24: Gate errors let the job through, visibly
- **Decision:** If the gate fails (API error, bad JSON, invalid score), the job continues through the pipeline and is stored with `fit_result = 'gate_error'`, shown as an amber badge in the dashboard.
- **Why:** A gate outage must not silently drop postings, and a pass-through must not look like a pass.

## 2026-10-24: Explicit no-sponsorship statements are a hard blocker
- **Decision:** The gate forces score 1 when the posting explicitly refuses visa sponsorship or requires US work authorization without sponsorship, or requires clearance or citizenship, and the model quotes the sentence verbatim (code verifies the quote is in the posting).
- **Why:** These make an application unwinnable regardless of skills. Silence about sponsorship is not a blocker. The quote must be at least 12 characters and contain a sponsorship, clearance or citizenship keyword; code review found this necessary because an empty or trivial quote would otherwise skip good jobs.

## 2026-10-24: DAILY_CAP raised from 10 to 15
- **Decision:** The cap now bounds cheap gate calls instead of expensive resume generations; revisit after a week of measured pass rates.
- **Rejected:** Keep 10 (rejected jobs would use up slots); two separate caps (needs a pending status for passers beyond the resume cap; extra code for now).

## 2026-10-24: Borrow career-ops prompts, not its code
- **Decision:** Adapt the scoring rubric from career-ops (`modes/oferta.md`) into our own prompt. Do not run its scanner or import its modules.
- **Why:** career-ops is Node.js plus agent-CLI markdown modes; ours is Python. Running both would mean two dedup histories, two configs and two runtimes. MIT license permits reuse with attribution (noted in `src/fit_gate/gate.py`).
- **Rejected:** Replacing our pipeline with career-ops (our bullet-bank resume generation with fabrication checks and a review gate has no equivalent there); using its full 83 KB `oferta.md` as a prompt (about 20K tokens per call).
- **Deferred:** Recruiter outreach adapted from its `contacto` mode (separate spec); more companies on existing ATS types (config only); a Node scanner subprocess.

## 2026-10-24: Keep personal data out of git
- **Decision:** `data/profile.json` and `data/bullet_bank.json` are gitignored; `*.example.json` files document the schema. Commits use the personal GitHub identity, set per repo.
