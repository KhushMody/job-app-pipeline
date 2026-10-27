
"""
Generation
==========
Input:  parsed JD (from jd_parser) + data/bullet_bank.json
Output: tailored bullet text, rewritten to mirror the JD's terminology/emphasis

Selection used to be a separate embedding+BM25 retrieval step, but the bank is
small (personal bullet bank, ~25 entries) and fits entirely in one prompt --
so an LLM call does selection and tailoring together instead of maintaining a
hybrid search index for a corpus this size.

Constraints (non-negotiable, given fabrication risk):
- The LLM prompt must explicitly forbid adding claims, metrics, or tools not
  present in the source bullet.
- Run a validation pass after generation: flag any number or known tool/tech
  term appearing in the generated bullet that wasn't in its source bullet.
  This is a local regex check, not an LLM call -- numbers and tool names are
  exactly the fabrication risk that's cheap to catch without another API round trip.
"""

import json
import os
import re

from anthropic import Anthropic
from dotenv import load_dotenv
from src.config import CONFIG
from src.tracker.db import log_response_usage

load_dotenv()

MODEL = "claude-sonnet-5"

HERE = os.path.dirname(os.path.abspath(__file__))
BANK_PATH = os.path.join(HERE, "..", "..", "data", "bullet_bank.json")

_SYSTEM_PROMPT = """You tailor resume bullets to a specific job description.

You will be given a candidate's full bullet bank (grouped by role/project, each
bullet with a tier of anchor/supporting/reserve) and a structured job description.

Select and tailor bullets for this JD:
- Include every role at least once EXCEPT the one literally named "Reserve
  roles (older / niche-fit, not continuous work history)" -- that one is a
  grab-bag of old/niche bullets that were never part of the real employment
  history, so only include a bullet from it if it's a strong, specific match
  for this JD. Every other role represents real continuous employment; an
  employment history with one of those missing looks like an unexplained
  gap, so give each at least one bullet even if it's a weak match.
- Beyond that floor, be generous: this is a one-page resume and a
  downstream step trims automatically if the final render runs long, so
  select every bullet that's a genuine match rather than stopping early.
  Err toward including a bullet if you're unsure, not excluding it.
- For experience bullets: prefer anchor, use supporting to cover requirements
  anchors don't address, and only use reserve for a strong, specific
  niche-skill match -- employer sections have limited space, so weak
  bullets there cost room a stronger one could use.
- For projects: the anchor/supporting/reserve tier does NOT gate inclusion.
  A projects section is supplementary breadth, not competing for scarce
  space the way a single employer's bullet list is -- the bank only has a
  handful of projects total, so include ALL of them unless one is a
  genuinely poor fit for this JD, regardless of its tier. A downstream step
  trims automatically if the page runs long, so under-selecting projects
  just leaves blank space on the page for no benefit.
- Prioritize required_skills, then preferred_skills/responsibilities.
- For each selected bullet, choose or lightly adapt one of its existing
  resume_variants to mirror the JD's terminology and emphasis.
- Do NOT invent, adjust, or add any number, metric, tool, technology, or
  outcome that is not already present in that bullet's source resume_variants.
  Rewording and re-emphasizing is fine; adding new facts is not.
- When a source variant states a clear before/after pair (e.g. "8 hours to
  2 hours", "25 to 50 campaigns"), prefer expressing it as the multiplier or
  percentage exactly derived from those two numbers when it reads more
  impactful than restating both raw numbers (e.g. "a 4x reduction in
  runtime", "cut latency by 75%"). The derived figure must be the exact
  arithmetic result of two numbers actually in the source, never rounded to
  a punchier-sounding figure or estimated -- this is re-expressing verified
  data, not adding a new claim.
- Keep tailored_text close to the length of the source resume_variant you
  adapted -- this is a one-page resume, every extra word costs space. Do NOT
  append an explanatory clause about why the bullet is relevant (e.g. "-- a
  pattern applicable to X" or "-- demonstrating Y"); the reader draws that
  connection themselves. Reword in place, don't add a tail.
@@HOUSE_STYLE@@

Also check requirement coverage: for each string in required_skills, note
whether ANY bullet in the bank (selected or not) substantively addresses it --
not just a keyword/tag match, but real semantic overlap. List the ones with
no real coverage anywhere in the bank in uncovered_requirements. This is a
signal that the bank itself is missing relevant experience for this JD, not
a tailoring problem -- so judge it against the whole bank, not just what you
chose to include.

Separately, for every required_skill AND preferred_skill, list which of the
SELECTED bullets (by id, from the bullets array you're producing) actually
address it on the resume -- semantic match, not keyword match. A requirement
can be covered by zero, one, or multiple bullets. This is different from
uncovered_requirements: that one checks the whole bank regardless of what got
selected, this checks only what a reader of the final resume would actually
see. Output this as requirement_coverage.

Output ONLY a single valid JSON object, no preamble, no markdown fences:
{
  "bullets": [
    {"id": string, "tier": string, "source": string, "tailored_text": string}
  ],
  "uncovered_requirements": [string],
  "requirement_coverage": [
    {"requirement": string, "covered_by": [string]}
  ]
}
"""


AVOID = CONFIG["resume_style"]["avoid"]


def _build_system_prompt(avoid) -> str:
    """Fill the House style bullet from resume_style.avoid; no marks, no bullet."""
    if not avoid:
        return _SYSTEM_PROMPT.replace("\n@@HOUSE_STYLE@@", "")
    names = avoid[0] if len(avoid) == 1 else " or ".join(avoid) if len(avoid) == 2 else ", ".join(avoid[:-1]) + ", or " + avoid[-1]
    return _SYSTEM_PROMPT.replace("@@HOUSE_STYLE@@", f"""- House style: do NOT use {names} anywhere in
  tailored_text. Rewrite as separate sentences or join with a comma/"and"
  instead of reaching for that punctuation.""")


SYSTEM_PROMPT = _build_system_prompt(AVOID)


def load_bank(bank_path: str = BANK_PATH) -> dict:
    """
    Load bullet_bank.json trimmed to what the LLM needs for selection+tailoring
    (drops star_narrative/notes -- interview prep detail, not resume-relevant).
    Skips in_progress_not_resume_ready entries -- not shippable yet.
    """
    with open(bank_path) as f:
        bank = json.load(f)

    def trim(entry, default_source):
        return {
            "id": entry["id"],
            "tier": entry.get("tier", "supporting"),
            "source": entry.get("company", default_source),
            "title": entry.get("title", ""),
            "tags": entry.get("tags", []),
            "resume_variants": entry.get("resume_variants", []),
        }

    roles = []
    for role in bank.get("roles", []):
        default_source = role.get("company", role.get("role", "unknown"))
        roles.append({
            "role": role.get("role"),
            "company": role.get("company"),
            "bullets": [trim(b, default_source) for b in role.get("bullets", [])],
        })

    projects = [trim(p, "project") for p in bank.get("projects", [])]

    return {"roles": roles, "projects": projects}


def _source_variants_by_id(bank: dict) -> dict:
    variants = {}
    for role in bank["roles"]:
        for b in role["bullets"]:
            variants[b["id"]] = b["resume_variants"]
    for p in bank["projects"]:
        variants[p["id"]] = p["resume_variants"]
    return variants


NUMBER_RE = re.compile(r"\d[\d,.%x]*")

_DASH_RE = re.compile(r"\s*(?:--|[–—])\s*")


def _declutter_punctuation(text: str) -> str:
    """
    Mechanical backstop for the em-dash/semicolon/colon house style -- the
    system prompt already forbids these, but a rare stylistic constraint is
    exactly the kind of instruction an LLM occasionally ignores, so collapse
    any that slip through to a comma rather than relying on the prompt alone.
    Only the marks in resume_style.avoid are touched.
    """
    marks = ";" * ("semicolons" in AVOID) + ":" * ("colons" in AVOID)
    if "em-dashes" in AVOID:
        text = _DASH_RE.sub(", ", text)
    if marks:
        text = re.sub(rf"\s*[{marks}]\s*", ", ", text)
    text = re.sub(r",\s*,", ",", text)
    return re.sub(r"\s+,", ",", text).strip(" ,")


def _as_float(token: str) -> float | None:
    try:
        return float(re.sub(r"[,%xX]", "", token))
    except ValueError:
        return None


def _is_derived_multiplier(token: str, source_values: list) -> bool:
    """
    A generated "4x" is supported if it's the ratio of two numbers actually
    in the source variants (e.g. "8 hours to 2 hours" -> 4x), even though
    "4x" itself never appears verbatim in the source text -- this is the
    validator's counterpart to the system prompt's multiplier-framing
    instruction, so that reframing verified numbers isn't mistaken for
    inventing a new one. 5% relative tolerance absorbs rounding either side.
    """
    if not token.lower().endswith("x"):
        return False
    n = _as_float(token)
    if n is None:
        return False
    return any(
        b > 0 and a != b and abs(a / b - n) < max(0.05 * n, 0.05)
        for a in source_values for b in source_values
    )


def validate_no_fabrication(source_variants: list, generated_text: str) -> dict:
    """
    Flag any number in generated_text that doesn't appear in ANY of the
    bullet's source resume_variants (or isn't a multiplier cleanly derived
    from two numbers that do). Catches the highest-risk fabrication
    (invented metrics) without a second LLM call.
    """
    source_numbers = set()
    for variant in source_variants:
        source_numbers.update(NUMBER_RE.findall(variant))
    source_values = [v for v in (_as_float(n) for n in source_numbers) if v is not None]

    generated_numbers = NUMBER_RE.findall(generated_text)
    unsupported = [
        n for n in generated_numbers
        if n not in source_numbers and not _is_derived_multiplier(n, source_values)
    ]

    return {"ok": not unsupported, "unsupported_numbers": unsupported}


def generate_bullets(parsed_jd: dict, bank_path: str = BANK_PATH, model: str = MODEL, slug: str = None) -> dict:
    """
    Select + tailor bullets for a parsed JD in one LLM call. Returns
    {"bullets": [{id, tier, source, tailored_text, validation}], "uncovered_requirements": [str]}.
    """
    bank = load_bank(bank_path)
    source_variants = _source_variants_by_id(bank)

    client = Anthropic()  # reads ANTHROPIC_API_KEY from env

    user_content = json.dumps({
        "bullet_bank": bank,
        "job_description": {
            "company": parsed_jd.get("company"),
            "role_title": parsed_jd.get("role_title"),
            "seniority_signal": parsed_jd.get("seniority_signal"),
            "required_skills": parsed_jd.get("required_skills", []),
            "preferred_skills": parsed_jd.get("preferred_skills", []),
            "responsibilities": parsed_jd.get("responsibilities", []),
            "domain_context": parsed_jd.get("domain_context"),
            "notable_signals": parsed_jd.get("notable_signals", []),
        },
    })

    response = client.messages.create(
        model=model,
        max_tokens=8000,
        thinking={"type": "disabled"},  # deterministic selection/rewrite task, not worth burning budget on
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_content}],
    )

    log_response_usage(slug, "generate", model, response)
    text = "".join(block.text for block in response.content if block.type == "text")
    # See jd_parser/parser.py -- slice the outermost {...} rather than
    # anchoring to fence markers, since a stray preamble sentence before the
    # fence makes a start-anchored regex fail to strip anything.
    start, end = text.find("{"), text.rfind("}")
    cleaned = text[start:end + 1] if start != -1 and end != -1 else text.strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as e:
        raise ValueError(f"Model did not return valid JSON. Raw response:\n{text}") from e

    results = []
    for item in parsed.get("bullets", []):
        if item["id"] not in source_variants:
            # Model invented an id not present in the bank -- drop rather than
            # accept, since review/render need to look up the real source bullet.
            continue
        variants = source_variants[item["id"]]
        tailored_text = _declutter_punctuation(item["tailored_text"])
        results.append({
            **item,
            "tailored_text": tailored_text,
            "validation": validate_no_fabrication(variants, tailored_text),
        })

    kept_ids = {b["id"] for b in results}
    requirement_coverage = [
        {"requirement": rc["requirement"], "covered_by": [i for i in rc.get("covered_by", []) if i in kept_ids]}
        for rc in parsed.get("requirement_coverage", [])
    ]

    return {
        "bullets": results,
        "uncovered_requirements": parsed.get("uncovered_requirements", []),
        "requirement_coverage": requirement_coverage,
    }


GENERATED_DIR = os.path.join(HERE, "..", "..", "data", "generated_bullets")


def generate_and_save(parsed_jd: dict, output_slug: str, bank_path: str = BANK_PATH, model: str = MODEL) -> str:
    """
    Generate bullets and save {"bullets": [...], "uncovered_requirements": [...]}
    to data/generated_bullets/<output_slug>.json, ready for review.py to pick
    up. Returns the path written to.
    """
    result = generate_bullets(parsed_jd, bank_path=bank_path, model=model, slug=output_slug)

    os.makedirs(GENERATED_DIR, exist_ok=True)
    output_path = os.path.join(GENERATED_DIR, f"{output_slug}.json")

    with open(output_path, "w") as f:
        json.dump(result, f, indent=2)

    if result["uncovered_requirements"]:
        print("  [NO BANK COVERAGE for these required_skills -- consider adding a bullet, or accept the gap]")
        for req in result["uncovered_requirements"]:
            print(f"    - {req}")

    return output_path


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 3:
        print("Usage: python generator.py <path_to_parsed_jd.json> <output_slug>")
        sys.exit(1)

    with open(sys.argv[1]) as f:
        parsed_jd_input = json.load(f)

    path = generate_and_save(parsed_jd_input, sys.argv[2])
    print(f"\nGenerated bullets for {parsed_jd_input.get('company')} - {parsed_jd_input.get('role_title')} written to {path}")
