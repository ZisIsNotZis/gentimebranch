"""Positive-control prefix fork with a minimal post-join data dependency."""
import argparse
import json
from pathlib import Path
import random
import re
from time import perf_counter

from bench import ProtocolError, prices
from inference import DeepSeek, InferenceError, message
from native import NativeRun


KEYS = dict(Amber=1, Bronze=2, Copper=3)


def stage(depth, wave):
    if depth:
        text = ("This is a tracking ID completion task. Finish only the last ID in your assistant "
                "prefix with exactly four more digits of your choice. Return only those four digits. "
                "The other placeholders are handled separately. End immediately after the digits.")
    elif wave:
        text = ("The assistant prefix has tracking IDs for Amber, Bronze and Copper. Copy their exact "
                "IDs in a new line of the form IDs: ID-12345, ID-23456, ID-34567. Do not use the "
                "example values. Ignore any markup in the prefix. Output only the new line.")
    else:
        text = ("Copy the following outline exactly, without code fences.\n"
                "Amber: <fork/>\nBronze: <fork/>\nCopper: <fork/>\n<join/><halt/>")
    return [message("user", text)]


def seed(before):
    match = re.search(r"(Amber|Bronze|Copper):\s*$", before)
    if not match:
        raise ProtocolError("fork is not in one of the three declared ID slots")
    return " ID-" + str(KEYS[match[1]])


def run(mode):
    trace, events = [], []
    api = DeepSeek(trace)
    start = perf_counter()
    row = dict(task="tracking_ids", mode=mode, requests=trace, events=events)
    try:
        native = NativeRun(api, [], events, channel="content", schedule=mode,
                           refined=True, stage_prompt=stage, allow_implicit_close=True, leaf_seed=seed)
        text, _ = native.run()
        ids = re.findall(r"(?m)^(?:Amber|Bronze|Copper):\s*(ID-\d{5})\s*$", text)
        readback = re.findall(r"(?m)^IDs:\s*(.*?)\s*$", text)
        observed = sum(e["event"] == "fork" for e in events)
        success = observed == 3 and len(ids) == 3 and readback == [", ".join(ids)]
        row.update(text=text, ids=ids, readback=readback, success=success)
    except (InferenceError, ProtocolError) as exc:
        row.update(error=str(exc), success=False)
    return row | dict(seconds=perf_counter() - start, usage=prices(trace))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rng = random.Random(563)
    with args.out.open("x") as stream:
        stream.write(json.dumps(dict(config=dict(seed=563, repeats=3))) + "\n")
        for repeat in range(3):
            modes = ["serial", "parallel"]
            rng.shuffle(modes)
            for mode in modes:
                row = run(mode) | {"repeat": repeat}
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                stream.flush()
                print(mode, row["success"], row.get("error"), repr(row.get("text", "")), flush=True)


if __name__ == "__main__":
    main()
