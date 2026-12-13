"""Replay one archived Native fork checkpoint with two controlled prompt changes."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
from itertools import product
import json
from pathlib import Path
from random import Random
import re

from inference import DeepSeek

SOURCE = Path("results/direct-training-v2/report.0.auto-guided.json.gz")
OUTPUT = Path("results/direct-placeholder-wording-replay.json.gz")
DIRECTIVE = ("Continuation rule: After closing an invoke, emit the next independent invoke "
             "in the same DSML calls block. Close the calls block only after all six requested "
             "file names have been declared. The content placeholder already schedules the current file.")


def main():
    with gzip.open(SOURCE, "rt") as stream:
        requests = {row["label"]: row for row in json.load(stream)["agent"]["requests"]}
    parent = requests["parent:0:1"]["request"]
    child = requests["arg:0:intake.txt"]["response"]["choices"][0]["text"]
    # Keep only the first argument body. This child also generated part of the next invoke.
    body, separator, _ = re.split(r"(</｜{1,2}DSML｜{1,2} parameter>)", child, maxsplit=1)
    assert separator and parent["prompt"].endswith("</｜DSML｜ invoke>\n")
    assert parent["prompt"].count(">[pending]</") == 1

    def sample(condition):
        hint, filled, repeat = condition
        request = deepcopy(parent)
        prompt = parent["prompt"]
        if filled:
            prompt = prompt.replace(">[pending]</", f">{body}</", 1)
        if hint:
            prompt = prompt.replace("<｜User｜>", f"\n\n{DIRECTIVE}<｜User｜>", 1)
        request["prompt"] = prompt
        trace = []
        label = f"{int(hint)}:{int(filled)}:{repeat}"
        result = DeepSeek(trace).request(label, "/beta/completions", request)
        completion = result["choices"][0]["text"]
        checks = dict(hint=hint, filled=filled, repeat=repeat,
                      closes_first=bool(re.match(r"\s*</｜{1,2}DSML｜{1,2} calls>", completion)),
                      declares_next='invoke name="write"' in completion and "storage.txt" in completion)
        return checks, trace[0]

    conditions = list(product((False, True), (False, True), range(3)))
    Random(12).shuffle(conditions)
    with ThreadPoolExecutor(max_workers=3) as executor:
        checks, traces = zip(*executor.map(sample, conditions))
    with gzip.open(OUTPUT, "wt") as stream:
        json.dump(dict(source=str(SOURCE), label="parent:0:1", checks=checks, requests=traces), stream)


if __name__ == "__main__":
    main()
