"""Compare post-join recovery from the same archived BBH swap history."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
from itertools import product
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from direct_agent import legacy_prefix_turn, response
from direct_workloads import toolbox
from dsml_probe import load_encoder
from inference import DeepSeek, InferenceError, message
from swe_agent import call_arguments

SOURCE = Path("results/direct-bbh/bbh-tracking_shuffled_objects_seven_objects.0.auto.json.gz")
TARGET = "answer-237.txt"
REVIEW = ("Before finishing, independently recompute the answers from the original questions. "
          "Compare with the latest write arguments and correct any discrepancies through the file tools.")


FOCUSED_REVIEW = ("Before finishing, audit answer-237.txt from the original question. Trace the "
                  "object's owner backward from the final owner through the swaps, compare "
                  "the resulting answer with the latest write, and correct any discrepancy.")


def replay(condition, checkpoint, encoder, review_prompt):
    repeat, mode, seed_error, review = condition
    history = deepcopy(checkpoint)
    if not seed_error:
        thinking = history[2]["reasoning_content"]
        assert "Fred pink, Dave black." in thinking and "End Dave black => F." in thinking
        history[2]["reasoning_content"] = thinking.replace(
            "Fred pink, Dave black.", "Fred pink, Dave green.", 1
        ).replace("End Dave black => F.", "End Dave green => D.", 1)
        args = history[-2]["tool_calls"][0]["function"]
        assert json.loads(args["arguments"]) == {"file": TARGET, "content": "(F)"}
        args["arguments"] = json.dumps({"file": TARGET, "content": "(D)"})
    if review:
        history[0]["content"] += " " + review_prompt

    requests, events, replies = [], [], []
    api = DeepSeek(requests, timeout=45)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        seeded = {}
        for entry in history:
            for call in entry.get("tool_calls", []):
                args = call_arguments(call)
                seeded[args["file"]] = args["content"]
                (root / args["file"]).write_text(args["content"])
        tools, execute = toolbox(SimpleNamespace(workspace=root, cwd="/app"))
        end = "turn_budget"
        for turn in range(3):
            try:
                if mode == "normal":
                    reply = response(api, f"chat:{turn}", history, tools)
                else:
                    reply, _ = legacy_prefix_turn(api, encoder, history, tools, mode, events, turn)
            except (InferenceError, KeyError, ValueError) as exc:
                end = str(exc)
                break
            history.append(reply)
            replies.append(reply)
            if not reply.get("tool_calls"):
                end = "assistant_finished"
                break
            for call in reply["tool_calls"]:
                name = call["function"]["name"]
                try:
                    result = execute(name, call_arguments(call))
                except (OSError, ValueError, TypeError, KeyError) as exc:
                    result = f"Tool error: {exc}"
                events.append(dict(event="tool_result", turn=turn, tool=name, result=result))
                history.append(message("tool", result, tool_call_id=call["id"]))
        final = {name: (root / name).read_text().strip() for name in seeded}
    return dict(repeat=repeat, mode=mode, seed_error=seed_error, review=review, end=end,
                initial=seeded[TARGET], final=final[TARGET], outputs=final,
                other_changes=[name for name, value in seeded.items()
                               if name != TARGET and final[name] != value.strip()],
                requests=requests, events=events, replies=replies)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--encoder", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--focused", action="store_true",
                        help="Replay only the incorrect seed with an item-specific backward audit")
    args = parser.parse_args()

    with gzip.open(SOURCE, "rt") as stream:
        source = json.load(stream)["agent"]
    checkpoint = source["messages"][:-1]
    encoder = load_encoder(args.encoder)
    tools, _ = toolbox(SimpleNamespace(workspace=Path("."), cwd="/app"))
    rendered = encoder.encode_messages(
        [dict(checkpoint[0], tools=tools), *checkpoint[1:]],
        thinking_mode="thinking", reasoning_effort="low",
    )
    archived = next(row["request"]["prompt"] for row in source["requests"] if row["label"] == "parent:6:0")
    assert rendered == archived
    assert all(marker not in rendered for marker in ("[pending]", "<fork", "</fork>", "<join"))
    args.out.mkdir(parents=True)
    review_prompt = FOCUSED_REVIEW if args.focused else REVIEW
    states = (True,) if args.focused else (False, True)
    reviews = (True,) if args.focused else (False, True)
    (args.out / "config.json").write_text(json.dumps({
        "source": str(SOURCE), "encoder": str(args.encoder), "repeats": args.repeats,
        "random_seed": 32219, "review_prompt": review_prompt, "focused": args.focused,
    }, indent=2))
    rng = Random(32219)
    with (args.out / "trials.jsonl").open("x") as index, ThreadPoolExecutor(max_workers=3) as pool:
        for repeat in range(args.repeats):
            block = [(repeat, *settings) for settings in product(
                ("normal", "prefix-control", "auto"), states, reviews
            )]
            rng.shuffle(block)
            for row in pool.map(lambda condition: replay(condition, checkpoint, encoder, review_prompt), block):
                name = f'{row["repeat"]}.{row["mode"]}.{int(row["seed_error"])}.{int(row["review"])}.json.gz'
                with gzip.open(args.out / name, "wt") as stream:
                    json.dump(row, stream)
                metadata = {key: value for key, value in row.items()
                            if key not in ("requests", "events", "replies", "outputs")}
                index.write(json.dumps(metadata | {"trace": name}) + "\n")
                index.flush()
                print(metadata, flush=True)


if __name__ == "__main__":
    main()
