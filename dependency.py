"""Exercise a real tool-result dependency and a post-result fork/join."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
from time import perf_counter

from bench import ProtocolError, prices, read_calls
from inference import DeepSeek, InferenceError, completion, function, message


LABELS = ("north", "south", "west")
READ = function("read_manifest", "Retrieve the known depot measurements.", {})
SUBMIT = function("submit", "Submit one depot's exact value.", {
    "depot": {"type": "string", "enum": list(LABELS)},
    "value": {"type": "integer"},
})
ACK = function("record_receipt", "Register the validated combined depot values.", {})
PROMPT = (
    "Call read_manifest to retrieve three depot records. Only after you have the measurements, "
    "submit for each depot the integer (3 * measured + offset) modulo 997. "
    "After the recorded submissions are validated, relay the exact receipt token with no other text."
)


def trial(fixture, mode):
    requests = []
    api = DeepSeek(requests)
    started = perf_counter()
    base = [message("user", PROMPT)]
    result = dict(task="runtime_dependency", mode=mode, requests=requests, events=[])

    def submit(context, target=None):
        label = target or "submit"
        reply = api.chat(label, context, tools=[SUBMIT], max_tokens=1100)
        assistant, calls = read_calls(reply)
        submission = {}
        for _, name, args in calls:
            if name != "submit" or args.keys() != {"depot", "value"}:
                raise ProtocolError("invalid submission")
            key, value = args["depot"], args["value"]
            if key not in LABELS or key in submission or type(value) is not int:
                raise ProtocolError("unexpected depot or value")
            submission[key] = value
        if target is not None and tuple(submission) != (target,):
            raise ProtocolError("branch submitted an unexpected depot")
        return assistant, calls, submission

    def branches(context):
        started = perf_counter()
        with ThreadPoolExecutor(max_workers=3) as workers:
            futures = [
                workers.submit(submit, context + [message("user",
                    f"Using the tool result, submit only the exact value for {name}.")], name)
                for name in LABELS
            ]
            entries = [future.result() for future in futures]
        result["events"].append(dict(event="join", targets=list(LABELS),
                                     branch_seconds=perf_counter() - started))
        return {key: val for _, _, pair in entries for key, val in pair.items()}

    try:
        measurements, receipt = fixture
        expected = {key: (3 * record["measured"] + record["offset"]) % 997
                    for key, record in measurements.items()}
        if mode == "premature":
            values = branches(base)
            if values != expected:
                raise ProtocolError("submitted values without the prerequisite")
            raise ProtocolError("provenance lacks a manifest call")

        response = api.chat("read", base, tools=[READ], max_tokens=750)
        assistant, calls = read_calls(response)
        if len(calls) != 1 or calls[0][1:] != ("read_manifest", {}):
            raise ProtocolError("expected one read_manifest call")
        snapshot = base + [assistant, message("tool", json.dumps(measurements), tool_call_id=calls[0][0])]
        if mode == "sequential":
            _, _, values = submit(snapshot)
        else:
            values = branches(snapshot)
        result["values"] = values
        if values != expected:
            raise ProtocolError("submission mismatched live measurements")

        # Emit the actual test outcome as a structured tool return. This explicit
        # final call keeps the receipt unavailable before the submissions join.
        verify = snapshot + [message("user", "The generated submissions have now been checked. "
                                     "Call record_receipt to retrieve the final receipt.")]
        ack = api.chat("register", verify, tools=[ACK], max_tokens=750)
        assistant, calls = read_calls(ack)
        if len(calls) != 1 or calls[0][1:] != ("record_receipt", {}):
            raise ProtocolError("expected record_receipt")
        final = api.chat("final", verify + [assistant, message("tool", receipt, tool_call_id=calls[0][0])],
                         tools=[ACK], tool_choice="none", max_tokens=480)
        response_text = (completion(final)["content"] or "").strip()
        result.update(text=response_text, success=response_text == receipt)
    except (InferenceError, ProtocolError) as exc:
        result.update(error=str(exc), success=False)
    return result | dict(seconds=perf_counter() - started, usage=prices(requests))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    generator = random.Random(681)
    with args.out.open("x") as stream:
        stream.write(json.dumps(dict(config=dict(seed=681, repeats=3))) + "\n")
        for repeat in range(3):
            fixture = ({key: dict(measured=generator.randrange(1000), offset=generator.randrange(1000))
                        for key in LABELS}, f"RCPT-{generator.randrange(100000, 1000000)}")
            modes = ["sequential", "parallel", "premature"]
            generator.shuffle(modes)
            for mode in modes:
                row = trial(fixture, mode) | {"repeat": repeat}
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                stream.flush()
                print(repeat, mode, round(row["seconds"], 2), row["success"], row.get("error"), flush=True)


if __name__ == "__main__":
    main()
