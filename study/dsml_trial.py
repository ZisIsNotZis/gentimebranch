"""Reproduce the two-call cloud fixture with discovered boundaries and readback."""
import argparse
import json
from pathlib import Path
import random

from dsml_probe import EOS, OPEN, STRING, load_encoder
from dsml_runtime import generate, raw
from inference import DeepSeek, InferenceError, function, message


def transcript(encoder, schema, user, scoped=False):
    system = ("Use the declared tools to submit both requested outputs in one call block. "
              "For each call emit file before content. Put the exact requested value in content.")
    if scoped:
        system += (" Earlier recorded calls can carry a placeholder where their value is deferred. "
                   "Take each requested value from the user's specification. Close the active parameter "
                   "as soon as its value is complete. Continue with any remaining declared file.")
    messages = [message("system", system, tools=schema), message("user", user)]
    return messages, encoder.encode_messages(messages, thinking_mode="chat")


def run(encoder, repeat, mode, seeded=False, scoped=False, cut_stream=False):
    trace, events = [], []
    api = DeepSeek(trace)
    expected = {"note.txt": f'Rollout {repeat}: Exhibit "North"\nOpen',
                "sign.txt": [{"from": "Closed", "to": f"Open {repeat}"}]}
    array = {"type": "array", "items": {"type": "object",
             "properties": {"from": STRING, "to": STRING}, "required": ["from", "to"]}}
    schema = [function("write", "Write text.", {"file": STRING, "content": STRING}),
              function("edits", "Apply replacements.", {"file": STRING, "content": array})]
    user = "Submit these exact tool arguments: " + json.dumps([
        {"tool": "write", "file": "note.txt", "content": expected["note.txt"]},
        {"tool": "edits", "file": "sign.txt", "content": expected["sign.txt"]},
    ])
    messages, prompt = transcript(encoder, schema, user, scoped)
    result = dict(repeat=repeat, mode=mode, events=events, requests=trace, success=False)
    try:
        prose, calls, rebuilt = generate(api, prompt, events, schedule=mode, cap=600,
                                          initial_text="\n\n" + OPEN + "\n" if seeded else "",
                                          cut_stream=cut_stream)
        result["rebuilt"] = rebuilt
        actual = {args["file"]: args["content"] for _, args in calls}
        result["calls"] = calls
        if actual != expected or len(calls) != 2 or not events or len(events[-1]["files"]) != 2:
            raise InferenceError("typed outputs or observed fork count did not match")
        tool_calls = [dict(type="function", id=f"call_{i}", function=dict(
            name=name, arguments=json.dumps(args))) for i, (name, args) in enumerate(calls)]
        tool_results = [message("tool", f"Receipt {receipt}.", tool_call_id=call["id"])
                        for receipt, call in zip(("J7N82", "X9Y28"), tool_calls)]
        readback = messages + [message("assistant", prose, tool_calls=tool_calls)] + tool_results
        readback.append(message("user", "Output the two receipt IDs separated by a comma."))
        post = encoder.encode_messages(readback, thinking_mode="chat")
        response, finish = raw(api, "readback", post, 80)
        result.update(readback=response, success=finish == "stop" and
                      response.strip().removesuffix(EOS).replace(" ", "") == "J7N82,X9Y28")
    except (InferenceError, ValueError, KeyError) as exc:
        result["error"] = str(exc)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--encoder", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--seeded", action="store_true")
    parser.add_argument("--scoped", action="store_true")
    parser.add_argument("--cut-stream", action="store_true")
    args = parser.parse_args()
    rng = random.Random(199)
    encoder = load_encoder(args.encoder)
    with args.out.open("x") as stream:
        stream.write(json.dumps({"config": dict(seed=199, repeats=args.repeats, seeded=args.seeded, scoped=args.scoped, cut_stream=args.cut_stream)}) + "\n")
        for repeat in range(args.repeats):
            modes = ["serial", "parallel"]
            rng.shuffle(modes)
            for mode in modes:
                trial = run(encoder, repeat, mode, args.seeded, args.scoped, args.cut_stream)
                stream.write(json.dumps(trial, ensure_ascii=False) + "\n")
                stream.flush()
                print(repeat, mode, trial["success"], trial.get("error", ""), flush=True)


if __name__ == "__main__":
    main()
