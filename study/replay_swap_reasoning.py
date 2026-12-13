"""Isolate guidance and stop settings before the first fork of the BBH swap task."""
from copy import deepcopy
import gzip
from itertools import product
import json
from pathlib import Path
from random import Random

from direct_agent import AUTO_GUIDANCE
from dsml_probe import OPEN
from dsml_runtime import canonical
from inference import DeepSeek

SOURCE = Path("results/direct-bbh/bbh-tracking_shuffled_objects_seven_objects.0.auto.json.gz")
OUTPUT = Path("results/direct-bbh-swap-repeat/first-request-replay.json.gz")
USER_BOUNDARY = "<｜User｜>"


def main():
    with gzip.open(SOURCE, "rt") as stream:
        original = json.load(stream)["agent"]["requests"][0]
    assert original["label"] == "parent:0:0"
    payload = original["request"]
    assert payload["prompt"].count(USER_BOUNDARY) == 1
    assert "[pending]" not in payload["prompt"]
    schedule = []
    rng = Random(9831)
    for repeat in range(3):
        block = list(product((False, True), repeat=2))
        rng.shuffle(block)
        schedule.extend((repeat, stops, guidance) for stops, guidance in block)

    trace = []
    for repeat, stops, guidance in schedule:
        request = deepcopy(payload)
        if not stops:
            del request["stop"]
        if guidance:
            # Change the same system message used in the original request.
            system = "Finish with a brief status."
            assert request["prompt"].count(system) == 1
            request["prompt"] = request["prompt"].replace(system, system + " " + AUTO_GUIDANCE, 1)
        label = f"{repeat}:{int(stops)}:{int(guidance)}"
        result = DeepSeek(trace).request(label, original["path"], request)
        choice = result["choices"][0]
        thinking, boundary, _ = canonical(choice["text"]).partition(OPEN)
        print(label, choice["finish_reason"], len(thinking), bool(boundary),
              thinking[-700:].replace("\n", " "), flush=True)

    with gzip.open(OUTPUT, "wt") as stream:
        json.dump(dict(source=str(SOURCE), label=original["label"], seed=9831,
                       schedule=schedule, requests=trace), stream)


if __name__ == "__main__":
    main()
