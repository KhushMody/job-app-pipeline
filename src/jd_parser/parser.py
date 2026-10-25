"""
JD Parser
=========
Input:  raw job description text (pasted by user for now; API/scraper-fed later)
Output: structured dict matching the schema in `schema.py`, saved to
        data/parsed_jds/<output_slug>.json

Explicitly NOT this module's job:
- Fetching JDs from URLs/APIs (that's a future ingestion concern, kept separate
  so this module only ever deals with a text blob in, structured JSON out).
"""

import json
import os
import re

from anthropic import Anthropic
from dotenv import load_dotenv
from src.tracker.db import log_response_usage

load_dotenv()

MODEL = "claude-sonnet-5"

SYSTEM_PROMPT = """You extract structured data from job descriptions. You will be given
raw job posting text. Output ONLY a single valid JSON object matching this exact schema,
with no preamble, no markdown code fences, and no commentary before or after:

{
  "company": string,
  "role_title": string,
  "job_id": string or null,
  "location": string,
  "workplace_expectation": string,
  "pay_range": string or null,
  "seniority_signal": string,
  "required_skills": [string],
  "preferred_skills": [string],
  "responsibilities": [string],
  "domain_context": string,
  "notable_signals": [string]
}

Guidance:
- required_skills / preferred_skills: pull these from wherever the posting states them
  (sections may be labeled "minimum requirements", "we'd love to hear from", "who you are",
  "qualifications", etc. -- map loosely-labeled sections to the closer of required/preferred
  based on language like "must have" / "minimum" vs. "preferred" / "nice to have" / "bonus").
- seniority_signal: infer from explicit years-of-experience language, level codes (e.g. "IC3"),
  or phrases like "entry-level" / "new grad" -- state it plainly, don't just repeat the title.
- domain_context: 1-3 sentences on what kind of engineering this actually is day-to-day,
  especially if it differs from what the job title alone would suggest (e.g. a generic
  "Software Engineer" title that is actually SRE/platform work based on the responsibilities).
- notable_signals: free-text list of anything relevant to deciding how to tailor a resume
  to this posting -- unusual hiring bars (e.g. "explicitly language-agnostic"), notable
  overlaps or gaps with common AI/ML skill sets, in-office requirements worth flagging, etc.
  This field is deliberately open-ended rather than a fixed category list.
- Do not invent information not present in the posting. If a field genuinely isn't present
  (e.g. no job_id or pay_range listed), use null for scalar fields or an empty list for arrays.
"""


def parse_jd(raw_text: str, model: str = MODEL, slug: str = None) -> dict:
    """
    Call the Anthropic API to extract a raw JD into the structured schema
    defined in schema.py. Raises ValueError if the model's response isn't
    valid JSON (fail loudly rather than silently returning a bad parse).
    """
    client = Anthropic()  # reads ANTHROPIC_API_KEY from env

    response = client.messages.create(
        model=model,
        max_tokens=4000,
        thinking={"type": "disabled"},  # deterministic extraction task, not worth burning budget on
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": raw_text}],
    )

    log_response_usage(slug, "parse", model, response)
    text = "".join(block.text for block in response.content if block.type == "text")

    # Defensive cleanup in case the model wraps the JSON in code fences or adds
    # preamble/commentary despite instructions -- slice out the outermost
    # {...} rather than anchoring to fence markers, since a stray sentence
    # before the fence makes a start-anchored regex fail to strip anything.
    start, end = text.find("{"), text.rfind("}")
    cleaned = text[start:end + 1] if start != -1 and end != -1 else text.strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as e:
        raise ValueError(
            f"Model did not return valid JSON. Raw response:\n{text}"
        ) from e

    parsed["raw_text"] = raw_text
    return parsed


def parse_and_save(raw_text: str, output_slug: str, model: str = MODEL) -> str:
    """
    Parse a JD and save it to data/parsed_jds/<output_slug>.json.
    Returns the path written to.
    """
    parsed = parse_jd(raw_text, model=model, slug=output_slug)

    here = os.path.dirname(os.path.abspath(__file__))
    output_dir = os.path.join(here, "..", "..", "data", "parsed_jds")
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, f"{output_slug}.json")

    with open(output_path, "w") as f:
        json.dump(parsed, f, indent=2)

    return output_path


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 3:
        print("Usage: python parser.py <path_to_raw_jd.txt> <output_slug>")
        sys.exit(1)

    with open(sys.argv[1]) as f:
        text = f.read()

    path = parse_and_save(text, sys.argv[2])
    print(f"Wrote {path}")