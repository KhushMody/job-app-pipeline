"""
Structured schema that parse_jd() extracts a raw JD into.
Defined as its own file so retrieval/generation modules can import
the shape without depending on parser internals.

Draft shape (finalize once we've run a real JD through it):

{
    "company": str,
    "role_title": str,
    "seniority_signal": str,       # e.g. "entry", "mid", "senior", inferred from language/years
    "required_skills": [str],
    "preferred_skills": [str],
    "responsibilities": [str],
    "domain_context": str,         # e.g. "ad tech", "fintech" -- helps pick which anchor stories resonate
    "raw_text": str                # keep original for reference/debugging
}
"""

# TODO: formalize as a dataclass or pydantic model once schema is proven out
