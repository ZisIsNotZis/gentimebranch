"""Replay the SWE declaration warning with just one tool description changed."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
import json
from pathlib import Path
from random import Random

from inference import DeepSeek, InferenceError
from tool_arguments import arguments


CASES = (
    ("106909db", "branch-tool", "branch:8:0"),
    ("233cb1c", "branch-native", "branch:11:0"),
    ("8cd06741", "branch-hybrid", "branch:12:0"),
)
DESCRIPTION = "Declare the file to edit. Return one argument, file. The change is generated from your current plan."


def replay(job, task, mode, request):
    repeat, variant = job
    body = deepcopy(request["request"])
    if variant == "file-only":
        tool = next(tool["function"] for tool in body["tools"] if tool["function"]["name"] == "edits")
        tool["description"] = DESCRIPTION
    requests = []
    record = dict(task=task, mode=mode, label=request["label"], repeat=repeat, variant=variant, requests=requests)
    try:
        reply = DeepSeek(requests, timeout=70).request("matched-planner", request["path"], body)
    except InferenceError as exc:
        return record | {"error": str(exc)}
    states = []
    for call in reply["choices"][0]["message"].get("tool_calls", []):
        if call["function"]["name"] == "edits":
            try:
                states.append("file-only" if set(arguments(call)) == {"file"} else "extra")
            except ValueError:
                states.append("malformed")
    return record | {"edits": states}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("traces", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rng = Random(921745)
    records = []
    for task, mode, label in CASES:
        path, = args.traces.glob(f"*{task}*.0.{mode}.json.gz")
        with gzip.open(path, "rt") as stream:
            trace = json.load(stream)
        request = next(request for request in trace["agent"]["requests"] if request["label"] == label)
        jobs = [(repeat, variant) for repeat in range(3) for variant in ("current", "file-only")]
        rng.shuffle(jobs)
        with ThreadPoolExecutor(max_workers=2) as executor:
            rows = list(executor.map(lambda job: replay(job, task, mode, request), jobs))
        records.extend(rows)
        print(task, [(row["variant"], row.get("edits"), row.get("error")) for row in rows], flush=True)
    with gzip.open(args.out, "xt") as stream:
        json.dump(records, stream, ensure_ascii=False)


if __name__ == "__main__":
    main()
