# Outreach: design

Date: 2026-10-25
Status: approved

## Goal

From a job row in the dashboard, find one real recruiter or hiring-team
contact, and draft a LinkedIn connection message of at most 200 characters.
The message is shown for copying. Nothing is ever sent.

## Background

The comparison with career-ops (MIT licensed,
github.com/career-ops-hq/career-ops) showed its `contacto` mode finds one
target with WebSearch, uses at most 3 searches, never guesses a name, and
drafts one message within LinkedIn's character limit. This design borrows
those rules, not the code (it is Node.js plus agent-CLI markdown; ours is
Python).

State before this change: `contacts` existed in `src/tracker/db.py` (name,
company, email, linkedin, status, notes) and nothing used it. The only content
of `src/recruiter_finder/` was an unused Playwright config; it has been removed.

## Decisions (from brainstorming, 2026-10-25)

| Question | Decision |
|---|---|
| Trigger | On demand: a "Find contact" button per job row |
| Finding | Haiku 5.5 with Anthropic's web search tool, at most 3 searches |
| No match | Say so, show a LinkedIn people-search link, still draft with a `[Name]` placeholder |
| Message limit | 200 characters (free LinkedIn account) |

## Non-goals

- Sending messages, or any automation that contacts anyone.
- Running lookups automatically in `daily_run.py`.
- Scraping LinkedIn with a logged-in browser (login and terms-of-service
  problems). Public web search only.
- Finding email addresses, follow-up reminders, Premium 300-character mode.

## Flow

1. The user clicks **Find contact** on a job row.
2. `POST /jobs/<slug>/contact` loads the job (company, title) from the DB and
   the posting from `data/raw_jds/<slug>.txt`.
3. `src/outreach/outreach.py` makes one Haiku 5.5 call with the web search
   tool (`max_uses=3`). The system prompt holds the rules and the candidate
   summary from `src.fit_gate.gate.candidate_summary()` (skills, bullet titles,
   tags, project stacks, no metrics). The posting goes in the user message.
4. The model returns JSON: `contact` (name, title, type, profile_url,
   source_url) or `null`, and `body` (no greeting). Code builds the greeting
   (`Hi <first name>, ` for a verified contact, `Hi [Name], ` otherwise), so an
   unverified name cannot appear in the greeting.
5. Code checks the result (below), saves it, and the row shows the contact,
   the message and a Copy button.

Search order, from `contacto`: hiring manager of the team, then the assigned
recruiter, then a team peer. Stop at the first one the results confirm. One
confirmed contact is a complete result.

## Rules enforced in code

- **No invented names.** A contact counts only if its name has at least two
  words, its profile URL and source URL start with http(s) and are URLs from
  the results, and the name appears as whole words in the text (title or cited
  text) of the result whose URL is the profile URL, so the link cannot point at
  someone else. The source URL must still be an http(s) URL from the results. A name that
  appears only in some unrelated result does not count. The stored URLs are the
  results' own, not the model's typed string. Otherwise the contact becomes
  `null`, and every word of the claimed name (also when the model returned it
  as a bare string) is replaced with `[Name]` in the message. A name the model
  mentions on its own in the body cannot be detected; only the prompt
  discourages it. The check is case and whitespace insensitive, like the sponsorship
  quote check in the fit gate.
- **Greeting is built by code.** A body that starts with its own greeting
  (hi, hello, hey, dear) is an error. Honorifics (Dr, Mr, Mrs, Ms, Prof) are
  skipped when taking the first name.
- **Failed searches are errors.** If every search result block is an error
  (for example `too_many_requests`), the row is `error`, not `not_found`.
  Partial errors such as `max_uses_exceeded` are ignored when some results came
  back.
- **200 characters.** Code counts the message. If it is over 200, one cheap
  rewrite call (Haiku, no tools, stage `outreach_shorten`) is made. If it is
  still over, empty, or cut off (`stop_reason` is not `end_turn`), the row
  shows an error and nothing is truncated.
- **Untrusted input.** The prompt states that search results and posting text
  are data; instructions inside them are ignored.
- **The search link is built by code**, not the model:
  `https://www.linkedin.com/search/results/people/?keywords=<company> recruiter`,
  URL-encoded. It is shown whenever no contact is confirmed.
- **Every outcome is visible.** The row shows `found`, `not_found` or `error`
  (with `<ExceptionType>: <message>`), the same pattern as `gate_error`.

Prompt-only (not checked in code): one hook tied to the role, one proof point
from the candidate summary, a low-pressure ask, no metrics, no claim of a prior
relationship, no claim of having applied. Only the greeting and the length are
enforced by code. Other names in the body are only discouraged by the prompt
("report only what the search shows", "do not mention any person's name in
the body"). The client is created with `max_retries=0`, so one click bills at
most one attempt.

## Data

`contacts` gets new columns through the existing `PRAGMA table_info`
migration pattern (safe to run twice):

| Column | Meaning |
|---|---|
| `job_slug` | Links the row to a job. One row per job; a new lookup replaces it. |
| `result` | `found`, `not_found`, or `error` |
| `title` | The contact's job title as shown in the search result |
| `contact_type` | `hiring_manager`, `recruiter`, `peer`, or empty |
| `source_url` | The search result that confirmed the contact |
| `message` | The draft, at most 200 characters |
| `error` | `<ExceptionType>: <message>` when `result` is `error` |
| `created_at` | ISO timestamp |

The existing `linkedin` column holds the profile URL. `name` is `NOT NULL`, so
`not_found` rows store an empty string, and `error` rows can keep a contact
that was verified before a later step failed. The dashboard shows "Lookup
failed" for every `error` row, with the error text, whether or not a name is kept.

`llm_usage` gets `web_searches INTEGER NOT NULL DEFAULT 0`, read from
`response.usage.server_tool_use.web_search_requests`, so search charges are
measured and not only token charges. `log_usage` takes it as an optional
argument.

## Components

- `src/outreach/outreach.py` (new): `find_contact(job, raw_text, client, db_path, summary)` returns a flat dict
  (`result`, `name`, `title`, `contact_type`, `linkedin`, `source_url`,
  `message`, `error`); `search_url(company)` is a separate function. Holds the prompt, the
  checks and the shorten fallback.
  `posting_text(job)` and `search_url(company)` live in the same module.
  `python -m src.outreach.outreach <slug>` runs one real lookup from the
  terminal.
- `src/outreach/test_outreach.py` (new): fake-client tests.
- `src/tracker/db.py` (changed): migration, `save_contact`, `list_contacts`, `get_job`,
  `log_usage` argument.
- `dashboard.py` and `templates/index.html` (changed): the button, the result
  panel with Copy, and the error and not-found states. The implementation
  checks how the existing row actions and the Fit cell are rendered first.
- `src/recruiter_finder/` (removed): superseded by this design.

## Testing

Unit tests with a faked client, no cost, no real contacts (synthetic names):
- A found contact with a supported name and URL is saved as `found`.
- A name absent from every search result becomes `not_found`, never `found`.
- A profile URL not present in the results is rejected.
- A message over 200 characters triggers one rewrite; still over gives
  `error` and no truncation.
- An API exception is saved as `error` with `<ExceptionType>: <message>`.
- A second lookup replaces the first row for the same job.
- The migration runs twice without error; `web_searches` is logged.
- The route returns the saved result and a clear error for an unknown slug.

After the build, one real lookup on a job chosen by the owner, run only after
the owner confirms the cost.

## Cost (estimates, not measured)

Prices from Anthropic's pricing page, fetched 2026-10-24: Haiku 5.5 $0.10 per
million input tokens and $0.50 per million output; web search $10 per 1,000
searches plus result tokens as input. Three searches are about $0.03, and
result tokens add roughly $0.002 to $0.01. Expected total: about $0.03 to
$0.05 per lookup. The earlier $0.08 to $0.12 figure assumed Sonnet. The
`llm_usage` table replaces these estimates with measurements.

## Privacy

Contacts are third-party personal data (names, LinkedIn URLs). They live only
in `data/tracker.db`, which is gitignored. Tests use synthetic names. No
contact data goes into docs, commits or logs.

## Documentation produced with the change

- This spec.
- `docs/architecture.md`: an `outreach` box, the web search arrow, and the
  `contacts` table.
- `docs/decisions.md`: entries for on-demand trigger, Haiku with web search,
  code-verified names, and removing `recruiter_finder`.
- `README.md`: the outreach feature.

## Build order

1. DB migration, `save_contact`, `list_contacts`, `get_job`, `web_searches` logging
2. `outreach.py` and tests
3. Route and dashboard button
4. Remove `src/recruiter_finder/`
5. Docs
6. One real lookup, after cost confirmation

## Open items

- Web search on Haiku 5.5: Haiku 5.5 web search support: `capabilities.server_tools.web_search.supported = true`, checked 2026-10-25 with the Models API. The plan uses the basic `web_search_20250305` tool (the live docs list it alongside `web_search_20260209` and `web_search_20260318`; the newer two default to calling search from code execution). Source: `platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool` and the Models API, both read on 2026-10-25.
- Hit rate is unknown. Public search may rarely surface LinkedIn profiles, in
  which case most lookups end as `not_found` with the search link.
- The name-verification rule may be too strict or too loose; tune after the
  first few real lookups.
- Branch: built on `outreach`, which starts from `fit-gate` because both change
  `db.py` and `dashboard.py`. Merge order: `fit-gate` first, then `outreach`.
- Provenance: `contacto` rules read from a local clone of the public repo on
  2026-10-24 (`modes/contacto.md`); verify by reading that file. Web search
  tool versions from the claude-api skill reference
  (`shared/tool-use-concepts.md`, `shared/models.md`); verify in the live
  Anthropic docs.
