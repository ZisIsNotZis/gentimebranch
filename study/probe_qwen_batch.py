"""Probe whether the configured local completion route can process distinct prefixes."""
import argparse
import gzip
import json
from pathlib import Path

from inference import InferenceError
from qwen_provider import LocalQwen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with gzip.open(args.archive, "rt") as file:
        archive = json.load(file)
    leaves = [r for r in archive["agent"]["requests"] if r["label"].startswith("content-slot:")][:2]
    if len(leaves) != 2 or leaves[0]["request"]["prompt"] == leaves[1]["request"]["prompt"]:
        parser.error("need two distinct saved native leaf prefixes")
    body = dict(leaves[0]["request"], prompt=[r["request"]["prompt"] for r in leaves], max_tokens=160)
    trace = []
    error = None
    try:
        response = LocalQwen(trace, timeout=60).request("multi-prompt", "/v1/completions", body)
    except InferenceError as exc:
        response = {}
        error = str(exc)
    expected = [r["response"]["choices"][0]["text"] for r in leaves]
    choices = sorted(response.get("choices", []), key=lambda row: row.get("index", -1))
    outcome = dict(error=error, indices=[c.get("index") for c in choices],
                   stop_reasons=[c.get("stop_reason") for c in choices],
                   same_output=[c.get("text") == text for c, text in zip(choices, expected)],
                   usage=response.get("usage"))
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with gzip.open(args.output, "wt", encoding="utf-8") as file:
        json.dump(dict(archive=str(args.archive), probe=outcome, requests=trace), file)
    print(outcome)


if __name__ == "__main__":
    main()
