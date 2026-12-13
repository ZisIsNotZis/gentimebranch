"""Nonstreaming Qwen tool-turn continuations released at native content boundaries."""
import json
from concurrent.futures import ThreadPoolExecutor
from heapq import heapreplace
import re

from inference import InferenceError
from qwen_file_codec import WRITE_OPEN, encode_write_payload, encoded_write_tools, write_text
from qwen_provider import END, MODEL
from swe_agent import resource_id
from tool_arguments import arguments, validate_tool


CONTENT = "<parameter=content>"
CLOSE = "</parameter>"
ROOT_END = [END, "<|im_start|>"]
TARGET = re.compile(
    r"<tool_call>\s*<function=(write|edits)>\s*<parameter=file>\s*"
    r"([^\n<>]+?)\s*</parameter>\s*\Z"
)
WORKERS = 7


def chunk(api, label, prefix, stops, cap):
    body = dict(model=MODEL, prompt=prefix, stop=stops, max_tokens=cap, temperature=0)
    choice = api.generate(label, "/v1/completions", body, prefix)["choices"][0]
    if choice["finish_reason"] != "stop":
        raise InferenceError(f"{label}: {choice['finish_reason']}")
    return choice["text"], choice.get("stop_reason")


def native_tool_turn(api, history, tools, *, cap, fork, cwd="/app", events):
    encoded = getattr(api, "encoded_writes", False) and any(
        tool["function"]["name"] == "write" for tool in tools
    )
    wire_tools = encoded_write_tools(tools) if encoded else tools
    prompt = api.render(history, wire_tools)
    start = api.ticks
    if not fork:
        response, _ = chunk(api, "native-serial", prompt, ROOT_END, cap)
        return checked(api, response, tools, wire_tools)
    root = ""
    slots = []
    destinations = set()
    remaining = cap
    complete_end = 0

    def fill(prefix, index, name):
        api.ticks = 0
        try:
            boundary = "\n" + CLOSE if encoded and name == "write" else CLOSE
            value, stop = chunk(api, f"content-slot:{index}", prefix, [boundary, *ROOT_END], cap)
            if stop != boundary:
                raise InferenceError("native file content did not end at its parameter boundary")
            if encoded and name == "write":
                value = encode_write_payload(WRITE_OPEN + value)
            return value, api.ticks, None
        except (InferenceError, ValueError, KeyError) as exc:
            return "", api.ticks, exc

    serial = getattr(api, "serial_leaves", False)
    with ThreadPoolExecutor(max_workers=1 if serial else WORKERS) as pool:
        first_error = None
        try:
            while remaining > 0:
                text, stop = chunk(api, f"native-parent:{len(slots)}", prompt + root,
                                   [CONTENT, *ROOT_END], remaining)
                root += text
                remaining = cap - (api.ticks - start)
                if stop != CONTENT:
                    break
                match = TARGET.search(root)
                if match is None:
                    root += CONTENT
                    continue
                name, path = match.groups()
                destination = resource_id(path, cwd)
                if destination in destinations:
                    root = root[:match.start()]
                    events.append(dict(event="native_duplicate_join", file=path))
                    break
                destinations.add(destination)
                root += CONTENT + "\n"
                placeholder = "<fork/>\n" if name == "write" else "[]\n"
                if encoded and name == "write":
                    placeholder = '{"text":""}\n'
                position = len(root)
                release = api.ticks
                projected = root
                for opening, _, closing, *_ in reversed(slots):
                    projected = projected[:opening] + projected[closing:]
                child_prefix = prompt + projected
                if encoded and name == "write":
                    child_prefix += WRITE_OPEN
                task = pool.submit(fill, child_prefix, len(slots), name)
                if serial:
                    task.result()
                events.append(dict(event="fork", kind="native-content", file=path, logical_release=release / 200))
                root += placeholder + CLOSE + "\n</function>\n</tool_call>\n"
                complete_end = len(root)
                slots.append((match.start(), position, complete_end, placeholder, name, path, release, task))
            else:
                raise InferenceError("native parent exhausted its output budget")
        except (InferenceError, ValueError, KeyError) as exc:
            first_error = exc
        clocks = [start] * WORKERS
        resolved = []
        noops = 0
        serial_work = 0
        for opening, position, closing, placeholder, name, path, release, task in slots:
            value, duration, error = task.result()
            serial_work += duration
            heapreplace(clocks, max(clocks[0], release) + duration)
            first_error = first_error or error
            if name == "edits" and re.fullmatch(r"\s*\[\s*\]\s*", value):
                noops += 1
                events.append(dict(event="native_noop_edit", file=path))
                resolved.append((opening, closing, ""))
            else:
                resolved.append((position, position + len(placeholder), value))
        api.ticks = api.ticks + serial_work if serial else max(api.ticks, *clocks)
        if first_error:
            raise first_error

    def assemble(text):
        for begin, end, value in reversed(resolved):
            text = text[:begin] + value + text[end:]
        return text

    try:
        reply = checked(api, assemble(root), tools, wire_tools)
    except (InferenceError, ValueError, KeyError):
        if not complete_end or not root[complete_end:].strip():
            raise
        reply = checked(api, assemble(root[:complete_end]), tools, wire_tools)
        events.append(dict(event="native_discarded_tail", chars=len(root) - complete_end))
    if slots:
        events.append(dict(event="join", kind="native-content", count=len(slots), outputs=len(slots) - noops))
    return reply


def checked(api, text, tools, wire_tools=None):
    reply, boundary = api.decode_prefix(text, wire_tools or tools)
    schemas = {tool["function"]["name"]: tool for tool in tools}
    calls = reply.get("tool_calls", [])
    if boundary == "unknown" or not (calls or (reply.get("content") or "").strip()):
        raise InferenceError("native turn has no confirmed tool or response boundary")
    for call in calls:
        function = call["function"]
        args = arguments(call)
        if wire_tools is not None and wire_tools is not tools and function["name"] == "write":
            args["content"] = write_text(args["content"])
            function["arguments"] = json.dumps(args)
        validate_tool(schemas[function["name"]], args)
    return reply
