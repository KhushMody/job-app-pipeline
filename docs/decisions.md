# Decisions

One entry per decision, newest first: what, why, what we rejected.

## 2026-10-26: Guided `/setup` command plus a deterministic checker
- **Decision:** Onboarding is a Claude Code project command (`.claude/commands/setup.md`) that interviews the user and writes their data files, backed by `python -m src.setup_check`, a plain-Python checker that validates `.env` and `data/*.json` with `[ok]`, `[warn]` and `[FIX]` lines. The bullet bank is drafted in chat and written only after the user confirms every number and tool name. Work-authorization answers are written as an explicit `"skip_postings_that_require": []` when none apply.
- **Why:** A model drafts the user's files, so a checker is needed to catch what the model gets subtly wrong; its checks were tuned to what the code actually reads. A wrong number in the bank would end up on real applications, so the user confirms each one before anything is saved. Leaving `skip_postings_that_require` out keeps all four of the author's rules on and silently discards jobs the user could get, so "none" must be written as an empty list.
- **Rejected:** A Python wizard (more code to maintain, and weaker at reading a free-form resume); a hosted onboarding flow (user data would leave their machine and it needs hosting); letting Claude edit source files (a setup should never change the code); per-stage checkers (one checker that covers every stage is simpler and catches cross-file problems).
- **Limits:** Mac and Linux only (WSL on Windows). Only Greenhouse, Lever and Ashby boards are found. `data/target_companies.json` is tracked in git, so a user's list can clash with a later `git pull`. The dry run used a fictional user and stopped before paid API calls, so the first-job step is untested end to end.

## 2026-10-26: Per-user settings in `data/config.json`
- **Decision:** Search settings (roles, title exclusions, years limit, US-only, work-authorization skips, fit threshold, daily cap, resume punctuation style) moved from Python constants into an optional, gitignored `data/config.json`, loaded once by `src/config.py`. Missing file or keys fall back to defaults.
- **Why:** Several people will tailor this tool and some are not programmers, so it should be a data file edit. Typos must be errors, not silent no-ops, so unknown keys and wrong types raise an error naming the file and key. Defaults reproduce the author's behavior, and the fit-gate rubric and generator system prompt are byte-identical to before at default config (tests pin the builders' default output to main's original hashes, and check that the module-level `RUBRIC` and `SYSTEM_PROMPT` come from those builders, so at default config they match main too), so prompt caching and gate calibration are unaffected.
- **Rejected:** A setup wizard (more code than a documented example file, and goes stale); putting prompts in config (prompt wording stays in code, only the rules it names are configurable).
- **Limits:** Keyword lists match whole words; the scraper's work-authorization phrasing is fixed.

## 2026-10-25: Cost shown per job, computed at page load from list prices
- **Decision:** The dashboard's Cost column sums `llm_usage` rows per job and prices them with a table in `src/tracker/costs.py`. A job with no usage rows shows a dash, not $0.
- **Why:** Per-job cost was invisible, and the usage log already records tokens and searches. Computing at read time means a corrected price fixes history, with no stored cost to migrate.
- **Limits:** Cache-write tokens are not logged (about $0.0002 per gate batch, estimate). The Sonnet 5 price and the cache-read rates are inferred from the model reference, not read from a price list (confidence medium). These are list prices, not the invoice.
- **Rejected:** Storing a cost per row (goes stale when prices change); a tokens-only column (dollars are what the owner asked for).
- **Spec:** `docs/superpowers/specs/2026-10-25-cost-column-design.md`

## 2026-10-25: Outreach is an on-demand button, never automatic or sent
- **Decision:** A "Find contact" button per dashboard row runs one lookup and shows a message to copy. Nothing is sent and the daily run does not look anyone up.
- **Why:** Each lookup costs real money (estimate about $0.03 to $0.05; `llm_usage` will measure it) and most scraped jobs will never be applied to. The user chooses which jobs are worth it.
- **Rejected:** A lookup for every tailored job in `daily_run.py` (about 15 lookups a day for jobs that may never be applied to); a CLI only (no dashboard integration).
- **Spec:** `docs/superpowers/specs/2026-10-25-outreach-design.md`

## 2026-10-25: Haiku with basic web search, names verified in code
- **Decision:** `claude-haiku-5-5` with the basic `web_search_20250305` tool, at most 3 searches. A contact counts only if its two-word name appears as whole words in the text of the search result whose URL is its profile URL, and the profile and source URLs are http(s) URLs from the results (the stored URLs are the results' own). A search where every result is an error is saved as `error`, not `not_found`.
- **Why:** Cheapest option that can search; the basic tool avoids the code-execution caller that the newer versions default to. Haiku 5.5 web search support: `capabilities.server_tools.web_search.supported = true`, checked 2026-10-25 with the Models API. Public search often misses LinkedIn profiles, so `not_found` is an expected outcome and shows a LinkedIn search link instead.
- **Rejected:** Sonnet with search (about 2 to 3 times the cost, estimate); no search at all (leaves the finding to the user).

## 2026-10-25: Greeting is built in code, not by the model
- **Decision:** The model writes only the message body. Code adds `Hi <first name>, ` for a verified contact and `Hi [Name], ` otherwise, and enforces 200 characters over the whole message with one rewrite call, never truncation. A body that starts with a greeting is an error, and a rewrite that is empty or cut off is an error.
- **Why:** An unverified name then cannot appear in the greeting (a claimed name is also scrubbed from the body, but a name the model mentions on its own cannot be detected, so the prompt forbids names in the body), and the limit is checked on exactly what the user copies.

## 2026-10-25: Remove `src/recruiter_finder/`
- **Decision:** Deleted the package (commit 9ed787e). It held only a Playwright config file (`mcp_agent.config.yaml`) and no code.
- **Why:** Driving a logged-in LinkedIn browser raises account and terms-of-service problems. `src/outreach/` replaces the plan with public web search.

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
