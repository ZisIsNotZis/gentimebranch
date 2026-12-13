"""Compare routing prompts on frozen, pre-edit benchmark evidence."""
import argparse
import gzip
import json
from pathlib import Path
import random

from inference import DeepSeek, InferenceError, completion


ROUTING = (
    "Before your first edit, choose the next action from the repository evidence already in context. "
    "If you can specify changes for two or more files now, issue one batch call with their paths and "
    "the shared behavior each change must preserve. If required file text or behavior is still unknown, "
    "inspect it. For one ready file, use edits or write directly. After application, run the relevant tests."
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--at", required=True, help="exact saved API request label")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=4)
    args = parser.parse_args()
    with gzip.open(args.trace, "rt") as stream:
        original = json.load(stream)
    saved = next(item for item in original["agent"]["requests"] if item["label"] == args.at)
    checkpoint = saved["request"]
    response = completion(saved["response"])
    messages = checkpoint["messages"]
    if response in messages:
        # Older traces stored a mutable reference to the final conversation.
        # The matching response identifies the first unavailable message.
        messages = messages[:messages.index(response)]
    if not messages or messages[-1]["role"] not in {"tool", "user"}:
        raise ValueError("checkpoint must end before the selected assistant reply")
    assert any(t["function"]["name"] == "batch" for t in checkpoint["tools"])
    rng = random.Random(581)
    with args.out.open("x") as output:
        output.write(json.dumps({"config": {"trace": str(args.trace), "at": args.at,
                                             "repeats": args.repeats, "seed": 581, "prefix_length": len(messages)}}) + "\n")
        for repeat in range(args.repeats):
            modes = ["original", "decision-point"]
            rng.shuffle(modes)
            for mode in modes:
                history = [dict(item) for item in messages]
                if mode == "decision-point":
                    origin = history[0]["content"]
                    assert " Use batch" in origin
                    history[0]["content"] = origin.split(" Use batch", 1)[0] + " " + ROUTING
                trace = []
                try:
                    r = DeepSeek(trace).chat("routing", history, tools=checkpoint["tools"], max_tokens=3000)
                    msg = completion(r)
                    names = [c["function"]["name"] for c in msg.get("tool_calls", [])]
                except InferenceError as exc:
                    names = [str(exc)]
                result = dict(repeat=repeat, prompt=mode, tools=names, requests=trace)
                output.write(json.dumps(result, ensure_ascii=False) + "\n")
                output.flush()
                print(repeat, mode, names, flush=True)


if __name__ == "__main__":
    main()
