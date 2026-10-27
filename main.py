"""
End-to-end pipeline: raw JD text -> parsed JD -> generated bullets -> reviewed
bullets -> rendered resume docx.

Each stage's save function still writes its own JSON to data/, so any stage
can also be run standalone (see each module's __main__) for debugging.
"""

import json
import re
import sys

from src.config import CONFIG
from src.generation.generator import generate_and_save
from src.generation.review import review_and_save
from src.jd_parser.parser import parse_and_save
from src.rendering.renderer import render_resume

_NEVER = r"(?!)"  # a regex that never matches, for a rule that is not configured


def _build_res(skip):
    words = [w for rule, w in (("citizenship", "citizen"), ("clearance", "clearance")) if rule in skip]
    return (re.compile("|".join(words) or _NEVER, re.IGNORECASE),
            re.compile(r"ph\.?d" if "phd" in skip else _NEVER, re.IGNORECASE))


# ponytail: bare "ph.?d" match, not "or equivalent experience" aware -- a JD
# that explicitly allows equivalent experience in place of a PhD still gets
# rejected here. Upgrade if that costs a real job you'd have qualified for.
# Only checked against required_skills, not the raw JD -- the JD parser has
# already done the hard work of separating "required" from "preferred" and
# dropping non-requirement prose (EEO boilerplate, "may be required
# depending on program", etc.), so a bare keyword match here is high
# precision in a way it wouldn't be against raw text.
CLEARANCE_CITIZENSHIP_RE, PHD_REQUIRED_RE = _build_res(CONFIG["skip_postings_that_require"])


class NotApplicableError(Exception):
    """Raised when a JD is a hard no (e.g. requires security clearance,
    citizenship, or a PhD) rather than a processing failure -- callers
    should mark the job not_applicable, not report it as an error."""


def _check_not_applicable(parsed_jd: dict):
    for skill in parsed_jd.get("required_skills", []):
        if CLEARANCE_CITIZENSHIP_RE.search(skill) or PHD_REQUIRED_RE.search(skill):
            raise NotApplicableError(f"Requires: {skill}")


def run_pipeline(raw_jd_path: str, slug: str, auto: bool = True) -> str:
    with open(raw_jd_path) as f:
        raw_text = f.read()

    parsed_path = parse_and_save(raw_text, slug)
    with open(parsed_path) as f:
        parsed_jd = json.load(f)

    _check_not_applicable(parsed_jd)

    generated_path = generate_and_save(parsed_jd, slug)
    with open(generated_path) as f:
        generated = json.load(f)["bullets"]

    reviewed_path = review_and_save(generated, slug, auto=auto)
    with open(reviewed_path) as f:
        approved = json.load(f)

    return render_resume(approved, slug)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python main.py <path_to_raw_jd.txt> <slug> [--manual-review]")
        sys.exit(1)

    resume_path = run_pipeline(sys.argv[1], sys.argv[2], auto="--manual-review" not in sys.argv)
    print(f"\nResume written to {resume_path}")
