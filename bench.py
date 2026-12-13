"""Run randomized, paired DeepSeek comparisons for deferred native tool arguments."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import re
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from inference import DeepSeek, InferenceError, completion, function, message
from tasks import TASKS


class ProtocolError(Exception):
    pass


TEXT = {"type": "string"}
EDITS = {"type": "array", "items": {"type": "object", "properties": {"from": TEXT, "to": TEXT},
                                    "required": ["from", "to"], "additionalProperties": False}}
OPERATIONS = {
    "speak": ("section", TEXT, "Submit one standalone section of the answer."),
    "write": ("file", TEXT, "Write the full text for one file."),
    "edits": ("file", EDITS, "Apply an ordered list of exact replacements to one file."),
}
PLAN = function("set_plan", "Record shared decisions, interfaces or prerequisites needed by continuations.",
                {"content": TEXT})
GUIDANCE = ("Decide interfaces, shared constraints and real dependencies before long content. "
            "Use a single tool batch for independent results when helpful. Keep decisions concise. "
            "For a small task, answer directly. Work that needs earlier results can be done directly in order.")
MODES = ("baseline", "prompt", "accumulating", "isolated", "parallel")


def schemas(task, deferred=False, deferred_only=False, *, exact=False, focus=None):
    tools = []
    for kind in dict.fromkeys(task.targets.values()):
        id_field, content, description = OPERATIONS[kind]
        target_type = TEXT
        if exact:
            target_type = {"type": "string", "enum": [
                key for key, operation in task.targets.items()
                if operation == kind and (focus is None or key == focus)
            ]}
        if not deferred_only:
            tools.append(function(kind, description, {id_field: target_type, "content": content}))
        if deferred:
            tools.append(function("defer_" + kind, "Declare a target for independent completion.",
                                  {id_field: TEXT}))
    return tools + ([PLAN] if deferred else [])


def context(task, guided):
    system = "Complete the supplied task using the available submission tools. Use only named targets."
    if guided:
        system += " " + GUIDANCE
    prompt = task.prompt
    if task.fixtures:
        prompt += "\nExisting files:\n" + json.dumps(task.fixtures, indent=2)
    return [message("system", system), message("user", prompt)]


def read_calls(response):
    assistant = completion(response)
    calls = []
    for call in assistant.get("tool_calls", []):
        name = call["function"]["name"]
        try:
            args = json.loads(call["function"]["arguments"])
        except (ValueError, KeyError) as exc:
            raise ProtocolError("invalid JSON tool arguments") from exc
        if not isinstance(args, dict):
            raise ProtocolError("tool arguments must be an object")
        calls.append((call["id"], name, args))
    if not calls:
        raise ProtocolError("missing submission tool calls")
    return assistant, calls


def decode(task, name, args, deferred=False):
    kind = name.removeprefix("defer_") if deferred else name
    if kind not in OPERATIONS:
        raise ProtocolError(f"unknown operation {name}")
    id_field = OPERATIONS[kind][0]
    expected = {id_field} if deferred else {id_field, "content"}
    if args.keys() != expected or not isinstance(args[id_field], str):
        raise ProtocolError(f"wrong argument fields for {name}")
    target = args[id_field]
    if task.targets.get(target) != kind:
        raise ProtocolError(f"unexpected target {target}")
    content = args.get("content")
    if not deferred:
        if kind == "edits":
            if not isinstance(content, list) or not content:
                raise ProtocolError(f"invalid replacement list for {target}")
            for edit in content:
                if (not isinstance(edit, dict) or edit.keys() != {"from", "to"}
                        or not isinstance(edit["from"], str) or not edit["from"]
                        or not isinstance(edit["to"], str)):
                    raise ProtocolError(f"invalid replacement for {target}")
        elif not isinstance(content, str) or not content.strip():
            raise ProtocolError(f"empty or non-text content for {target}")
    return target, content


def bundled_plan(task, api):
    messages = context(task, False)
    messages[0]["content"] = (
        "Declare a batch of outputs with the defer tool. List each exact target once in the"
        " user's requested order. Give shared decisions needed to generate the targets consistently."
        " Resolve real dependencies in the plan if possible. Omit individual deliverables and drafts;"
        " those will be produced later. Keep the plan short."
    )
    messages.append(message("user", "For this first turn, use defer once. The requested work follows in later calls."))
    batch = function("defer", "Declare an ordered batch of deferred outputs.", {
        "targets": {"type": "array", "items": {"type": "string", "enum": list(task.targets)}},
        "plan": TEXT,
    })
    started = perf_counter()
    data = api.chat("plan", messages, tools=[batch], max_tokens=2600)
    return decode_bundled_plan(task, messages, data, perf_counter() - started)


def decode_bundled_plan(task, messages, data, seconds):
    assistant, calls = read_calls(data)
    if len(calls) != 1 or calls[0][1] != "defer":
        raise ProtocolError("expected one defer call")
    call_id, _, args = calls[0]
    targets = args.get("targets")
    if (args.keys() != {"targets", "plan"} or not isinstance(args["plan"], str)
            or not isinstance(targets, list) or not all(isinstance(key, str) for key in targets)
            or len(targets) != len(task.targets) or set(targets) != set(task.targets)):
        raise ProtocolError("invalid batch declaration")
    packet = message("tool", "Batch recorded. Await the next requested target.", tool_call_id=call_id)
    return messages + [assistant, packet], dict.fromkeys(targets), seconds


def prepare(task, api, require_defer=False):
    messages = context(task, True)
    messages[0]["content"] += (
        " For sizeable batches of independent outputs, call set_plan if there are shared decisions,"
        " then use one defer_* call per independent target in the same assistant turn. Each completion"
        " sees the task, plan and all declared target names. Plan must stand on its own."
        " For dependent or simple work, use ordinary full submission calls in the same turn."
        " Submit all requested targets. You may mix independent deferred targets and full calls."
        " Do not defer any target that needs an unresolved sibling's output."
    )
    if require_defer:
        messages[0]["content"] += (
            " In this controlled trial, declare all targets using defer_*."
            " State any prerequisite results in a shared plan before deferring."
        )
    started = perf_counter()
    data = api.chat("plan", messages, tools=schemas(task, True, require_defer), max_tokens=4400)
    assistant, calls = read_calls(data)
    pending = {}
    acknowledgments = []
    plan_seen = False
    for call_id, name, args in calls:
        if name == "set_plan":
            if plan_seen or args.keys() != {"content"} or not isinstance(args["content"], str):
                raise ProtocolError("invalid or duplicate shared plan")
            plan_seen = True
        else:
            deferred = name.startswith("defer_")
            target, content = decode(task, name, args, deferred)
            if target in pending:
                raise ProtocolError(f"duplicate resource {target}")
            pending[target] = content
        acknowledgments.append(message("tool", "Recorded.", tool_call_id=call_id))
    if pending.keys() != task.targets.keys():
        raise ProtocolError(f"missing targets: {sorted(task.targets.keys() - pending.keys())}")
    return messages + [assistant] + acknowledgments, pending, perf_counter() - started


def generate_batch(task, api, mode, plan_context, pending, events, width, exact=False):
    def branch(target, visible):
        kind = task.targets[target]
        id_field = OPERATIONS[kind][0]
        prompt = f"Complete the declared {kind} for {id_field} {target!r} now. Submit exactly that one call."
        if visible:
            prompt += "\nCompleted siblings available as context:\n" + json.dumps(visible, ensure_ascii=False)
        packet = message("user", prompt)
        result = api.chat(target, plan_context + [packet],
                          tools=schemas(task, exact=exact, focus=target), max_tokens=2600)
        _, calls = read_calls(result)
        if len(calls) != 1 or calls[0][1] != kind:
            raise ProtocolError(f"{target}: expected one {kind} call")
        actual, content = decode(task, kind, calls[0][2])
        if actual != target:
            raise ProtocolError(f"expected {target}, received {actual}")
        return content

    generated = {}
    errors = {}
    candidates = [target for target, content in pending.items() if content is None]
    started = perf_counter()
    if mode == "parallel" and candidates:
        with ThreadPoolExecutor(max_workers=width) as workers:
            futures = {workers.submit(branch, target, {}): target for target in candidates}
            for future in as_completed(futures):
                target = futures[future]
                try:
                    generated[target] = future.result()
                except (InferenceError, ProtocolError) as exc:
                    errors[target] = str(exc)
    else:
        for target in candidates:
            try:
                generated[target] = branch(target, generated if mode == "accumulating" else {})
            except (InferenceError, ProtocolError) as exc:
                errors[target] = str(exc)
    events.append(dict(event="join", targets=candidates, completion_order=list(generated),
                       branch_seconds=perf_counter() - started, errors=errors))
    if errors:
        raise ProtocolError(json.dumps(errors))
    return {target: generated[target] if content is None else content
            for target, content in pending.items()}


def direct(task, api, messages, label, exact=False, cap=4400):
    if exact:
        instructions = (" Submit each requested target with its exact identifier and in the requested order."
                        " Think only as much as needed. Put the deliverables in tool calls.")
        messages = [message("system", messages[0]["content"] + instructions)] + messages[1:]
    data = api.chat(label, messages, tools=schemas(task, exact=exact), max_tokens=cap)
    _, calls = read_calls(data)
    outputs = {}
    for _, name, args in calls:
        target, content = decode(task, name, args)
        if target in outputs:
            raise ProtocolError(f"duplicate resource {target}")
        outputs[target] = content
    return outputs


def validate(task, outputs, prior_files=None):
    if not task.tests:
        scores = {}
        for key, criterion in task.criteria.items():
            body = outputs.get(key, "")
            if isinstance(criterion, int):
                scores[key] = bool(body and body.strip().splitlines()[0].strip() == str(criterion))
            else:
                words = re.findall(r"\b[\w’'-]+\b", body)
                scores[key] = 90 <= len(words) <= 130 and all(term.lower() in body.lower() for term in criterion)
        ordered = list(outputs) == list(task.targets)
        return dict(success=all(scores.values()) and ordered, checks=scores, ordered=ordered), None

    files = dict(task.fixtures if prior_files is None else prior_files)
    try:
        for target, content in outputs.items():
            if task.targets[target] == "write":
                files[target] = content
            else:
                value = files[target]
                for edit in content:
                    if value.count(edit["from"]) != 1:
                        raise ProtocolError(f"{target}: replacement must match exactly once")
                    value = value.replace(edit["from"], edit["to"], 1)
                files[target] = value
    except ProtocolError as exc:
        return dict(success=False, output=str(exc), passed=0), None
    missing = task.targets.keys() - files.keys()
    if missing:
        return dict(success=False, output=f"Missing files: {sorted(missing)}", passed=0), files
    with TemporaryDirectory(prefix="branchbench-") as tmp:
        folder = Path(tmp)
        for name, source in files.items():
            (folder / name).write_text(source)
        (folder / "_acceptance.py").write_text(task.tests)
        command = ["bwrap", "--unshare-all", "--die-with-parent", "--clearenv",
                   "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
                   "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
                   "--dev", "/dev", "--proc", "/proc", "--ro-bind", tmp, "/work",
                   "--chdir", "/work", "--", "/usr/bin/python3", "-B", "_acceptance.py"]
        try:
            proc = subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)
        except subprocess.TimeoutExpired:
            return dict(success=False, output="acceptance timed out", passed=0), files
        result = proc.stderr[-5000:]
        if result.startswith("bwrap:"):
            raise RuntimeError(result.strip())
        submitted = outputs.keys() == task.targets.keys() or prior_files is not None
        return dict(success=proc.returncode == 0 and submitted, output=result,
                    passed=len(re.findall(r" \.\.\. ok$", result, flags=re.M))), files


def prices(requests):
    prompt = hit = generated = reasoning = 0
    low = high = estimate = 0.0
    usage_calls = 0
    for entry in requests:
        usage = entry.get("response", {}).get("usage") or {}
        if not usage:
            continue
        usage_calls += 1
        cached = usage.get("prompt_cache_hit_tokens", 0)
        completion_tokens = usage["completion_tokens"]
        prompt += usage["prompt_tokens"]
        hit += cached
        generated += completion_tokens
        reasoning += (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
        peak_price = (cached * 0.006 + (usage["prompt_tokens"] - cached) * 0.30 + completion_tokens * 1.20) / 1e6
        when = datetime.fromtimestamp(entry["utc"], timezone.utc)
        peak = when.weekday() < 5 and (1 <= when.hour < 4 or 6 <= when.hour < 10)
        low += peak_price / 2
        high += peak_price
        estimate += peak_price if peak else peak_price / 2
    return dict(input_tokens=prompt, cached_tokens=hit, output_tokens=generated,
                reasoning_tokens=reasoning, usage_calls=usage_calls, requests=len(requests),
                estimated_usd=estimate, off_peak_usd=low, peak_usd=high)


def trial(task, mode, shared, width, exact=False, direct_cap=4400):
    trace, events = [], []
    api = DeepSeek(trace)
    result = dict(requests=trace, events=events)
    started = perf_counter()
    plan_seconds = 0
    try:
        if mode in ("baseline", "prompt"):
            output = direct(task, api, context(task, mode == "prompt"), "direct", exact, direct_cap)
        else:
            plan, plan_trace, plan_error = shared
            result["plan_requests"] = plan_trace
            plan_seconds = plan[2] if plan else sum(e["seconds"] for e in plan_trace)
            if plan_error:
                raise ProtocolError(plan_error)
            output = generate_batch(task, api, mode, plan[0], plan[1], events, width, exact)
        result["outputs"] = output
        score, files = validate(task, output)
        result["first"] = score
        result["final"] = score
        if files is not None:
            result["first_files"] = files
        if files is not None and not score["success"]:
            repair_context = context(task, True) + [message("user",
                "Acceptance failed. Submit only corrections via tools. Current files:\n"
                + json.dumps(files, ensure_ascii=False) + "\nAcceptance output:\n" + score["output"])]
            correction = direct(task, api, repair_context, "repair", exact, direct_cap)
            result["correction"] = correction
            result["final"], result["final_files"] = validate(task, correction, files)
    except (InferenceError, ProtocolError) as exc:
        result["error"] = str(exc)
    result.setdefault("final", dict(success=False))
    result["seconds"] = perf_counter() - started + plan_seconds
    result["plan_seconds"] = plan_seconds
    result["usage"] = prices(result.get("plan_requests", []) + trace)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", nargs="+", choices=TASKS, default=list(TASKS))
    parser.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=71)
    parser.add_argument("--width", type=int, default=6)
    policy = parser.add_mutually_exclusive_group()
    policy.add_argument("--require-defer", action="store_true", help="force per-target deferred calls")
    policy.add_argument("--bundled-plan", action="store_true", help="declare the batch in a single call")
    parser.add_argument("--direct-cap", type=int, default=4400)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if min(args.repeats, args.width, args.direct_cap) < 1:
        parser.error("repeats and width must be positive")
    rng = random.Random(args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x") as stream:
        stream.write(json.dumps(dict(config=vars(args) | {"out": str(args.out)}, id=str(uuid4()))) + "\n")
        for repeat in range(args.repeats):
            tasks = args.tasks.copy()
            rng.shuffle(tasks)
            for name in tasks:
                task = TASKS[name]
                modes = args.modes.copy()
                rng.shuffle(modes)
                shared = None
                for mode in modes:
                    if shared is None and mode in MODES[2:]:
                        plan_trace = []
                        try:
                            planner = DeepSeek(plan_trace)
                            plan = (bundled_plan(task, planner) if args.bundled_plan else
                                    prepare(task, planner, args.require_defer))
                            shared = (plan, plan_trace, None)
                        except (ProtocolError, InferenceError) as exc:
                            shared = (None, plan_trace, str(exc))
                    result = trial(task, mode, shared, args.width, args.bundled_plan, args.direct_cap)
                    result.update(task=name, mode=mode, repeat=repeat)
                    stream.write(json.dumps(result, ensure_ascii=False) + "\n")
                    stream.flush()
                    print(f"{repeat} {name:11} {mode:12} {result['seconds']:6.2f}s "
                          f"{result['final']['success']} {result.get('error', '')}", flush=True)


if __name__ == "__main__":
    main()
