# Autofill (placeholder)

Not started yet -- deprioritized until the tailoring pipeline (jd_parser →
retrieval → generation → rendering) is working end to end.

Will eventually:
- Take a rendered resume + parsed JD.
- Drive browser automation (likely Playwright) to fill out an application form.
- Stop before final submission for a human review/confirm step, same
  human-in-the-loop principle as the generation review gate.

Kept as a separate module because it needs a different dependency footprint
(browser automation) than the rest of the pipeline, and because "fetching/
filling a form" is a genuinely different problem than "producing a resume."
