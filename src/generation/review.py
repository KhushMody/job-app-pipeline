"""
Human Review Gate
==================
Input:  generated (tailored) bullets + validation flags from generator.py
Output: approved/edited bullets, saved to data/reviewed/<slug>.json

v1: a simple terminal loop -- for each bullet, show the tailored text and any
fabrication flags, then approve/edit/reject line by line. No UI needed at
this volume (one person, one resume at a time).

This stays non-negotiable in the pipeline: nothing reaches rendering.py
without passing through here first.
"""

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
REVIEWED_DIR = os.path.join(HERE, "..", "..", "data", "reviewed")


def review_bullets(generated: list) -> list:
    """
    Walk each generated bullet, prompt approve (y) / edit (e) / reject (n).
    Returns only approved/edited bullets, in their original order.
    """
    approved = []

    for b in generated:
        print(f"\n({b['tier']}, {b['source']}) {b['id']}")
        if not b["validation"]["ok"]:
            print(f"  [UNSUPPORTED NUMBERS: {b['validation']['unsupported_numbers']}]")
        print(f"  {b['tailored_text']}")

        choice = input("  Approve / Edit / reject? [Y/e/n]: ").strip().lower()

        if choice == "n":
            continue
        elif choice == "e":
            edited_text = input("  New text: ").strip()
            approved.append({**b, "tailored_text": edited_text, "edited": True})
        else:
            approved.append({**b, "edited": False})

    return approved


def auto_review(generated: list) -> list:
    """
    Non-interactive gate for end-to-end runs: auto-approve bullets that pass
    the fabrication check, drop the rest rather than silently shipping them.
    A dropped bullet means the model put a number in the tailored text that
    isn't in that bullet's own source variants -- worth a look, not a rubber
    stamp, so print what got dropped instead of failing silently.
    """
    approved = []
    for b in generated:
        if b["validation"]["ok"]:
            approved.append({**b, "edited": False})
        else:
            print(f"  [DROPPED, unsupported numbers {b['validation']['unsupported_numbers']}] {b['id']}: {b['tailored_text']}")
    return approved


def review_and_save(generated: list, output_slug: str, auto: bool = False) -> str:
    """
    Run the review step (interactive by default, or auto_review if auto=True)
    and save approved bullets to data/reviewed/<output_slug>.json.
    Returns the path written to.
    """
    approved = auto_review(generated) if auto else review_bullets(generated)

    os.makedirs(REVIEWED_DIR, exist_ok=True)
    output_path = os.path.join(REVIEWED_DIR, f"{output_slug}.json")

    with open(output_path, "w") as f:
        json.dump(approved, f, indent=2)

    return output_path


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 3:
        print("Usage: python review.py <path_to_generated_bullets.json> <output_slug> [--auto]")
        sys.exit(1)

    with open(sys.argv[1]) as f:
        loaded = json.load(f)
    generated_input = loaded["bullets"] if isinstance(loaded, dict) else loaded

    path = review_and_save(generated_input, sys.argv[2], auto="--auto" in sys.argv)
    with open(path) as f:
        count = len(json.load(f))
    print(f"\n{count} approved bullet(s) written to {path}")
