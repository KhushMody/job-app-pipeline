# Cost Column Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Cost column in the dashboard showing each job's total cost, with a click-to-expand breakdown by stage, and a total-spend line for the current tab.

**Architecture:** A new `src/tracker/costs.py` holds a price table keyed by model and `job_costs()`, which reads `llm_usage` in one grouped query and prices it at page-load time. `dashboard.py` attaches each job's cost, and the template renders a native `<details>` expand with a plain list (not a nested table, because the dashboard's mobile CSS turns every `td` and `tr` into a block).

**Tech Stack:** Python 3, Flask and Jinja, SQLite, pytest (`.venv/bin/python -m pytest`).

**Spec:** `docs/superpowers/specs/2026-10-25-cost-column-design.md`

**Branch:** `cost-column` (started from `outreach`). Do not push. Commits use the repo-local identity (KhushMody) and end with the `Co-Authored-By` line shown in each commit command.

---

## Ground rules for every task

- Never run `dashboard.py` (the server), `daily_run.py`, `main.py`, the scraper, or anything that calls a real API. Tests use temp SQLite files and patched functions.
- `data/profile.json`, `data/bullet_bank.json` and `data/tracker.db` are private and gitignored. Never read them into tests, quote them, or commit them.
- No em-dashes in code, comments, docs or commit messages (check with `grep -c $'\xe2\x80\x94' <file>`).
- Match the surrounding code: short module docstrings that explain why, sparse comments, the style of `src/tracker/db.py` and `src/tracker/test_db.py`.

## File structure

| File | Change | Responsibility |
|---|---|---|
| `src/tracker/costs.py` | create | `PRICES`, `stage_cost`, `job_costs`, `format_usd` |
| `src/tracker/test_costs.py` | create | Unit tests for the above |
| `dashboard.py` | modify | Call `job_costs()`, attach `job["cost"]`, tab total, register the `usd` filter |
| `templates/index.html` | modify | Cost column, breakdown list, subtitle total, CSS |
| `test_dashboard.py` | modify | Patch `job_costs` in `_page`; rendering tests |
| `docs/architecture.md`, `docs/decisions.md`, `README.md`, the spec | modify | Docs |

## Task order and who runs it

| Task | Runs |
|---|---|
| 1. `costs.py` and tests | Implementer subagent |
| 2. Dashboard column | Implementer subagent |
| 3. Docs | Implementer subagent |
| 4. Check against real usage data (no server, no API) | Controller |

---

### Task 1: `costs.py` and tests

**Files:**
- Create: `src/tracker/costs.py`, `src/tracker/test_costs.py`

- [ ] **Step 1: Write the failing tests**

Create `src/tracker/test_costs.py`:

```python
"""Self-checks for per-job cost: temp SQLite files and synthetic usage rows,
no network and never data/tracker.db."""

import pytest

from src.tracker import db
from src.tracker.costs import PRICES, format_usd, job_costs, stage_cost


def _path(tmp_path) -> str:
    path = str(tmp_path / "t.db")
    db.init_db(path)
    return path


def test_stage_cost_formula():
    assert stage_cost("claude-sonnet-5", 1_000_000, 100_000, 0, 0) == pytest.approx(3.0)
    assert stage_cost("claude-haiku-5-5", 30_592, 1_707, 0, 2) == pytest.approx(0.0239127)
    assert stage_cost("claude-haiku-5-5", 0, 0, 1_000_000, 0) == pytest.approx(0.01)
    assert stage_cost("claude-future-9", 1, 1, 1, 1) is None


def test_job_costs_sums_calls_and_groups_by_stage_and_model(tmp_path):
    path = _path(tmp_path)
    db.log_usage("a_1", "parse", "claude-sonnet-5", 1_000_000, 0, db_path=path)
    db.log_usage("a_1", "parse", "claude-sonnet-5", 500_000, 0, db_path=path)
    db.log_usage("a_1", "fit_gate", "claude-haiku-5-5", 1_000_000, 0, cache_read_tokens=1_000_000, db_path=path)
    db.log_usage("b_2", "parse", "claude-sonnet-5", 100_000, 0, db_path=path)
    costs = job_costs(path)

    a = costs["a_1"]
    assert [s["stage"] for s in a["stages"]] == ["fit_gate", "parse"]
    parse = a["stages"][1]
    assert parse["calls"] == 2 and parse["input"] == 1_500_000 and parse["cost"] == pytest.approx(3.0)
    assert a["stages"][0]["cost"] == pytest.approx(0.11)
    assert a["total"] == pytest.approx(3.11) and a["complete"] is True
    assert costs["b_2"]["total"] == pytest.approx(0.2)


def test_searches_are_priced_and_reported(tmp_path):
    path = _path(tmp_path)
    db.log_usage("a_1", "outreach", "claude-haiku-5-5", 0, 0, db_path=path, web_searches=2)
    stage = job_costs(path)["a_1"]["stages"][0]
    assert stage["searches"] == 2 and stage["cost"] == pytest.approx(0.02)


def test_stage_order_is_fixed_and_unknown_stages_follow_alphabetically(tmp_path):
    path = _path(tmp_path)
    for stage in ("outreach", "zzz", "generate", "fit_gate", "aaa", "parse", "outreach_shorten"):
        db.log_usage("a_1", stage, "claude-haiku-5-5", 1, 1, db_path=path)
    assert [s["stage"] for s in job_costs(path)["a_1"]["stages"]] == [
        "fit_gate", "parse", "generate", "outreach", "outreach_shorten", "aaa", "zzz",
    ]


def test_unknown_model_is_flagged_and_left_out_of_the_total(tmp_path):
    path = _path(tmp_path)
    db.log_usage("a_1", "parse", "claude-sonnet-5", 1_000_000, 0, db_path=path)
    db.log_usage("a_1", "generate", "claude-future-9", 1_000_000, 0, db_path=path)
    job = job_costs(path)["a_1"]
    assert job["complete"] is False and job["total"] == pytest.approx(2.0)
    assert [s["cost"] for s in job["stages"]] == [pytest.approx(2.0), None]


def test_jobs_without_rows_are_absent_and_rows_without_a_slug_are_ignored(tmp_path):
    path = _path(tmp_path)
    db.log_usage(None, "calibration", "claude-haiku-5-5", 1, 1, db_path=path)
    db.log_usage("a_1", "parse", "claude-sonnet-5", 1, 1, db_path=path)
    assert list(job_costs(path)) == ["a_1"]


def test_missing_table_gives_an_empty_result(tmp_path):
    assert job_costs(str(tmp_path / "empty.db")) == {}


def test_format_usd():
    assert format_usd(0.0512) == "$0.051"
    assert format_usd(0) == "$0.000"
    assert format_usd(0.0001) == "<$0.001"
    assert format_usd(0.0239127, 4) == "$0.0239"
    assert format_usd(0.00005, 4) == "<$0.0001"
    assert format_usd(1.2345, 2) == "$1.23"
    assert format_usd(None) == "?"


def test_every_model_in_use_has_a_price():
    from src.fit_gate import gate
    from src.generation import generator
    from src.jd_parser import parser
    from src.outreach import outreach

    for module in (parser, generator, gate, outreach):
        assert module.MODEL in PRICES, f"{module.__name__}.MODEL has no entry in PRICES"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest src/tracker/test_costs.py -q`
Expected: collection error, `src.tracker.costs` does not exist.

- [ ] **Step 3: Implement `src/tracker/costs.py`**

```python
"""
Job Costs
=========
Input:  llm_usage (one row per model call: tokens, cache reads, web searches)
Output: per-job cost at list prices, with a breakdown by stage and model.

Computed when the dashboard loads, not stored, so correcting a price in
PRICES also corrects history. List prices, not the invoice: discounts and
credits are not reflected, and cache-write tokens are not logged (roughly
$0.0002 per fit-gate batch, so a small undercount).

Prices: Anthropic pricing page (fetched 2026-10-24). Sonnet 5 at the Sonnet
5.5 price, and cache reads at 0.1x input, follow the claude-api model
reference; verify both on the live pricing page.
"""

import sqlite3

from src.tracker.db import DB_PATH, get_conn

# USD per million tokens: (input, output, cache read). Update when a MODEL
# constant changes; test_costs.py fails if a model in use has no entry.
PRICES = {
    "claude-sonnet-5": (2.0, 10.0, 0.20),
    "claude-sonnet-5-5": (2.0, 10.0, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}
WEB_SEARCH_USD = 0.01  # $10 per 1,000 searches; result tokens are already in input_tokens
STAGE_ORDER = ["fit_gate", "parse", "generate", "outreach", "outreach_shorten"]


def stage_cost(model: str, input_tokens: int, output_tokens: int, cache_read_tokens: int, searches: int):
    """USD for a group of calls, or None when the model has no price."""
    price = PRICES.get(model)
    if price is None:
        return None
    inp, out, cache = price
    return (input_tokens * inp + output_tokens * out + cache_read_tokens * cache) / 1_000_000 + searches * WEB_SEARCH_USD


def _stage_key(stage: str):
    return (STAGE_ORDER.index(stage), "") if stage in STAGE_ORDER else (len(STAGE_ORDER), stage)


def job_costs(db_path: str = DB_PATH) -> dict:
    """{slug: {"total": USD over priced rows, "complete": False if any row has
    no price, "stages": [{stage, model, calls, input, output, cache_read,
    searches, cost}]}}. Jobs with no rows are absent. A DB error (e.g. an
    unmigrated DB) returns {}: cost display must never break the dashboard."""
    conn = None
    try:
        conn = get_conn(db_path)
        rows = conn.execute(
            "SELECT slug, stage, model, count(*) AS calls, sum(input_tokens) AS in_tok, "
            "sum(output_tokens) AS out_tok, sum(cache_read_tokens) AS cache_tok, sum(web_searches) AS searches "
            "FROM llm_usage WHERE slug IS NOT NULL GROUP BY slug, stage, model"
        ).fetchall()
    except sqlite3.Error:
        return {}
    finally:
        if conn:
            conn.close()

    jobs = {}
    for r in rows:
        job = jobs.setdefault(r["slug"], {"total": 0.0, "complete": True, "stages": []})
        cost = stage_cost(r["model"], r["in_tok"], r["out_tok"], r["cache_tok"], r["searches"])
        job["stages"].append({
            "stage": r["stage"], "model": r["model"], "calls": r["calls"], "input": r["in_tok"],
            "output": r["out_tok"], "cache_read": r["cache_tok"], "searches": r["searches"], "cost": cost,
        })
        if cost is None:
            job["complete"] = False
        else:
            job["total"] += cost
    for job in jobs.values():
        job["stages"].sort(key=lambda s: (_stage_key(s["stage"]), s["model"]))
    return jobs


def format_usd(value, decimals: int = 3) -> str:
    """$0.051. A value that would round to zero shows as <$0.001 so a real cost never reads as free."""
    if value is None:
        return "?"
    floor = 10 ** -decimals
    if 0 < value < floor:
        return f"<${floor:.{decimals}f}"
    return f"${value:.{decimals}f}"
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest src/tracker/test_costs.py -q`
Expected: 9 passed. Then the full suite: `.venv/bin/python -m pytest -q` (all pass).

- [ ] **Step 5: Commit**

```bash
git add src/tracker/costs.py src/tracker/test_costs.py
git commit -m "$(cat <<'EOF'
feat: add per-job cost calculation from llm_usage

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
EOF
)"
```

---

### Task 2: Dashboard column

**Files:**
- Modify: `dashboard.py`, `templates/index.html`, `test_dashboard.py`

The existing `_page` helper in `test_dashboard.py` patches `list_jobs` and `list_contacts`. Once `index()` calls `job_costs()`, an unpatched test would read the live `data/tracker.db`, so the helper must patch it too.

- [ ] **Step 1: Write the failing tests**

In `test_dashboard.py`, replace the `_page` helper with:

```python
def _page(jobs, tab="active", contacts=None, costs=None):
    with patch("dashboard.list_jobs", return_value=jobs), patch("dashboard.list_contacts", return_value=contacts or {}), \
            patch("dashboard.job_costs", return_value=costs or {}):
        return dashboard.app.test_client().get(f"/?tab={tab}").get_data(as_text=True)


def _cost(**over):
    cost = {
        "total": 0.0729, "complete": True,
        "stages": [
            {"stage": "parse", "model": "claude-sonnet-5", "calls": 1, "input": 1787, "output": 805,
             "cache_read": 0, "searches": 0, "cost": 0.0116},
            {"stage": "generate", "model": "claude-sonnet-5", "calls": 1, "input": 7023, "output": 2332,
             "cache_read": 0, "searches": 0, "cost": 0.0374},
            {"stage": "outreach", "model": "claude-haiku-5-5", "calls": 1, "input": 30592, "output": 1707,
             "cache_read": 0, "searches": 2, "cost": 0.0239},
        ],
    }
    cost.update(over)
    return cost
```

Append these tests:

```python
def test_cost_cell_shows_the_total_and_a_breakdown_by_stage():
    html = _page([_job()], costs={"acme_1": _cost()})
    assert '<details class="cost-detail">' in html and "$0.073" in html
    assert "claude-sonnet-5, 1 call, 1,787 in, 805 out" in html
    assert "claude-haiku-5-5, 1 call, 30,592 in, 1,707 out, 2 searches" in html
    assert "$0.0116" in html and "$0.0239" in html and "Total: $0.0729" in html


def test_job_without_cost_data_shows_a_dash_not_zero():
    html = _page([_job()])
    assert '<td data-label="Cost">&mdash;</td>' in html and "<details" not in html


def test_unpriced_stage_says_price_unknown_and_the_total_says_at_least():
    stages = [{"stage": "parse", "model": "claude-future-9", "calls": 1, "input": 10, "output": 5,
               "cache_read": 0, "searches": 0, "cost": None}]
    html = _page([_job()], costs={"acme_1": _cost(total=0.0116, complete=False, stages=stages)})
    assert "price unknown" in html and "at least $0.012" in html


def test_subtitle_shows_the_tabs_total_spend():
    jobs = [_job(), _job(id=2, slug="acme_2")]
    html = _page(jobs, costs={"acme_1": _cost(total=0.5), "acme_2": _cost(total=0.25)})
    assert "2 job(s), $0.75 spent" in html


def test_subtitle_total_says_at_least_when_any_cost_is_incomplete():
    jobs = [_job(), _job(id=2, slug="acme_2")]
    html = _page(jobs, costs={"acme_1": _cost(total=0.5), "acme_2": _cost(total=0.25, complete=False)})
    assert "2 job(s), at least $0.75 spent" in html


def test_subtitle_has_no_total_when_no_job_has_cost_data():
    assert "1 job(s)</p>" in _page([_job()])
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest test_dashboard.py -q`
Expected: the six new tests FAIL, and earlier tests error on the missing `dashboard.job_costs` patch target. That is expected before Step 3.

- [ ] **Step 3: Implement**

In `dashboard.py`:

Add after the `from src.tracker.db import (...)` import:

```python
from src.tracker.costs import format_usd, job_costs
```

After `app = Flask(__name__)` add:

```python
app.jinja_env.filters["usd"] = format_usd
```

In `index()`, after `contacts = list_contacts()` add `costs = job_costs()`. Inside the `for job in all_jobs:` loop, after the `job["contact"] = ...` line, add:

```python
        job["cost"] = costs.get(job["slug"])
```

After `jobs = [j for j in all_jobs if j["status"] in TABS[tab]]` add:

```python
    # Jobs with no usage rows add nothing: unknown is not free.
    costed = [j["cost"] for j in jobs if j["cost"]]
    tab_cost = sum(c["total"] for c in costed) if costed else None
    tab_cost_complete = all(c["complete"] for c in costed)
```

and add `tab_cost=tab_cost, tab_cost_complete=tab_cost_complete,` to the `render_template("index.html", ...)` call.

In `templates/index.html`:

1. Add CSS after the `.outreach-msg { ... }` rule:

```css
  .cost-detail summary { cursor: pointer; font-weight: 600; }
  .cost-list { list-style: none; margin: 0.4rem 0 0; padding: 0; font-size: 0.8rem; }
  .cost-list li { padding: 0.3rem 0; border-bottom: 1px solid var(--line); }
  .cost-list li:last-child { border-bottom: none; }
  .cost-amount { font-weight: 600; }
  .cost-total { margin-top: 0.3rem; font-size: 0.8rem; font-weight: 700; }
```

2. Subtitle: replace `<p class="subtitle">{{ jobs|length }} job(s)</p>` with:

```html
<p class="subtitle">{{ jobs|length }} job(s){% if tab_cost is not none %}, {% if not tab_cost_complete %}at least {% endif %}{{ tab_cost|usd(2) }} spent{% endif %}</p>
```

3. Header row: replace `<th>Fit</th><th>Resume</th>` with `<th>Fit</th><th>Cost</th><th>Resume</th>`.

4. Insert this cell between the Fit `</td>` and `<td data-label="Resume">`:

```html
  <td data-label="Cost">{% if job.cost %}
    <details class="cost-detail">
      <summary>{% if not job.cost.complete %}at least {% endif %}{{ job.cost.total|usd }}</summary>
      <ul class="cost-list">
        {% for s in job.cost.stages %}
        <li>
          <strong>{{ s.stage }}</strong> <span class="cost-amount">{% if s.cost is none %}price unknown{% else %}{{ s.cost|usd(4) }}{% endif %}</span>
          <span class="score-detail">{{ s.model }}, {{ s.calls }} call{{ '' if s.calls == 1 else 's' }}, {{ '{:,}'.format(s.input) }} in, {{ '{:,}'.format(s.output) }} out{% if s.cache_read %}, {{ '{:,}'.format(s.cache_read) }} cached{% endif %}{% if s.searches %}, {{ s.searches }} search{{ '' if s.searches == 1 else 'es' }}{% endif %}</span>
        </li>
        {% endfor %}
      </ul>
      <div class="cost-total">Total: {% if not job.cost.complete %}at least {% endif %}{{ job.cost.total|usd(4) }}</div>
    </details>
  {% else %}&mdash;{% endif %}</td>
```

The breakdown is a list, not a nested table: the page's mobile CSS sets `table, th, td, tr { display: block }`, which would break a nested table on phones. If the cell's markup does not match the neighbouring cells after you read them, adapt minimally and report it.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest -q`
Expected: all tests pass, including the earlier dashboard tests.

- [ ] **Step 5: Commit**

```bash
git add dashboard.py templates/index.html test_dashboard.py
git commit -m "$(cat <<'EOF'
feat: show per-job cost with a stage breakdown in the dashboard

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
EOF
)"
```

---

### Task 3: Docs

**Files:**
- Modify: `docs/architecture.md`, `docs/decisions.md`, `README.md`, `docs/superpowers/specs/2026-10-25-cost-column-design.md`

- [ ] **Step 1: `docs/architecture.md`**

Add a row to the components table, after the Outreach row:

```
| Cost | `src/tracker/costs.py` | Per-job cost from `llm_usage` at list prices (a table keyed by model), computed when the dashboard loads. The Cost column shows the total with a click-to-expand breakdown by stage; jobs with no usage rows show a dash. Update `PRICES` when a model or price changes. |
```

In the Dashboard row, add "cost column" to the list of what it shows. In "Where to look", add:

```
- Cost column design: `docs/superpowers/specs/2026-10-25-cost-column-design.md`
```

- [ ] **Step 2: `docs/decisions.md`**

Insert at the top, under the intro lines and above the first existing entry (newest first):

```markdown
## 2026-10-25: Cost shown per job, computed at page load from list prices
- **Decision:** The dashboard's Cost column sums `llm_usage` rows per job and prices them with a table in `src/tracker/costs.py`. A job with no usage rows shows a dash, not $0.
- **Why:** Per-job cost was invisible, and the usage log already records tokens and searches. Computing at read time means a corrected price fixes history, with no stored cost to migrate.
- **Limits:** Cache-write tokens are not logged (about $0.0002 per gate batch, estimate). The Sonnet 5 price and the cache-read rates are inferred from the model reference, not read from a price list (confidence medium). These are list prices, not the invoice.
- **Rejected:** Storing a cost per row (goes stale when prices change); a tokens-only column (dollars are what the owner asked for).
- **Spec:** `docs/superpowers/specs/2026-10-25-cost-column-design.md`
```

- [ ] **Step 3: `README.md`**

In the status checklist, directly after the `src/outreach/` entry, add:

```
- [x] Cost column in the dashboard -- per-job cost from `llm_usage` at list prices, with a
      click-to-expand breakdown by stage (`src/tracker/costs.py`)
```

- [ ] **Step 4: Spec status**

In the spec, change the `Status: draft for review` line to `Status: approved`.

- [ ] **Step 5: Check and commit**

Run: `grep -c $'\xe2\x80\x94' docs/architecture.md docs/decisions.md README.md docs/superpowers/specs/2026-10-25-cost-column-design.md`
Expected: 0 for each (report any pre-existing one, do not change it).

```bash
git add docs/architecture.md docs/decisions.md README.md docs/superpowers/specs/2026-10-25-cost-column-design.md
git commit -m "$(cat <<'EOF'
docs: add cost column to architecture, decisions, README, and spec

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
EOF
)"
```

---

### Task 4: Check against real usage data (controller)

No server and no API calls. This runs the new code on a copy of the live usage log and renders the page with Flask's test client, which only reads.

- [ ] **Step 1: Totals on a copy of the DB**

```bash
S=/private/tmp/claude-501/-Users-khushmody-Documents-Projects-job-app-pipeline/95f7c5d1-e9dd-4e6b-9edc-9fa3654caa83/scratchpad
cp data/tracker.db $S/cost-check.db
.venv/bin/python - <<EOF
from src.tracker.costs import job_costs
c = job_costs("$S/cost-check.db")
print(len(c), "jobs with usage")
print("sum of totals: \$%.4f" % sum(j["total"] for j in c.values()))
print("incomplete jobs:", sum(1 for j in c.values() if not j["complete"]))
EOF
```

Expected: about 15 jobs, sum of totals about $0.62, 0 incomplete. The hand calculation behind $0.62 (2026-10-25 usage): parse and generate on Sonnet 5 about $0.588, fit gate about $0.009, one outreach lookup $0.024. If more usage was logged since, the totals are higher; recompute from `SELECT model, sum(input_tokens), sum(output_tokens), sum(cache_read_tokens), sum(web_searches) FROM llm_usage GROUP BY model` and the prices in `costs.py`. Confidence is medium because the Sonnet 5 price is inferred.

- [ ] **Step 2: Render the page**

```bash
.venv/bin/python - <<EOF
import re
from unittest.mock import patch
import dashboard
from src.tracker.costs import job_costs

with patch("dashboard.job_costs", lambda: job_costs("$S/cost-check.db")):
    html = dashboard.app.test_client().get("/?tab=active").get_data(as_text=True)
print(re.search(r'<p class="subtitle">.*?</p>', html).group(0))
print("cost cells with a breakdown:", html.count('<details class="cost-detail">'))
print("price unknown present:", "price unknown" in html)
EOF
```

Expected: a subtitle such as `N job(s), \$X.XX spent`, a breakdown count equal to the number of active-tab jobs that have usage rows, and `price unknown present: False`. (This reads the live DB for the job list and contacts through the app's normal functions; it writes nothing.)

- [ ] **Step 3: Report to the user**

Report the aggregate against the hand calculation, say that the page renders, and tell the user to start the dashboard themselves (`python dashboard.py`) to look at the column and the expand on desktop and phone width. Do not start it. Note the merge order: `fit-gate`, `outreach`, then `cost-column`. Do not push.

---

## Self-review (done by the plan author)

- **Spec coverage:** formula, price table, stage order, unknown-model handling, DB-error fallback, slugless rows ignored (Task 1); column, `<details>` breakdown, dash for no data, `at least` and `price unknown`, tab total, rounding, `_page` patched so tests never read the live DB (Task 2); guard test that every `MODEL` has a price (Task 1); docs (Task 3). One deliberate deviation from the spec text: the breakdown is a list, not a table, because of the mobile CSS (the spec says the implementation checks the layout). Cache-write logging and backfill are non-goals and have no task.
- **Placeholders:** none. Task 4's expected numbers come from a stated hand calculation.
- **Names consistent across tasks:** `PRICES`, `WEB_SEARCH_USD`, `STAGE_ORDER`, `stage_cost`, `job_costs`, `format_usd`, the `usd` filter, `job["cost"]` with keys `total`, `complete`, `stages` and stage keys `stage, model, calls, input, output, cache_read, searches, cost`, template variables `tab_cost` and `tab_cost_complete`.
