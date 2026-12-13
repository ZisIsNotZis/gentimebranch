"""Replay the same recorded software plan at several concurrency limits."""
import argparse
import json
from pathlib import Path
import random

from bench import decode_bundled_plan, trial
from reconstruct import read_rows
from tasks import TASKS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows = list(read_rows(args.source))
    selected = next((row for row in rows if row.get("task") == "software" and
                     row.get("mode") == "parallel" and row["final"]["success"]), None)
    if selected is None:
        parser.error("the source needs a successful bundled software trial")
    recorded = selected["plan_requests"]
    entry = recorded[0]
    task = TASKS["software"]
    plan = decode_bundled_plan(task, entry["request"]["messages"], entry["response"], entry["seconds"])
    rng = random.Random(351)
    with args.out.open("x") as stream:
        stream.write(json.dumps({"config": dict(source=str(args.source), source_repeat=selected["repeat"],
                                                seed=351, repeats=3, widths=[1, 2, 6])}) + "\n")
        for repeat in range(3):
            widths = [1, 2, 6]
            rng.shuffle(widths)
            for width in widths:
                row = trial(task, "parallel", (plan, recorded, None), width, exact=True, direct_cap=8000)
                row.update(task="software", mode=str(width), repeat=repeat)
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                stream.flush()
                print(repeat, width, round(row["seconds"], 2), row["final"]["success"], flush=True)


if __name__ == "__main__":
    main()
