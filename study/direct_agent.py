"""Nonstreaming automatic argument continuations and deferred native tools."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
import re
from time import perf_counter

from dsml_probe import END_CALLS, END_INVOKE, END_PARAMETER, EOS, OPEN, STRING
from dsml_runtime import INVOKE, canonical, fields, parse_calls
from inference import DeepSeek, InferenceError, MODEL, function, message
from swe_agent import TOOLS as FILE_TOOLS, call_arguments, operation as file_operation, resource_id, tool_message
from tool_arguments import validate_tool


NAMES = {tool["function"]["name"] for tool in FILE_TOOLS}
TURN_CAP = int(os.getenv("GENTIME_TURN_MAX_TOKENS", "10000"))
CLOSE_THINK = re.compile(r"</think>|<｜end▁of▁thinking｜>")
PARTIAL = re.compile(r'<(｜{1,2}DSML｜{1,2} )parameter$')
CONTENT_BY_TOOL = {"write": ' name="content" string="true">', "edits": ' name="content" string="false">'}
CONTENT_STOPS = list(CONTENT_BY_TOOL.values())
CALLS_END = re.compile(r"</｜{1,2}DSML｜{1,2} calls>")
TURN_END = re.compile("|".join(map(re.escape, (EOS, "<｜User｜>", "<｜Assistant｜>"))))
PARENT_STOPS = [*CONTENT_STOPS, END_CALLS, "</｜｜DSML｜｜ calls>", EOS, "<｜User｜>"]
VALUE_STOPS = [END_PARAMETER, "</｜｜DSML｜｜ parameter>", "</｜DSML｜>", "</｜｜DSML｜｜>"]
VISIBLE_CLOSE = re.compile("|".join(map(re.escape, VALUE_STOPS)))
SYSTEM = ("Solve the task. Inspect available files as needed, use the file tools to make changes, "
          "and use validation tools when appropriate. Finish with a brief status.")
GUIDANCE = ("Before writing, record the shared interfaces, dependencies and edge cases that affect the changes. "
            "Trace a public edge case through existing control flow before changing it. "
            "Keep these decisions concise and draft the bodies only in the tool arguments. "
            "Emit consecutive calls in one turn when their contents can be generated before seeing any tool result. "
            "If later work requires a specific result, wait for it.")
AUTO_GUIDANCE = ("In a previously started call, an empty edits array or [pending] means the harness is filling "
                 "that argument. Continue with the next already-decided invocation. Never copy a placeholder "
                 "into a new argument.")
LEAN_GUIDANCE = ("Before emitting file-only declarations, keep the shared plan brief. Record only decisions "
                 "that a file author cannot directly recover from the specification. Do not draft or rehearse individual "
                 "file content in the planning turn. If all content is determined by the available facts, declare all ready "
                 "files in this turn. Use subsequent inspection only to resolve uncertainty about a specific requirement.")
READY_GUIDANCE = ("Use the current requirements directly for ready independent prose files. Emit all required "
                  "file-only declarations together when their contents can already be produced from the facts supplied. "
                  "Keep visible text blank during declarations. Read only to resolve a specific missing fact. "
                  "After successful writes, finish when all requested paths have been delivered.")
DEFER = ("For write and edits, declare only the file as requested by their schemas. "
         "The omitted content will be generated from the current conversation. "
         "Other tools receive their full arguments.")


def complete_from_prefix(api, level, prefix, cap, stops=None):
    body = dict(model=MODEL, prompt=prefix, max_tokens=cap, temperature=0)
    if stops:
        body["stop"] = stops
    result = api.request(level, "/beta/completions", body)
    choice = result["choices"][0]
    if choice["finish_reason"] != "stop":
        raise InferenceError(f'{level}: {choice["finish_reason"]}')
    return choice["text"]


def next_content(text):
    """An omitted stop is only reconstructed within an open, identified call."""
    match = PARTIAL.search(text)
    if not match:
        return None
    prior = canonical(text[:match.start()])
    start = prior.find(OPEN)
    if start < 0 or END_CALLS in prior[start:] or TURN_END.search(prior[start:]):
        return None
    invocations = list(INVOKE.finditer(prior, start))
    if not invocations:
        return None
    last = invocations[-1]
    name = last[1]
    if name not in NAMES:
        return None
    args = fields(prior[last.end():])
    if set(args) != {"file"} or not isinstance(args["file"], str):
        return None
    return name, args["file"], CONTENT_BY_TOOL[name]



def argument_value(text, name):
    """Handle both response forms observed when the service sees a stop."""
    if name == "edits":
        source = text.lstrip()
        try:
            decoded, end = json.JSONDecoder().raw_decode(source)
            tail = source[end:].lstrip()
            if not isinstance(decoded, list) or (tail and not VISIBLE_CLOSE.match(tail)):
                raise ValueError("expected a single replacement array")
        except ValueError as exc:
            raise InferenceError("invalid edit argument") from exc
        return source[:end]
    close = VISIBLE_CLOSE.search(text)
    return text[:close.start()] if close else text



def end_of_current_turn(text):
    """Discard fabricated role transitions beyond the first closed tool block."""
    stop = TURN_END.search(text)
    limit = stop.start() if stop else len(text)
    close = CALLS_END.search(text, 0, limit)
    if close:
        limit = close.end()
    return text[:limit]


def restore_call_close(text):
    """The omitted stop can be inferred only after a complete invocation."""
    normalized = canonical(text)
    if OPEN in normalized and END_CALLS not in normalized and normalized.rstrip().endswith(END_INVOKE):
        parse_calls(normalized + END_CALLS)
        return text + END_CALLS
    return text

def unpack(text):
    thinking = CLOSE_THINK.search(text)
    reasoning, body = (text[:thinking.start()], text[thinking.end():]) if thinking else ("", text)
    speech, calls = parse_calls(body)
    boundary = "explicit" if thinking else "tool-opener" if calls else "unknown"
    if boundary == "tool-opener":
        reasoning, speech = speech, ""
    return message("assistant", speech, reasoning_content=reasoning,
                   tool_calls=[tool_message(name, args) for name, args in calls]), boundary


def legacy_prefix_turn(api, encoder, history, tools, mode, events, turn, *, deadline=float("inf"), cwd="/app"):
    context = [dict(history[0], tools=tools), *history[1:]]
    prefix = encoder.encode_messages(context, thinking_mode="thinking", reasoning_effort="low")
    if mode == "prefix-control":
        return unpack(restore_call_close(end_of_current_turn(complete_from_prefix(api, f"prefix-control:{turn}", prefix, TURN_CAP))))

    def leaf(parent, name, file):
        if perf_counter() >= deadline:
            raise InferenceError("wall budget exhausted before argument request")
        value = complete_from_prefix(api, f"arg:{turn}:{file}", prefix + parent, TURN_CAP, VALUE_STOPS)
        return argument_value(value, name)

    parent = ""
    pieces = []
    pending = []
    resources = set()
    with ThreadPoolExecutor(max_workers=8) as pool:
        for index in range(17):
            if perf_counter() >= deadline:
                raise InferenceError("wall budget exhausted before parent continuation")
            generated = complete_from_prefix(api, f"parent:{turn}:{index}", prefix + parent, TURN_CAP, PARENT_STOPS)
            chunk = end_of_current_turn(generated)
            if chunk != generated:
                events.append(dict(event="discarded_after_turn", turn=turn, chars=len(generated)-len(chunk)))
            hit = next_content(parent + chunk)
            if hit is None:
                pieces.append(chunk)
                break
            if index == 16:
                raise InferenceError("argument limit reached")
            name, file, suffix = hit
            resource = resource_id(file, cwd)
            if resource in resources:
                events.append(dict(event="repeat_target", turn=turn, file=file))
                break
            resources.add(resource)
            parent += chunk + suffix
            pieces.append(chunk + suffix)
            start = perf_counter()
            future = pool.submit(leaf, parent, name, file) if mode != "serial" else None
            if future is None:
                value = leaf(parent, name, file)
                pieces.append(value)
            else:
                pieces.append(future)
            pending.append(file)
            events.append(dict(event="fork", turn=turn, file=file, at=start))
            closing = END_PARAMETER + "\n" + END_INVOKE + "\n"
            parent += ("[]" if name == "edits" else "[pending]") + closing
            pieces.append(closing)
        started = perf_counter()
        text = "".join(p if isinstance(p, str) else p.result() for p in pieces)
        if pending:
            events.append(dict(event="join", turn=turn, files=pending, wait=perf_counter()-started))
    return unpack(restore_call_close(text))


def workspace_tools(environment):
    def local_path(file):
        if file == ".":
            return file
        relative = resource_id(file, environment.cwd)
        if not (environment.workspace / relative).resolve().is_relative_to(environment.workspace):
            raise ValueError("path must stay inside the workspace")
        return relative

    def read(file, start=1, lines=200):
        path = (environment.workspace / resource_id(file, environment.cwd)).resolve()
        if not path.is_relative_to(environment.workspace) or not 1 <= lines or not 1 <= start:
            raise ValueError("invalid path or requested range")
        limit = min(lines, 500)
        with path.open(errors="replace") as stream:
            from itertools import islice
            selected = "".join(islice(stream, start - 1, start + limit - 1))
        if len(selected) > 24000 or lines > limit:
            return selected[:24000] + "\n[Read limited to 500 lines and 24,000 characters; use another range if needed.]"
        return selected

    def list_files(prefix=".", pattern="*"):
        path = environment.workspace if prefix == "." else environment.workspace / resource_id(prefix, environment.cwd)
        if not path.resolve().is_relative_to(environment.workspace):
            raise ValueError("invalid prefix")
        matches = [str(f.relative_to(environment.workspace)) for f in path.rglob(pattern)
                   if f.is_file() and ".git" not in f.relative_to(environment.workspace).parts]
        return "\n".join(sorted(matches)[:350])

    schemas = [
        function("read", "Read a range of UTF-8 file lines. Starts at line 1.",
                 {"file": STRING, "start": {"type": "integer"}, "lines": {"type": "integer"}}, ["file"]),
        function("list_files", "List project files recursively. Use prefix '.' and pattern '*' for everything.",
                 {"prefix": STRING, "pattern": STRING}, []),
        function("search", "Search workspace files for an extended regular expression.",
                 {"pattern": STRING, "prefix": STRING}, ["pattern"]),
        function("diff", "Show unstaged changes in a Git worktree.", {}, []),
        function("test", "Run pytest on workspace paths or test selectors. Omit paths to run discovery.",
                 {"paths": {"type": "array", "items": STRING}}, []),
        *FILE_TOOLS,
    ]

    def execute(name, args):
        if name == "read":
            return read(**args)
        if name == "list_files":
            return list_files(**args)
        if name == "search":
            prefix = local_path(args.get("prefix", "."))
            if (environment.workspace / ".git").exists():
                command = ["git", "--no-pager", "grep", "-n", "-E", "-e", args["pattern"], "--", prefix]
            else:
                command = ["grep", "-r", "-n", "-E", "--exclude-dir=.git", "--", args["pattern"], prefix]
        elif name == "diff":
            command = ["git", "--no-pager", "diff", "--no-ext-diff", "--"]
        elif name == "test":
            paths = []
            for selector in args.get("paths", []):
                path, separator, node = selector.partition("::")
                relative = local_path(path)
                if relative.startswith("-"):
                    raise ValueError("expected a workspace test path")
                paths.append(relative + separator + node)
            command = ["python3", "-m", "pytest", "--", *paths]
        else:
            return file_operation(environment, name, args)[0]
        return json.dumps(environment.run_argv(command))

    return schemas, execute


def response(api, label, history, tools, cap=TURN_CAP, *, thinking=True):
    choice = api.chat(label, history, tools=tools, max_tokens=cap, thinking=thinking)["choices"][0]
    if choice["finish_reason"] not in ("stop", "tool_calls"):
        raise InferenceError(f'{label}: {choice["finish_reason"]}')
    return choice["message"]



class DeferredError(InferenceError):
    def __init__(self, declaration, error):
        super().__init__(str(error))
        self.declaration = declaration


def deferred_turn(api, history, schemas, full, events, turn, *, cwd="/app", fast=False, branch_scope=None, branch_validator=None):
    declaration = response(api, f"declare:{turn}", history, schemas, thinking=not fast)
    calls = deepcopy(declaration.get("tool_calls", []))
    if not any(c["function"]["name"] in NAMES for c in calls):
        return declaration
    declaration = dict(declaration, tool_calls=calls)
    for call in calls:
        if call["function"]["name"] not in NAMES:
            continue
        args = call_arguments(call)
        if "content" in args:
            value = args.pop("content")
            events.append(dict(event="discarded_planner_content", turn=turn, file=args.get("file"),
                               chars=len(json.dumps(value, ensure_ascii=False))))
            call["function"]["arguments"] = json.dumps(args, ensure_ascii=False)

    def fill(call):
        name = call["function"]["name"]
        if name not in NAMES:
            return call
        file = call_arguments(call)["file"]
        instruction = f"Complete the {name} tool call for {file}. Keep this exact file and emit only that call."
        if fast:
            instruction += (" For the prose chapter, aim for about 320 words across the four required sections. "
                            "Use the exact public district facts and end the Handoff with the duty-lead instruction.")
        plan = message("assistant", declaration.get("content") or "",
                       reasoning_content=declaration.get("reasoning_content") or "")
        visible = branch_scope(history, file) if branch_scope else history
        context = visible + ([plan] if plan["content"] or plan["reasoning_content"] else [])
        feedback = ""
        attempts = 3 if branch_validator and name == "write" else 1
        for attempt in range(attempts):
            label = f"defer:{turn}:{file}" + (f":repair{attempt}" if attempt else "")
            prompt = message("user", instruction + feedback)
            child = response(api, label, context + [prompt], [full[name]], thinking=not fast)
            selected = child.get("tool_calls", [])
            if len(selected) != 1 or selected[0]["function"]["name"] != name or call_arguments(selected[0]).get("file") != file:
                raise InferenceError(f"deferred call target mismatch: {file}")
            if not branch_validator or name != "write":
                return selected[0]
            value = call_arguments(selected[0]).get("content")
            errors = branch_validator(file, value)
            if not errors:
                return selected[0]
            events.append(dict(event="public_check_failed", turn=turn, file=file, attempt=attempt, errors=errors))
            feedback = " Previous generation failed these public constraints: " + "; ".join(errors) + "."
        raise InferenceError(f"{file}: public checks remained unsatisfied: {feedback}")

    try:
        declarations = [call_arguments(c) for c in calls if c["function"]["name"] in NAMES]
        if any(args.keys() != {"file"} for args in declarations):
            raise InferenceError("deferred declaration must contain only the file")
        files = [args["file"] for args in declarations]
        if len(set(resource_id(file, cwd) for file in files)) != len(files):
            raise InferenceError("multiple deferred calls target the same file; group edits or use separate turns")
        for file in files:
            events.append(dict(event="fork", file=file, turn=turn, at=perf_counter()))
        with ThreadPoolExecutor(max_workers=8) as pool:
            materialized = list(pool.map(fill, calls))
    except (InferenceError, KeyError, ValueError) as exc:
        raise DeferredError(declaration, exc) from exc
    events.append(dict(event="join", files=files, turn=turn))
    return dict(declaration, tool_calls=materialized)


def run(instruction, environment, mode, encoder, *, turns, seconds, checkpoint=None,
        fork_policy=None, guided=False, lean=False, fast=False, branch_scope=None, branch_validator=None,
        toolbox=workspace_tools, system_prompt=SYSTEM, provider=None, token_budget=24000):
    supported = {"normal", "branch-native", "branch-tool", "branch-hybrid",
                 "prefix-control", "auto", "serial", "tool"}
    if mode not in supported:
        raise ValueError(f"unknown mode: {mode}")
    requests, events = [], []
    api = provider(requests) if provider else DeepSeek(requests, timeout=min(seconds, 100))
    if provider:
        seconds = float("inf")
    start = perf_counter()
    tools, execute = toolbox(environment)
    full = {t["function"]["name"]: t for t in tools}
    schemas = deepcopy(tools)
    if mode == "tool":
        for tool in schemas:
            entry = tool["function"]
            if entry["name"] in NAMES:
                entry["parameters"]["properties"].pop("content")
                entry["parameters"]["required"] = ["file"]
    system = system_prompt + (" " + DEFER if mode == "tool" else "")
    if guided and not fast and mode in ("auto", "tool", "serial"):
        system += " " + GUIDANCE
        if mode in ("auto", "serial"):
            system += " " + AUTO_GUIDANCE
    if lean and mode == "tool":
        system += " " + LEAN_GUIDANCE
    if fast and mode == "tool":
        system += " " + READY_GUIDANCE
    history = [message("system", system), message("user", instruction)]
    end = "turn_budget"

    def record():
        return dict(mode=mode, end=end, seconds=perf_counter()-start, requests=requests, events=events, messages=history,
                    **({"logical_seconds": api.ticks / 200, "provider_controls": getattr(api, "controls", [])}
                       if provider else {}))

    for turn in range(turns):
        if provider and sum(r.get("response", {}).get("usage", {}).get("completion_tokens", 0)
                            for r in requests) >= token_budget:
            end = "token_budget"
            break
        if perf_counter()-start > seconds:
            end = "wall_budget"
            break
        try:
            if mode in ("prefix-control", "auto", "serial"):
                try:
                    reply, boundary = legacy_prefix_turn(api, encoder, history, tools, mode, events, turn, deadline=start + seconds, cwd=environment.cwd)
                    events.append(dict(event="boundary", turn=turn, kind=boundary))
                except (InferenceError, KeyError, ValueError) as exc:
                    events.append(dict(event="protocol_error", turn=turn, error=str(exc)))
                    if perf_counter() >= start + seconds:
                        end = "wall_budget"
                        break
                    reply = response(api, f"fallback:{turn}", history, tools)
            elif mode.startswith("branch-"):
                from unified_branch import UnifiedTurn
                try:
                    reply = UnifiedTurn(
                        api, encoder, history, tools, mode, events, turn, start + seconds,
                        environment.cwd, lambda file: execute("read", {"file": file})
                    ).run()
                except (InferenceError, OSError, ValueError, KeyError) as exc:
                    events.append(dict(event="protocol_error", turn=turn, error=str(exc),
                                       policy="normal_fallback"))
                    if perf_counter() >= start + seconds:
                        raise InferenceError("wall budget exhausted during unified turn") from exc
                    reply = response(api, f"fallback:{turn}", history, tools)
            elif mode == "tool":
                reply = deferred_turn(api, history, schemas, full, events, turn, cwd=environment.cwd, fast=fast, branch_scope=branch_scope, branch_validator=branch_validator)
            elif getattr(api, "serial_completion", False):
                from qwen_turn_fork import native_tool_turn
                try:
                    reply = native_tool_turn(api, history, tools, cap=TURN_CAP, fork=False, events=events)
                except (InferenceError, ValueError, KeyError) as exc:
                    events.append(dict(event="protocol_error", turn=turn, error=str(exc), policy="normal_fallback"))
                    reply = response(api, f"fallback:{turn}", history, tools)
            else:
                reply = response(api, f"chat:{turn}", history, tools)
        except DeferredError as exc:
            events.append(dict(event="protocol_error", turn=turn, error=str(exc), policy="replan"))
            history.append(exc.declaration)
            history.extend(message("tool", f"Nothing executed. Reissue the intended calls using the exact target paths. {exc}",
                                   tool_call_id=call["id"]) for call in exc.declaration["tool_calls"])
            if checkpoint:
                checkpoint(record())
            continue
        except (InferenceError, KeyError, ValueError) as exc:
            events.append(dict(event="generation_error", turn=turn, error=str(exc)))
            end = "generation_error"
            break
        history.append(reply)
        calls = reply.get("tool_calls", [])
        if not calls:
            end = "assistant_finished"
            break
        for call in calls:
            name = call["function"]["name"]
            try:
                if name not in full:
                    raise ValueError(f"unknown tool: {name}")
                args = validate_tool(full[name], call_arguments(call))
                output = execute(name, args)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                output = f"Tool error: {exc}"
            value = output[:26000]
            receipt = dict(event="tool_result", turn=turn, tool=name, output=value)
            if len(output) > len(value):
                receipt["full_output"] = output
            events.append(receipt)
            history.append(message("tool", value, tool_call_id=call["id"]))
        if checkpoint:
            checkpoint(record())
    result = record()
    for e in result["events"]:
        if "at" in e:
            e["at"] -= start
    return result
