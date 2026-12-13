"""Compare materializing known targets at real pre-write checkpoints."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace

from direct_agent import TURN_CAP
from direct_workloads import toolbox
from inference import InferenceError, completion, function, message
from qwen_provider import MODEL, LocalQwen
from qwen_turn_fork import native_tool_turn
from short_branch_dataset import VERSION, cases
from swe_agent import tool_message
from tool_arguments import arguments, validate_tool
from unified_branch import FILE_BATCH, UnifiedTurn


MODES = ("normal", "branch-tool+prefix", "branch-tool+bundle")


def checkpoint(path):
    with gzip.open(path, "rt") as file:
        archive = json.load(file)
    for entry in archive["agent"]["requests"]:
        calls = completion(entry["response"]).get("tool_calls", [])
        operations = [item["function"]["name"] for item in calls]
        if not set(operations) <= {"read", "list_files"}:
            if not operations or not set(operations) <= {"write", "edits"}:
                raise ValueError(f"expected a single ready file group in {path}")
            targets = [(name, arguments(call)["file"]) for name, call in zip(operations, calls)]
            if len({path for _, path in targets}) != len(targets):
                raise ValueError(f"duplicate ready target in {path}")
            return entry, calls, targets
    raise ValueError(f"no mutation checkpoint in {path}")


def compact_group(api, history, tools, targets):
    schemas = {tool["function"]["name"]: tool["function"]["parameters"]["properties"]["content"]
               for tool in tools if tool["function"]["name"] in ("write", "edits")}
    item_schemas = [schemas[name] for name, _ in targets]
    items = item_schemas[0] if all(item == item_schemas[0] for item in item_schemas) else {"anyOf": item_schemas}
    submit = function("deliver", "Submit one actual content value per target, in the listed order.",
                      {"contents": {"type": "array", "minItems": len(targets),
                                    "maxItems": len(targets), "items": items}})
    locations = "\n".join(f"{index + 1}. {name} {path}" for index, (name, path) in enumerate(targets))
    request = message("user", "Complete these ready file changes in order using the deliver tool:\n" + locations)
    reply = completion(api.chat("compact", history + [request], tools=[submit], max_tokens=TURN_CAP,
                                tool_choice={"type": "function", "function": {"name": "deliver"}}))
    calls = reply.get("tool_calls", [])
    if len(calls) != 1 or calls[0]["function"]["name"] != "deliver":
        raise InferenceError("expected one compact delivery")
    contents = validate_tool(submit, arguments(calls[0]))["contents"]
    if len(contents) != len(targets):
        raise InferenceError("wrong number of compact contents")
    return [tool_message(name, {"file": path, "content": content})
            for (name, path), content in zip(targets, contents, strict=True)]


def run(task, fixture, entry, ordinary, targets, mode, repeat=0):
    _, inputs, grade = fixture
    events, requests = [], []
    with TemporaryDirectory() as scratch:
        workspace = Path(scratch)
        for name, value in inputs.items():
            path = workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value)
        tools, execute = toolbox(SimpleNamespace(workspace=workspace, cwd="/app"))
        error = None
        start = perf_counter()
        if mode == "normal":
            calls = ordinary
            requests.append(entry)
            logical_seconds = entry["response"]["usage"]["completion_tokens"] / 200
            wall_seconds = entry["seconds"]
        else:
            api = LocalQwen(requests, file_bundle=True, virtual_branches=False,
                            bundle_leaf="raw" if mode in ("branch-tool+prefix", "staged") else "chat")
            turn = UnifiedTurn(api, None, entry["request"]["messages"], tools, "branch-tool",
                               events, 0, float("inf"), "/app",
                               lambda path: execute("read", {"file": path}))
            try:
                if mode.startswith("native-"):
                    calls = native_tool_turn(api, entry["request"]["messages"], tools, cap=TURN_CAP,
                                             fork=mode=="native-rolling", events=events)["tool_calls"]
                elif mode == "staged":
                    reply = completion(api.chat("staged-declaration", turn.history, tools=[FILE_BATCH],
                                                max_tokens=TURN_CAP, tool_choice={
                                                    "type": "function",
                                                    "function": {"name": FILE_BATCH["function"]["name"]},
                                                }))
                    declarations = reply.get("tool_calls", [])
                    if len(declarations) != 1 or declarations[0]["function"]["name"] != FILE_BATCH["function"]["name"]:
                        raise InferenceError("expected one staged file declaration")
                    declarations, plans = turn.bundle_calls(declarations)
                    calls = turn.files(declarations, "", False, plans)
                elif mode == "compact":
                    calls = compact_group(api, entry["request"]["messages"], tools, targets)
                else:
                    declared = [tool_message(name, {"file": path}) for name, path in targets]
                    calls = turn.files(declared, "", True)
            except (InferenceError, OSError, KeyError, ValueError) as exc:
                calls, error = [], str(exc)
            logical_seconds = api.ticks / 200
        applied = 0
        for call in calls:
            try:
                execute(call["function"]["name"], arguments(call))
                applied += 1
            except (OSError, ValueError, KeyError) as exc:
                error = str(exc)
                break
        if mode != "normal":
            wall_seconds = perf_counter() - start
        score = grade(workspace)
        outputs = {}
        for path in workspace.rglob("*"):
            if path.is_file():
                name = path.relative_to(workspace).as_posix()
                value = path.read_text()
                if value != inputs.get(name):
                    outputs[name] = value
    row = dict(task=task, mode=mode, repeat=repeat, success=bool(score["success"] and error is None),
               logical_seconds=logical_seconds, agent_seconds=wall_seconds, width=len(targets),
               forks=sum(e["event"] == "fork" for e in events),
               end="generation_error" if error else "materialized", trace=f"{task}.{repeat}.{mode}.json.gz")
    return row, dict(agent=dict(requests=requests, events=events, executed_tools=applied), grade=score, outputs=outputs,
                     error=error, ready_targets=targets,
                     serial_replay_seconds=sum(r.get("response", {}).get("usage", {}).get("completion_tokens", 0)
                                               for r in requests) / 200)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--modes", nargs="+", choices=(*MODES, "compact", "native-serial", "native-rolling", "staged"),
                        default=MODES)
    parser.add_argument("--split", choices=("short-dev", "wave15"), default="short-dev")
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if args.split == "wave15":
        from short_branch_wave15 import VERSION as dataset_version, cases as file_cases
        fixtures = file_cases()
        dataset_source = "short_branch_wave15.py"
    else:
        dataset_version = VERSION
        fixtures = cases("dev")
        dataset_source = "short_branch_dataset.py"
    if args.cases:
        fixtures = {task: fixtures[task] for task in args.cases}
    rng = random.Random(9124)
    jobs = []
    for task in fixtures:
        conditions = list(args.modes)
        rng.shuffle(conditions)
        for repeat in range(args.repeats):
            ordered = conditions if repeat % 2 == 0 else list(reversed(conditions))
            jobs.extend((repeat, task, mode) for mode in ordered)
    args.out.mkdir(parents=True)
    package = Path(__file__).parent
    sources = [Path(__file__), *(package / name for name in (
        dataset_source, "qwen_provider.py", "direct_workloads.py",
        "unified_branch.py", "qwen_turn_fork.py", "tool_arguments.py", "swe_agent.py")), package.parent / "inference.py"]
    (args.out / "config.json").write_text(json.dumps(dict(
        provider="qwen-local", model=MODEL, reasoning_effort="low", cap=TURN_CAP, schedule=jobs, modes=args.modes,
        scope="ready checkpoint only", dataset=dataset_version, paired_reference=str(args.reference),
        sha256={path.name: sha256(path.read_bytes()).hexdigest() for path in sources}), indent=2))
    checkpoints = {task: checkpoint(args.reference / f"{task}.0.normal.json.gz") for task in fixtures}
    with (args.out / "trials.jsonl").open("x") as journal:
        for repeat, task, mode in jobs:
            row, result = run(task, fixtures[task], *checkpoints[task], mode, repeat)
            with gzip.open(args.out / row["trace"], "wt") as output:
                json.dump(row | result, output, ensure_ascii=False)
            journal.write(json.dumps(row) + "\n")
            journal.flush()
            print(row, flush=True)


if __name__ == "__main__":
    main()
