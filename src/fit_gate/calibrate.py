"""
Calibration for the fit gate
============================
    python -m src.fit_gate.calibrate sample   # writes data/fit_calibration.csv to label
    python -m src.fit_gate.calibrate run      # scores the labelled rows, reports mistakes

`sample` picks ~20 postings from data/raw_jds/ (fixed seed, so reruns pick the
same ones) and writes slug,title,label with label empty -- fill it with
keep or skip. `run` makes one real Haiku call per labelled row (~$0.001 each)
and prints the two error types: wrongly skipped (a job you'd keep that the
gate would drop; the target is zero) and wrongly kept (costs one resume,
tolerated). Nothing is written to the tracker DB.
"""

import csv
import os
import random
import sys

from src.fit_gate.gate import FIT_MIN, score_job

HERE = os.path.dirname(os.path.abspath(__file__))
RAW_JD_DIR = os.path.join(HERE, "..", "..", "data", "raw_jds")
CSV_PATH = os.path.join(HERE, "..", "..", "data", "fit_calibration.csv")


def compare(rows: list) -> tuple:
    """rows: [{slug, label, score}] -> (wrongly_skipped, wrongly_kept)."""
    wrongly_skipped = [r for r in rows if r["label"] == "keep" and r["score"] < FIT_MIN]
    wrongly_kept = [r for r in rows if r["label"] == "skip" and r["score"] >= FIT_MIN]
    return wrongly_skipped, wrongly_kept


def sample(n: int = 20, seed: int = 0):
    if os.path.exists(CSV_PATH):
        sys.exit(f"{CSV_PATH} already exists (it may hold your labels); delete it to resample.")
    slugs = sorted(f[:-4] for f in os.listdir(RAW_JD_DIR) if f.endswith(".txt"))
    picked = random.Random(seed).sample(slugs, min(n, len(slugs)))
    with open(CSV_PATH, "w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["slug", "title", "label"])
        for slug in picked:
            with open(os.path.join(RAW_JD_DIR, f"{slug}.txt")) as jd:
                title = jd.readline().strip()  # scrape.py writes "<title> at <company>" first
            writer.writerow([slug, title, ""])
    print(f"Wrote {len(picked)} rows to {CSV_PATH}. Fill the label column with keep or skip.")


def run():
    rows = []
    errors = 0
    with open(CSV_PATH) as f:
        for row in csv.DictReader(f):
            if row["label"] not in ("keep", "skip"):
                continue
            try:
                with open(os.path.join(RAW_JD_DIR, f"{row['slug']}.txt")) as jd:
                    result = score_job(jd.read())  # no slug: calibration calls are not usage-logged
            except Exception as e:
                errors += 1
                print(f"  ERROR  {row['title']}: {type(e).__name__}: {e}")
                continue
            rows.append({**row, "score": result["score"], "reason": result["reason"]})
            print(f"{row['label']:>4}  score {result['score']}  {row['title']}")

    wrongly_skipped, wrongly_kept = compare(rows)
    print(f"\n{len(rows)} labelled. Wrongly skipped (target 0): {len(wrongly_skipped)}. Wrongly kept: {len(wrongly_kept)}.")
    print(f"{errors} errored (left out of the comparison).")
    for r in wrongly_skipped:
        print(f"  WRONGLY SKIPPED  {r['title']}  score {r['score']}: {r['reason']}")


if __name__ == "__main__":
    {"sample": sample, "run": run}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: print(__doc__))()
