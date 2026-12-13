"""Render committed outputs as native tool calls or reversible folded views."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path

from bench import OPERATIONS
from inference import message
from tasks import TASKS


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def reference(value):
    return sha256(encode(value).encode()).hexdigest()


def render(task, outputs, *, fold=False):
    calls = []
    stored = {}
    spoken = []
    for target, value in outputs.items():
        kind = task.targets[target]
        if kind == "speak":
            spoken.append(f"{target}\n{value}")
            continue
        field = OPERATIONS[kind][0]
        digest = reference([kind, target, value])
        if fold:
            stored[digest] = [kind, target, value]
            content = {"folded": digest}
        else:
            content = value
        calls.append(dict(id=f"call_join_{digest[:24]}", type="function", function=dict(
            name=kind, arguments=encode({field: target, "content": content}),
        )))
    if fold:
        return {"spoken": spoken, "tool_call_view": calls}, stored
    fields = {"tool_calls": calls} if calls else {}
    return message("assistant", "\n\n".join(spoken) if spoken else None, **fields)


def unfold(task, view, stored):
    outputs = {}
    spoken = {}
    for section in view["spoken"]:
        target, body = section.split("\n", 1)
        spoken[target] = body
    for call in view["tool_call_view"]:
        function = call["function"]
        kind = function["name"]
        args = json.loads(function["arguments"])
        field = OPERATIONS[kind][0]
        target = args[field]
        digest = args["content"]["folded"]
        commit = stored[digest]
        if commit[:2] != [kind, target] or reference(commit) != digest:
            raise ValueError(f"fold reference mismatch for {target}")
        outputs[target] = commit[2]
    # The current benchmark scopes either speak or write/edit.
    if spoken and outputs:
        raise ValueError("mixed folded scopes are unsupported")
    return render(task, outputs or spoken)


def read_rows(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("task", choices=TASKS)
    parser.add_argument("mode")
    parser.add_argument("repeat", type=int)
    parser.add_argument("--fold", action="store_true")
    args = parser.parse_args()
    row = next((item for item in read_rows(args.trace) if (item.get("task"), item.get("mode"),
               item.get("repeat")) == (args.task, args.mode, args.repeat)), None)
    if not row or "outputs" not in row:
        parser.error("no committed outputs for that trial")
    task = TASKS[args.task]
    if args.fold:
        view, originals = render(task, row["outputs"], fold=True)
        assert unfold(task, view, originals) == render(task, row["outputs"])
        result = dict(view=view, originals=originals)
    else:
        result = render(task, row["outputs"])
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
