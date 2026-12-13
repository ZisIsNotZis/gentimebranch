"""Shared DeepSeek agent loop for the three benchmark modes."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import PurePosixPath
from time import perf_counter
from uuid import uuid4

from dsml_probe import OPEN, STRING
from dsml_runtime import generate, generate_slots
from tool_arguments import arguments as call_arguments

from inference import DeepSeek, InferenceError, completion, function, message


REPLACEMENTS = {"type": "array", "minItems": 1, "items": {"type": "object",
    "properties": {"from": STRING, "to": STRING}, "required": ["from", "to"]}}
TOOLS = [
    function("write", "Write a complete, nonempty UTF-8 file.", {"file": STRING, "content": STRING}),
    function("edits", "Apply exact text replacements in one file.",
             {"file": STRING, "content": REPLACEMENTS}),
]
BATCH = function("batch", "Declare independent changes ready to generate from your current context.", {
    "plan": STRING, "targets": {"type": "array", "items": {"type": "object",
        "properties": {"file": STRING, "tool": {"type": "string", "enum": ["write", "edits"]}},
        "required": ["file", "tool"]}},
})
SYSTEM = ("Resolve the issue in the worktree. Inspect the repository, implement the change, and run "
          "relevant available tests. Use edits or write to modify files. Finish with a brief status.")
RULES = (" Use batch when at least two files have independently specified changes and "
         "all needed source has already been read. Put shared decisions and interfaces in plan. "
         "Continue inspecting or editing directly when changes depend on unseen results.")


def edit_value(existing, changes):
    if not isinstance(changes, list) or not changes:
        raise ValueError("content needs a nonempty replacement array")
    for edit in changes:
        if not isinstance(edit, dict) or set(edit) != {"from", "to"}:
            raise ValueError("replacement fields must be from and to")
        before, after = edit["from"], edit["to"]
        if not isinstance(before, str) or not before or not isinstance(after, str) or existing.count(before) != 1:
            raise ValueError("replacement needs exactly one occurrence of nonempty text")
        existing = existing.replace(before, after, 1)
    return existing


def resource_id(file, cwd="/app"):
    if not isinstance(file, str) or not file or "\x00" in file:
        raise ValueError("file must be a nonempty path")
    path = PurePosixPath(file)
    if path.is_absolute():
        if not path.is_relative_to(cwd):
            raise ValueError("absolute file must be inside the benchmark workspace")
        path = path.relative_to(cwd)
    if not path.parts or any(part in (".git", "..") for part in path.parts):
        raise ValueError("file must be inside the checked-out project")
    return path.as_posix()


def operation(environment, name, args):
    if name not in ("write", "edits") or set(args) != {"file", "content"} or not isinstance(args["file"], str):
        raise ValueError("unknown tool or invalid file arguments")
    path = (environment.workspace / resource_id(args["file"], environment.cwd)).resolve()
    if not path.is_relative_to(environment.workspace) or ".git" in path.relative_to(environment.workspace).parts:
        raise ValueError("file must be inside the checked-out project")
    if name == "write":
        content = args["content"]
        if not isinstance(content, str) or not content.strip():
            raise ValueError("write content must contain non-whitespace text")
    else:
        content = edit_value(path.read_text(), args["content"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return f"Updated {args['file']}.", None


def tool_message(name, args):
    return dict(id="call_" + uuid4().hex[:16], type="function",
                function=dict(name=name, arguments=json.dumps(args, ensure_ascii=False)))


def execute_batch(api, encoder, mode, history, args, events, *, isolate_leaf=True, fixed_slots=False, retry_leaf=False):
    targets, plan = args.get("targets"), args.get("plan")
    if not isinstance(plan, str) or not isinstance(targets, list) or not 2 <= len(targets) <= 6:
        raise ValueError("batch needs shared plan and two to six targets")
    for target in targets:
        if (not isinstance(target, dict) or target.keys() != {"tool", "file"}
                or target["tool"] not in ("write", "edits") or not isinstance(target["file"], str)):
            raise ValueError("invalid batch target")
    expected = [(target["tool"], resource_id(target["file"])) for target in targets]
    if len({file for _, file in expected}) != len(expected):
        raise ValueError("duplicate batch target")
    events.append(dict(event="batch_declared", targets=expected))
    if mode == "fork":
        # Convert the current declaration into a generation instruction in the
        # model-visible prefix. Earlier committed calls and results stay intact.
        context = [dict(m) for m in history[:-2]]
        context[0]["tools"] = TOOLS
        context.append(message("user",
            "Generate these declared file calls in one block. A pending value in an earlier call "
            "is a placeholder. Use the original repository evidence and plan for each file. "
            "Close the current parameter as soon as its value is complete. Shared plan: "
            + plan + "\n" + json.dumps(targets)))
        prefix = encoder.encode_messages(context, thinking_mode="chat")
        if fixed_slots:
            answer, calls, rebuilt = generate_slots(api, prefix, expected, events, retry_leaf=retry_leaf)
        else:
            answer, calls, rebuilt = generate(api, prefix, events, initial_text="\n\n" + OPEN + "\n",
                                              cut_stream=True, isolate_leaf=isolate_leaf)
        events.append(dict(event="raw_materialized", text=rebuilt))
        if {(name, resource_id(args.get("file"))) for name, args in calls} != set(expected) or len(calls) != len(expected):
            raise InferenceError("materialized DSML calls differ from declaration")
        by_target = {(name, resource_id(args["file"])): args for name, args in calls}
        ordered = [tool_message(name, by_target[name, file]) for name, file in expected]
    else:
        def child(target):
            name, file = target
            selected = next(tool for tool in TOOLS if tool["function"]["name"] == name)
            response = api.chat(f"batch:{file}", history + [
                message("user", f"Complete {name} for {file!r}. Submit that one declared tool call.")],
                tools=[selected], max_tokens=3300)
            calls = completion(response).get("tool_calls", [])
            if len(calls) != 1 or calls[0]["function"]["name"] != name or resource_id(call_arguments(calls[0]).get("file")) != file:
                raise InferenceError("branch failed target validation")
            return calls[0]
        with ThreadPoolExecutor(max_workers=6) as pool:
            ordered = list(pool.map(child, expected))
        events.append(dict(event="join", files=[file for _, file in expected]))
        answer = ""
    return message("assistant", answer, reasoning_content="", tool_calls=ordered)


def run(instruction, environment, mode, encoder, *, turns, seconds, checkpoint=None, fork_policy="inline"):
    from direct_agent import workspace_tools
    from tool_arguments import validate_tool

    requests, events = [], []
    api = DeepSeek(requests, timeout=60)
    start = perf_counter()
    messages = [message("system", SYSTEM + (RULES if mode != "normal" else "")),
                message("user", instruction)]
    work_tools, execute = workspace_tools(environment)
    work_schemas = {tool["function"]["name"]: tool for tool in work_tools}
    schemas = work_tools + ([BATCH] if mode != "normal" else [])
    end = "turn_budget"
    def record():
        return dict(mode=mode, end=end, seconds=perf_counter() - start,
                    requests=requests, events=events, messages=messages)

    for turn in range(turns):
        if checkpoint and turn:
            checkpoint(record())
        if perf_counter() - start > seconds:
            end = "wall_budget"
            break
        try:
            for attempt in range(2):
                try:
                    response = api.chat(f"agent:{turn}:{attempt}", messages, tools=schemas, max_tokens=5200)
                    assistant = completion(response)
                    break
                except InferenceError as exc:
                    events.append(dict(event="inference_failure", turn=turn, attempt=attempt, error=str(exc)))
                    entry = requests[-1]
                    transient = (entry.get("status") in {429, 500, 502, 503, 504}
                                 or entry.get("error") is not None and entry.get("status") in {None, 200})
                    if not transient or attempt:
                        raise
        except InferenceError:
            end = "inference_failure"
            break
        messages.append(assistant)
        calls = assistant.get("tool_calls", [])
        if not calls:
            end = "assistant_finished"
            break
        if mode != "normal" and len(calls) == 1 and calls[0]["function"]["name"] == "batch":
            declaration = calls[0]
            messages.append(message("tool", "Batch declaration recorded.", tool_call_id=declaration["id"]))
            try:
                assistant = execute_batch(api, encoder, mode, messages, call_arguments(declaration), events,
                                          fixed_slots=fork_policy == "slots")
                if not assistant.get("reasoning_content"):
                    assistant["reasoning_content"] = "The declared file changes have been generated."
                messages.append(assistant)
                calls = assistant["tool_calls"]
            except (InferenceError, ValueError, KeyError) as exc:
                events.append(dict(event="batch_failure", error=str(exc), turn=turn))
                messages[-1]["content"] = f"Batch generation failed: {exc}. Continue with ordinary editing."
                continue
        for call in calls:
            name = call["function"]["name"]
            try:
                values = validate_tool(work_schemas[name], call_arguments(call))
                output = execute(name, values)
            except (OSError, ValueError, KeyError) as exc:
                output = f"Tool error: {exc}"
            event = dict(event="tool_result", turn=turn, call=call["id"], tool=name, output=output[:26000])
            if len(output) > 26000:
                event["full_output"] = output
            events.append(event)
            messages.append(message("tool", event["output"], tool_call_id=call["id"]))
    return record()
