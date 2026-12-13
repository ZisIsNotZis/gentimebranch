"""Replay a real pre-write checkpoint against a fresh short-task fixture."""
import argparse
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from direct_workloads import toolbox
from inference import InferenceError
from qwen_provider import LocalQwen
from short_branch_dataset import cases
from tool_arguments import arguments
from unified_branch import UnifiedTurn


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    with gzip.open(args.archive, "rt") as file:
        archive = json.load(file)
    request = next(row["request"] for row in archive["agent"]["requests"] if row["label"] == args.label)
    _, inputs, score = cases("dev")[archive["task"]]
    trace, events = [], []
    api = LocalQwen(trace, file_bundle=True)
    error = None
    with TemporaryDirectory() as scratch:
        workspace = Path(scratch)
        for name, value in inputs.items():
            path = workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value)
        tools, execute = toolbox(SimpleNamespace(workspace=workspace, cwd="/app"))
        turn = UnifiedTurn(api, None, request["messages"], tools, "branch-tool", events,
                           0, float("inf"), "/app", lambda path: execute("read", {"file": path}))
        try:
            response = turn.run()
            for call in response.get("tool_calls", []):
                execute(call["function"]["name"], arguments(call))
        except (InferenceError, OSError, ValueError, KeyError) as exc:
            error = str(exc)
        grade = score(workspace)
    with gzip.open(args.out, "xt") as file:
        json.dump(dict(archive=str(args.archive), label=args.label, grade=grade, events=events,
                       requests=trace, logical_seconds=api.ticks / 200, error=error), file)
    print(grade, events, api.ticks / 200, error)


if __name__ == "__main__":
    main()
