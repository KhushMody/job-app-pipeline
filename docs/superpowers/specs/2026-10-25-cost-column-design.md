# Cost column: design

Date: 2026-10-25
Status: approved

## Goal

Show what each job cost to run in the dashboard: a Cost column with the job's
total, and a click-to-expand breakdown by stage. Costs come from the token
counts already logged in `llm_usage`, priced at list prices.

## Background

`llm_usage` (added with the fit gate, extended with `web_searches` for
outreach) has one row per model call: slug, stage, model, input, output and
cache-read tokens, searches. Stages today: `fit_gate`, `parse`, `generate`,
`outreach`, `outreach_shorten`. The log was added on 2026-10-24, so only jobs
processed since then have rows (15 of 133 jobs when this was written).

Measured from the log on 2026-10-25 (computed here from the logged tokens and
the prices below; verify by running the token query in `docs/architecture.md` and applying the prices, or by calling `job_costs()`):

| Stage | Model | Cost per call |
|---|---|---|
| parse | Sonnet 5 | about $0.012 |
| generate | Sonnet 5 | about $0.037 |
| fit_gate | Haiku 5.5 | about $0.0006 |
| outreach | Haiku 5.5 | $0.024 (one call, 2 searches) |

## Non-goals

- Storing a cost per row. Cost is computed when the page loads, so a corrected
  price fixes history.
- Budgets, alerts, or reconciliation with the Anthropic invoice.
- Logging cache-write tokens (see Known limits).
- Backfilling jobs processed before usage logging existed.

## Decisions (from brainstorming, 2026-10-25)

| Question | Decision |
|---|---|
| Where it shows | A Cost column; the cell shows the job total |
| Breakdown | Native `<details>` expand in the cell: one row per stage, plus a total. No JavaScript. |
| Job with no usage rows | A dash (`&mdash;`, as the other cells use), not `$0.00` (unknown is not free) |
| Prices | A small table in code, keyed by model name |
| When computed | At page load from `llm_usage`, not stored |
| Extra | The line under the tab title also shows total spend for that tab's jobs |

## Cost formula

For one `llm_usage` row, prices per million tokens:

```
cost = input_tokens x input price
     + output_tokens x output price
     + cache_read_tokens x cache-read price
     + web_searches x $0.01
```

| Model | Input | Output | Cache read |
|---|---|---|---|
| `claude-sonnet-5`, `claude-sonnet-5-5` | $2 | $10 | $0.20 |
| `claude-haiku-5-5` | $0.10 | $0.50 | $0.01 |

Web search is $10 per 1,000 searches; the result tokens it adds are already in
`input_tokens`. Thinking tokens are billed as output and are already in
`output_tokens`.

A job's cost is the sum over its rows. The breakdown groups rows by stage and
model.

## Components

### `src/tracker/costs.py` (new)

- `PRICES`: model name to `(input, output, cache_read)` USD per million tokens.
- `WEB_SEARCH_USD = 0.01`.
- `job_costs(db_path=DB_PATH) -> dict`: one grouped query,
  `SELECT slug, stage, model, count(*), sum(input_tokens), sum(output_tokens),
  sum(cache_read_tokens), sum(web_searches) FROM llm_usage WHERE slug IS NOT
  NULL GROUP BY slug, stage, model`. Returns `{slug: {"total": float,
  "complete": bool, "stages": [row, ...]}}`. Each stage row has `stage`,
  `model`, `calls`, `input`, `output`, `cache_read`, `searches`, `cost`
  (`None` when the model has no price). `complete` is false when any row is
  unpriced; `total` then covers priced rows only.
- Stage order is fixed: `fit_gate`, `parse`, `generate`, `outreach`,
  `outreach_shorten`; any other stage follows alphabetically.
- A DB error (missing table or column on an unmigrated DB) returns `{}`: cost
  display must never break the dashboard, like `log_usage`.
- Jobs with no rows are absent from the result.

### `dashboard.py` and `templates/index.html` (changed)

- `index()` calls `job_costs()` once and sets `job["cost"]` (or `None`).
- A **Cost** column after Fit. With data: `<details><summary>$0.051</summary>`
  and a plain list, one item per stage (stage, dollars, then model, calls, tokens
  in and out, cache reads, searches), with a total line. A list, not a nested
  table, because the mobile CSS makes table elements block-level. An unpriced
  stage shows "price unknown" and the summary reads `at least $X`; a job where
  every stage is unpriced reads "price unknown", and the tab line "cost unknown".
  Without data: a dash.
- Display rounding: totals to 3 decimals, `<$0.001` below that; breakdown rows
  to 4 decimals.
- The subtitle line becomes `N job(s), $X.XX spent` for the tab's jobs with
  known cost (jobs with no data add nothing). Hidden when no job in the tab
  has cost data.
- The implementation checks how the Fit and Outreach cells and the mobile
  `data-label` layout are rendered before choosing the exact markup.

## Known limits

- Cache-write tokens are not logged, so costs undercount slightly: the first
  gate call in a 5-minute window writes a cached prefix of about 1.5K tokens at
  a 1.25x premium, roughly $0.0002.
- Jobs processed before 2026-10-24 have no data and show a dash.
- Costs use list prices. Discounts or credits on the account are not
  reflected; the Anthropic Console usage page is the authority.

## Testing

Unit tests with a temp SQLite file and synthetic rows, no network:
- The formula for a Sonnet row, a Haiku row, cache reads, and searches.
- Rows for the same job are summed; the breakdown groups by stage and model.
- Stage order is fixed, unknown stages follow alphabetically.
- An unknown model gives `cost=None`, `complete=False`, and a total over the
  priced rows only.
- A job with no rows is absent; rows with no slug are ignored.
- A missing `llm_usage` table returns `{}`.
- Guard: every `MODEL` constant used in the repo (`jd_parser.parser`,
  `generation.generator`, `fit_gate.gate`, `outreach.outreach`) has an entry
  in `PRICES`, so changing a model without a price fails the suite.

Dashboard tests (patch `dashboard.job_costs`; the existing `_page` helper gets
the same patch so tests never read the live DB):
- The cell shows the total and the breakdown rows.
- A job with no data shows a dash.
- An unpriced stage shows "price unknown" and `at least`.
- The subtitle shows the tab's total, and hides it when no data.

## Provenance and confidence

- Prices: Anthropic pricing page, fetched 2026-10-24 (Sonnet 5.5 $2 / $10,
  Haiku 5.5 $0.10 / $0.50, web search $10 per 1,000).
- Sonnet 5 at $2 / $10 is inferred (confidence medium): the model reference in
  the claude-api skill says Sonnet 5.5 has "the same prices" as Sonnet 5.
- Cache-read rates use the documented rule of about 0.1x input (the same
  reference, `shared/prompt-caching.md`); a Haiku-specific figure was not seen
  (confidence medium).
- Verify all prices at the live pricing page; the `PRICES` table is the one
  place to correct them.

## Documentation produced with the change

- This spec.
- `docs/architecture.md`: a Cost row in the components table and a mention in
  the dashboard row.
- `docs/decisions.md`: prices in code and cost computed at read time.
- `README.md`: the cost column in the status list.

## Build order

1. `costs.py` and tests
2. Dashboard column, breakdown, subtitle total, and tests
3. Docs

## Open items

- Branch: `cost-column`, started from `outreach` because both change
  `dashboard.py` and `templates/index.html`. Merge order: `fit-gate`, then
  `outreach`, then `cost-column`.
- The price table must be updated whenever a `MODEL` constant changes; the
  guard test catches a missing entry but not a stale price.
