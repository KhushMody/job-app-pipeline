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
