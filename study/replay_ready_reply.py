"""Controlled reply-materialization comparisons for explicitly known headings."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from time import perf_counter
import gzip
import json
import random
import re

from inference import InferenceError, completion, message
from qwen_provider import LocalQwen, MODEL
from qwen_turn_fork import ROOT_END, chunk
from short_reply_dataset import VERSION, cases
from unified_branch import UnifiedTurn


MODES = ("native-serial", "native-rolling", "branch-tool+bundle")


def trial(prompt, score, mode):
    headings = (re.findall(r"^Case \d+$", prompt, re.M) if mode == "branch-tool+sections"
                else re.findall(r"`## ([^`]+)`", prompt))
    trace, events = [], []
    api = LocalQwen(trace)
    history = [message("system", "Answer the task."), message("user", prompt)]
    now = perf_counter()
    error = None
    turn = UnifiedTurn(api, None, history, [], "branch-native", events, 0, float("inf"), "/app")

    def raw(heading=None):
        inputs = history if heading is None else history + [
            message("user", "Complete the started section only. End after its requested fields.")]
        start = api.render(inputs, []) + "</think>\n"
        if heading is not None:
            start += f"## {heading}\n"
        stops = ROOT_END if heading is None else ["\n## ", *ROOT_END]
        value, _ = chunk(api, f"raw:{heading or 'all'}", start, stops, 650)
        return value

    def focused(heading):
        inputs = history + [message("user", f"Write only the fields under {heading}. Supply the field lines without a heading.")]
        reply = completion(api.chat(f"focused:{heading}", inputs, max_tokens=350))
        return reply["content"] or ""

    try:
        if mode == "native-serial":
            result = raw()
        elif mode == "branch-tool+sections":
            result = turn.reply_batch({"headings": headings})
        else:
            values = turn.wave(headings, raw if mode == "native-rolling" else focused, "reply")
            result = "\n\n".join(f"## {heading}\n{value.strip()}"
                                 for heading, value in zip(headings, values, strict=True))
    except (InferenceError, ValueError, KeyError) as exc:
        result, error = "", str(exc)
    return dict(agent_seconds=perf_counter()-now, logical_seconds=api.ticks/200,
                forks=sum(e["event"] == "fork" for e in events), success=score(result)["success"],
                grade=score(result), output=result, agent=dict(requests=trace, events=events,
                                                             provider_controls=api.controls),
                end="materialized" if error is None else "generation_error", error=error)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--split", choices=("short", "bbh-replies"), default="short")
    parser.add_argument("--bbh-cache", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    if args.split == "bbh-replies":
        from direct_workloads import BBH_CATEGORIES, BBH_REVISION, bbh_reply_fixtures
        cache = args.bbh_cache or args.out / "data"
        all_tasks = {task: (prompt, grade) for task, (prompt, _, grade) in
                     bbh_reply_fixtures(cache).items()}
        source_hashes = {name: sha256((cache / f"{name}.json").read_bytes()).hexdigest() for name in BBH_CATEGORIES}
        selected, available_modes, version = tuple(all_tasks), ("branch-tool+sections",), BBH_REVISION
    else:
        all_tasks = cases()
        source_hashes = {}
        selected, available_modes, version = ("handover-4", "packing-6"), MODES, VERSION
    rng = random.Random(1042)
    schedule = []
    for task in selected:
        modes = list(available_modes)
        rng.shuffle(modes)
        schedule.extend((0, task, mode) for mode in modes)
    (args.out / "config.json").write_text(json.dumps(
        dict(provider="qwen-local", model=MODEL, reasoning_effort="low", modes=available_modes,
             schedule=schedule, dataset=version, split=args.split,
             benchmark_sha256=source_hashes,
             prompts_sha256={task: sha256(all_tasks[task][0].encode()).hexdigest() for task in selected},
             harness_sha256={f: sha256(Path(__file__).with_name(f).read_bytes()).hexdigest()
                             for f in ("replay_ready_reply.py", "direct_workloads.py", "unified_branch.py",
                                       "qwen_provider.py")},
             scope="ready reply sections only"), indent=2))
    with (args.out / "trials.jsonl").open("x") as journal:
        for repeat, task, mode in schedule:
            result = trial(*all_tasks[task], mode)
            trace = f"{task}.{repeat}.{mode}.json.gz"
            row = {key: result[key] for key in ("success", "logical_seconds", "agent_seconds", "forks", "end")}
            row.update(task=task, mode=mode, repeat=repeat, trace=trace)
            with gzip.open(args.out / trace, "wt") as file:
                json.dump(row | result, file, ensure_ascii=False)
            journal.write(json.dumps(row) + "\n")
            journal.flush()
            print(row, flush=True)


if __name__ == "__main__":
    main()
