"""Evaluate the same recorded repository checkpoint and model-declared edits."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import random
from time import perf_counter

from dsml_probe import load_encoder
from inference import DeepSeek, InferenceError, completion, message
from swe_agent import TOOLS, call_arguments, execute_batch, operation, resource_id
from swe_environment import sandbox


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument("--task", required=True, type=Path)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--host-fallback", required=True, type=Path)
    parser.add_argument("--encoder", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--repeats", default=3, type=int)
    parser.add_argument("--fixed-slots", action="store_true")
    parser.add_argument("--retry-leaf", action="store_true")
    parser.add_argument("--plan-sensitivity", action="store_true",
                        help="compare the original plan with an explicit condition from the issue")
    args = parser.parse_args()
    args.out.mkdir()
    encoder = load_encoder(args.encoder)
    options = {k: Path(v) for k, v in json.loads(args.host_fallback.read_text())[args.task.name].items()}
    if args.replay.name.endswith(".json.gz"):
        with gzip.open(args.replay, "rt", encoding="utf-8") as stream:
            trial = json.load(stream)
        saved = next(entry for entry in trial["agent"]["requests"] if any(
            call["function"]["name"] == "batch" for call in
            entry.get("response", {}).get("choices", [{}])[0].get("message", {}).get("tool_calls", [])))
    else:
        opener = gzip.open if args.replay.suffix == ".gz" else open
        with opener(args.replay, "rt", encoding="utf-8") as stream:
            next(stream)
            step = next(row for row in map(json.loads, stream) if row["tools"] == ["batch"])
        saved = step["requests"][0]
    declaration = completion(saved["response"])
    history = saved["request"]["messages"]
    if declaration in history:
        history = history[:history.index(declaration)]
    call = declaration["tool_calls"][0]
    plan = call_arguments(call)
    targets = [(t["tool"], resource_id(t["file"])) for t in plan["targets"]]
    with (args.out / "config.json").open("w") as stream:
        json.dump(dict(source=str(args.replay), target_task=args.task.name, targets=targets,
                       plan=plan, seed=825, repeats=args.repeats, fixed_slots=args.fixed_slots,
                       plan_sensitivity=args.plan_sensitivity, retry_leaf=args.retry_leaf), stream, indent=2)

    def grading(patch):
        if not patch:
            return {"valid": True, "success": False, "reason": "no complete batch committed"}
        with sandbox(args.image, **options) as verifier:
            return verifier.grade(args.task, patch)

    rng = random.Random(825)
    jobs = []
    with ThreadPoolExecutor(max_workers=2) as graders:
        for repeat in range(args.repeats):
            modes = ["fork-original", "fork-explicit-condition"] if args.plan_sensitivity else [
                "normal", "fork", "tool"]
            rng.shuffle(modes)
            for mode in modes:
                trace, events = [], []
                api = DeepSeek(trace, timeout=60)
                started = perf_counter()
                data = dict(task=args.task.name, mode=mode, repeat=repeat, events=events, requests=trace)
                patch = ""
                try:
                    if mode == "normal":
                        prompt = message("user", "Implement these decided changes now. Use one edits call per file. "
                                         + json.dumps(plan, ensure_ascii=False))
                        schema = [t for t in TOOLS if t["function"]["name"] in {name for name, _ in targets}]
                        reply = completion(api.chat("direct", history + [prompt], tools=schema, max_tokens=5200))
                    else:
                        continued = history + [declaration, message("tool", "Batch declaration recorded.",
                                                                     tool_call_id=call["id"])]
                        active_plan = plan
                        if mode == "fork-explicit-condition":
                            active_plan = dict(plan, plan=plan["plan"] +
                                " An empty string key must reach the fallback logic. Update the "
                                "outer truthiness guard so the empty scalar is still processed.")
                        reply = execute_batch(api, encoder, "fork" if mode.startswith("fork") else mode,
                                              continued, active_plan, events,
                                              fixed_slots=args.fixed_slots or args.plan_sensitivity,
                                              retry_leaf=args.retry_leaf)
                    calls = reply.get("tool_calls", [])
                    observed = [(c["function"]["name"], resource_id(call_arguments(c).get("file"))) for c in calls]
                    if len(observed) != len(targets) or set(observed) != set(targets):
                        raise ValueError(f"expected both exact file edits, got {observed}")
                    with sandbox(args.image, **options) as stage:
                        for item in calls:
                            name = item["function"]["name"]
                            operation(stage, name, call_arguments(item))
                        patch = stage.snapshot()["stdout"]
                except (InferenceError, ValueError, OSError, KeyError) as exc:
                    data["error"] = str(exc)
                data.update(seconds=perf_counter() - started, patch=patch)
                jobs.append((data, graders.submit(grading, patch)))
                print(repeat, mode, round(data["seconds"], 2), data.get("error", "patch ready"), flush=True)
        with (args.out / "trials.jsonl").open("x") as table:
            for data, future in jobs:
                score = future.result()
                data["grade"] = score
                output = f'{data["repeat"]}.{data["mode"]}.json.gz'
                with gzip.open(args.out / output, "wt", encoding="utf-8") as stream:
                    json.dump(data, stream, ensure_ascii=False)
                row = {k: data[k] for k in ("task", "mode", "repeat", "seconds")}
                row.update(success=score.get("success", False), trace=output, error=data.get("error"))
                table.write(json.dumps(row) + "\n")
                table.flush()


if __name__ == "__main__":
    main()
