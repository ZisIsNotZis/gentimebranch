"""Measure the cost of serial versus concurrent continuations from one frozen brief."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from time import perf_counter

from direct_agent import FILE_TOOLS, response
from direct_workloads import briefings
from inference import DeepSeek, InferenceError, message
from swe_agent import call_arguments


def run(suite, seed, mode, *, focused=False, repair=False):
    prompt, _, grade = briefings(suite, seed)
    targets = [f"{name}.md" for name in ("ridge", "quay", "market", "field",
                                           "bridge", "orchard", "mill", "heath")]
    trace = []
    api = DeepSeek(trace, timeout=55)
    write = [FILE_TOOLS[0]]
    shared = [message("system", "Use the write tool to deliver the specified chapters."),
              message("user", prompt)]
    errors = []

    def child(file, *, retry=False):
        action = f"Generate only {file}. Submit exactly one write call using that name."
        if focused:
            action += (" Keep the entire chapter near 320 words: four sections of about 80 words each. "
                       "Use the exact district facts and finish the Handoff section with the escalation sentence.")
        if retry:
            action += (" The prior attempt did not meet the public chapter checklist. Copy the exact risk phrase "
                       "verbatim, spell the operations code as given, verify the capacity and hours, and check all "
                       "four headings and the closing sentence. Keep within 280–420 words.")
        child_history = shared + [message("user", action)]
        try:
            if focused:
                choice = api.chat(f"arg:{file}" if not retry else f"arg:repair:{file}", child_history, thinking=False, tools=write,
                                  max_tokens=2200)["choices"][0]
                if choice["finish_reason"] != "tool_calls":
                    raise InferenceError(choice["finish_reason"])
                output = choice["message"]
            else:
                output = response(api, f"arg:{file}", child_history, write, cap=2200)
            calls = output.get("tool_calls", [])
            if len(calls) != 1 or call_arguments(calls[0]).get("file") != file:
                raise InferenceError(f"expected exactly {file}")
            return call_arguments(calls[0])
        except (InferenceError, ValueError, KeyError) as exc:
            return dict(file=file, error=str(exc))

    start = perf_counter()
    if mode == "normal":
        try:
            output = response(api, "ordinary", shared, write)
            arguments = [call_arguments(c) for c in output.get("tool_calls", [])]
        except (InferenceError, ValueError, KeyError) as exc:
            errors.append(str(exc))
            arguments = []
    elif mode == "serial":
        arguments = list(map(child, targets))
    else:
        with ThreadPoolExecutor(max_workers=8) as pool:
            arguments = list(pool.map(child, targets))
    outputs = {}

    def accept(records, *, overwrite=False):
        rejects = {}
        for args in records:
            file, value = args.get("file"), args.get("content")
            if file in targets and isinstance(value, str) and (overwrite or file not in outputs):
                outputs[file] = value
            else:
                rejects[file] = args.get("error") or f"invalid or duplicate output for {file}"
        return rejects

    def check():
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            for file, value in outputs.items():
                (path / file).write_text(value)
            return grade(path)

    rejects = accept(arguments)
    initial = scores = check()
    repaired = []
    if repair and mode != "normal":
        repaired = [file for file in targets if not scores["checks"][file.removesuffix(".md")]]
        if mode == "serial":
            second = [child(file, retry=True) for file in repaired]
        else:
            with ThreadPoolExecutor(max_workers=8) as pool:
                second = list(pool.map(lambda file: child(file, retry=True), repaired))
        for args in second:
            if "content" in args:
                rejects.pop(args.get("file"), None)
        rejects.update(accept(second, overwrite=True))
        scores = check()
    errors.extend(rejects.values())
    elapsed = perf_counter()-start
    return dict(agent_seconds=elapsed, success=scores["success"] and not errors,
                grade=scores, initial_grade=initial, repaired=repaired, errors=errors, outputs=outputs, agent={"requests":trace, "messages":[],
                                                                    "events":[dict(event="protocol_error",error=e) for e in errors]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--focused", action="store_true")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--repair", action="store_true")
    args = parser.parse_args()
    if args.repair and not args.focused:
        parser.error("--repair requires --focused")
    args.out.mkdir(parents=True)
    rng = random.Random(722)
    examples = ([("regional cold-storage network", 563), ("campus materials distribution service", 882)]
                if args.focused else [("equipment service network", 219), ("transit stores network", 335)])
    if args.repair:
        examples = [("regional furniture service", 677), ("community utility inventory unit", 1001)]
    schedule = []
    for repeat in range(args.repeats):
        for name, seed in examples:
            modes = ["normal", "serial", "parallel"]
            rng.shuffle(modes)
            schedule.extend((name, seed, repeat, mode) for mode in modes)
    (args.out / "config.json").write_text(json.dumps(dict(schedule=schedule, seed=722, focused=args.focused, repair=args.repair), indent=2))
    with (args.out / "trials.jsonl").open("x") as table:
        for name, seed, repeat, mode in schedule:
            trial = run(name, seed, mode, focused=args.focused, repair=args.repair)
            task = f"brief-{seed}"
            trace = f"{task}.{repeat}.{mode}.json.gz"
            row = {k:trial[k] for k in ("success","agent_seconds")} | dict(task=task, repeat=repeat, mode=mode, trace=trace)
            with gzip.open(args.out / trace, "wt", encoding="utf-8") as file:
                json.dump(row | trial, file, ensure_ascii=False)
            table.write(json.dumps(row)+"\n")
            table.flush()
            print(row, "items", sum(trial["grade"]["checks"].values()), flush=True)


if __name__ == "__main__":
    main()
