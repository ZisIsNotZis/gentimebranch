"""Nonstreaming branch profiles with a shared materialization and commit path."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
import json
import os
import re
from time import perf_counter

from direct_agent import (CLOSE_THINK, EOS, NAMES, TURN_CAP, end_of_current_turn,
                          complete_from_prefix, response)
from dsml_probe import STRING
from inference import InferenceError, MODEL, completion, function, message
from prefix_protocol import decode_completion
from swe_agent import resource_id, tool_message
from tool_arguments import arguments, validate_tool

PROFILES = {
    "branch-native": (True, False),
    "branch-tool": (False, True),
    "branch-hybrid": (True, True),
}
FORK = "<fork/>"
JOIN = "<join/>"
CLOSE = "</fork>"
INLINE = ("For an independent reasoning or reply fragment, put <fork/> "
          "on its own line where its text belongs. "
          "Use <join/> to wait when you need earlier results.")
REPLY_OUTLINE = ("For a substantial reply with independent sections, write the section openings in order "
                 "with <fork/> on its own line in place of each body. The branches handle the body details "
                 "and length, so plan only the shared decisions and openings. End after the final placeholder. "
                 "Use an ordinary reply when sections depend on one another or the reply is short.")
PENDING = "An earlier <fork/> is already being generated. Continue the current section."
CONTROL = re.compile(r"^[ \t]*(<fork/>|<join/>)[ \t]*(?:\n|$)|^[ \t]*(```+|~~~+)[^\n]*$", re.M)
VIRTUAL = {
    "think": function("think", "Work out one independent question before continuing the current reasoning.",
                      {"section": STRING}),
    "speak": function("speak", "Write one independent part of the visible answer, appended in call order.",
                      {"section": STRING}),
}


FILE_BATCH = function(
    "complete_files",
    "Complete independent file changes whose requirements and source facts are already available. "
    "List workspace-relative paths only. Use write_paths for full files and edit_paths for replacements. "
    "In shared, include only settled decisions missing from the task and tool results. "
    "Use ordinary file tools for changes dependent on another result.",
    {"write_paths": {"type": "array", "items": STRING},
     "edit_paths": {"type": "array", "items": STRING},
     "shared": STRING},
    required=[],
)


REPLY_BATCH = function(
    "complete_sections",
    "Send a Markdown reply with independent sections. Give the exact heading text in order, "
    "without Markdown markers or facts from the body. "
    "The body of each section is written automatically using the task. You do not need to draft it. "
    "In shared, give any settled decisions that apply to multiple sections. "
    "Use a plain reply for short answers or sections that depend on each other.",
    {"headings": {"type": "array", "items": {"type": "string", "minLength": 1}, "minItems": 1},
     "shared": STRING},
    required=["headings"],
)
DIRECT_REPLY = function("answer_directly", "Choose one ordinary reply for a short or dependent question.", {})
ROUTED_SECTIONS = function(
    REPLY_BATCH["function"]["name"],
    "Choose independently writable sections and give only their visible headings, in order.",
    {"headings": REPLY_BATCH["function"]["parameters"]["properties"]["headings"]},
)


@dataclass(frozen=True)
class Depth:
    think: int
    output: int

    @classmethod
    def configured(cls):
        caps = cls(int(os.getenv("GENTIME_THINK_MAX_DEPTH", "2")),
                   int(os.getenv("GENTIME_OUTPUT_MAX_DEPTH", "1")))
        if min(caps.think, caps.output) < 0:
            raise ValueError("branch depth limits must be nonnegative")
        return caps

    def allows(self, region, depth):
        return depth < (self.think if region == "think" else self.output)


def controls(text):
    """Find standalone controls in generated text, excluding fenced examples."""
    fence = None
    for token in CONTROL.finditer(text):
        marker, delimiter = token.groups()
        if delimiter:
            if fence is None:
                fence = delimiter
            elif delimiter[0] == fence[0] and len(delimiter) >= len(fence):
                fence = None
        elif fence is None:
            yield token, marker


def heading(text):
    return text.strip().strip("# *\t:").casefold()


def scoped_reply_body(text, target, headings, tail_heading=""):
    boundaries = [*headings, tail_heading] if tail_heading else headings
    titles = "|".join(re.escape(title) for title in sorted(boundaries, key=len, reverse=True))
    pattern = re.compile(r"^(?:#{1,6}[ \t]+|\*\*)?(" + titles +
                         r")(?:[ \t]+body)?(?:\*\*)?(?:[ \t]*:(?:\*\*)?[ \t]*(.*))?[ \t]*$",
                         re.IGNORECASE)
    lines = text.splitlines()
    matches = []
    fence = None
    for i, line in enumerate(lines):
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            run = marker[1]
            if fence is None:
                fence = run
            elif fence[0] == run[0] and len(run) >= len(fence):
                fence = None
        elif fence is None and (match := pattern.fullmatch(line.strip())):
            matches.append((i, match))
    if not matches:
        return text
    positions = [i for i, (_, match) in enumerate(matches) if match[1].casefold() == target.casefold()]
    if not positions and tail_heading and matches[0][1][1].casefold() == tail_heading.casefold():
        body = "\n".join(lines[:matches[0][0]]).strip()
        if body:
            return body
    if len(positions) != 1:
        raise InferenceError("expected one body for the declared reply heading")
    position = positions[0]
    start, match = matches[position]
    end = matches[position + 1][0] if position + 1 < len(matches) else len(lines)
    body = "\n".join([match[2] or "", *lines[start + 1:end]]).strip()
    if not body:
        raise InferenceError("declared reply heading has no body")
    return body


def tool_views(tools, *, defer, virtual):
    result = deepcopy(tools)
    for tool in result:
        entry = tool["function"]
        if defer and entry["name"] in NAMES:
            action = "write" if entry["name"] == "write" else "edit"
            entry["description"] = f"Give only the path to {action}. The change is generated from the current task and plan."
            entry["parameters"]["properties"].pop("content")
            entry["parameters"]["required"] = ["file"]
    return result + [deepcopy(VIRTUAL[name]) for name in virtual]


class UnifiedTurn:
    def __init__(self, api, encoder, history, tools, mode, events, turn, deadline, cwd, read_source=None):
        self.api = api
        self.encoder = encoder
        self.history = history
        self.tools = tools
        self.full = {tool["function"]["name"]: tool for tool in tools}
        self.inline, self.virtual = PROFILES[mode]
        self.virtual = self.virtual and getattr(api, "virtual_branches", True)
        self.events = events
        self.turn = turn
        self.deadline = deadline
        self.cwd = cwd
        self.read_source = read_source
        self.limits = Depth.configured()

    def context(self, note=""):
        if not note:
            return list(self.history)
        return [dict(self.history[0], content=self.history[0]["content"] + " " + note),
                *self.history[1:]]

    def check_time(self):
        if perf_counter() >= self.deadline:
            raise InferenceError("branch turn exceeded its wall budget")

    def wave(self, jobs, run, kind):
        if not jobs:
            return []
        local_clock = hasattr(self.api, "ticks")
        start = self.api.ticks if local_clock else 0

        def execute(job):
            if local_clock:
                self.api.ticks = start
            self.check_time()
            self.events.append(dict(event="fork", kind=kind, turn=self.turn, at=perf_counter()))
            try:
                return run(job), self.api.ticks if local_clock else 0, None
            except (InferenceError, ValueError, KeyError) as exc:
                return None, self.api.ticks if local_clock else 0, exc
        width = min(8, len(jobs))
        records = []
        with ThreadPoolExecutor(max_workers=width) as pool:
            for i in range(0, len(jobs), width):
                records.extend(pool.map(execute, jobs[i:i + width]))
                start = max(ticks for _, ticks, _ in records)
        if local_clock:
            self.api.ticks = start
        for _, _, error in records:
            if error:
                raise error
        values = [value for value, _, _ in records]
        self.events.append(dict(event="join", kind=kind, turn=self.turn, count=len(values)))
        return values

    def complete_prefix(self, label, history, tools, prefill="", cap=TURN_CAP, suffix=None):
        self.check_time()
        if hasattr(self.api, "prefix"):
            return self.api.prefix(label, history, tools, prefill, cap, suffix)
        prefix = self.encoder.encode_messages(
            [dict(history[0], tools=tools), *history[1:]],
            thinking_mode="thinking", reasoning_effort="low")
        if suffix is None:
            return complete_from_prefix(self.api, label, prefix + prefill, cap, [EOS, "<｜User｜>"])
        result = self.api.request(label, "/beta/completions", dict(
            model=MODEL, prompt=prefix+prefill, suffix=suffix, max_tokens=cap,
            stop=[suffix, EOS, "<｜User｜>"], temperature=0.3))
        choice = result["choices"][0]
        if choice["finish_reason"] != "stop":
            raise InferenceError(f'{label}: {choice["finish_reason"]}')
        return choice["text"]

    def expand(self, text, region, depth, label, region_prefix=""):
        """Materialize one wave. Its tail after an explicit join is speculative."""
        markers = list(controls(text))
        if not markers:
            return text, False, False
        first = next((token.start() for token, marker in markers if marker == FORK), len(text))
        for token, marker in reversed(markers):
            if token.start() >= first:
                continue
            text = text[:token.start()] + text[token.end():]
        markers = list(controls(text))
        stop = next((token.start() for token, marker in markers if marker == JOIN), len(text))
        forks = [token for token, marker in markers if marker == FORK and token.start() < stop]
        if not self.limits.allows(region, depth) and forks:
            raise InferenceError("inline fork exceeds the regional depth limit")
        if not forks:
            return text, False, False
        jobs = [(index, token, bool(text[token.end():stop].strip()))
                for index, token in enumerate(forks)]
        def fill(job):
            index, token, middle = job
            base = region_prefix + text[:token.start()]
            has_pending = index > 0 or any(marker == FORK for _, marker in controls(region_prefix))
            opening = "<fork>\n" if middle else ""
            notes = []
            if self.limits.allows(region, depth + 1):
                notes.append(INLINE)
            if has_pending:
                notes.append(PENDING)
            if region == "speak" and (middle or has_pending):
                notes.append("Write only the body at the current position. Its heading is already present.")
            if middle:
                notes.append("End the current segment with </fork>.")
            child_prefix = base + opening
            section_label = f"inline:{label}:{index}"
            try:
                value = self.complete_segment(region, depth+1, section_label, child_prefix,
                                         " ".join(notes), middle)
                current_line = base.rstrip().rpartition("\n")[2]
                first_line, _, remainder = value.lstrip().partition("\n")
                if (region == "speak" and current_line.lstrip().startswith("#")
                        and heading(first_line) == heading(current_line) and remainder.strip()):
                    value = remainder.lstrip("\n")
                    self.events.append(dict(event="inline_trimmed_repeated_heading", turn=self.turn))
                if index + 1 < len(forks):
                    between = text[token.end():forks[index+1].start()].strip()
                    next_heading = heading(between.rpartition("\n")[2])
                    current_heading = heading(base.rstrip().rpartition("\n")[2])
                    if next_heading and next_heading != current_heading:
                        offset = 0
                        for line in value.splitlines(keepends=True):
                            if heading(line) == next_heading and (offset == 0 or line.lstrip().startswith("#")):
                                value = value[:offset].rstrip()
                                if not value:
                                    raise InferenceError("inline fragment started the next section")
                                self.events.append(dict(event="inline_trimmed_next_heading", turn=self.turn))
                                break
                            offset += len(line)
                return value
            except InferenceError as exc:
                self.events.append(dict(event="inline_fallback", turn=self.turn, error=str(exc)))
                return self.recover_segment(region, section_label, base)
        values = self.wave(jobs, fill, f"inline-{region}")
        parts = []
        offset = 0
        for position, value in zip(forks, values):
            parts.extend((text[offset:position.start()], value.rstrip() + "\n"))
            offset = position.end()
        return "".join(parts) + text[offset:stop], True, stop < len(text)

    def complete_segment(self, region, depth, label, prefix, note, middle):
        filled = ""
        for part in range(5):
            prefill = prefix + filled
            if region == "speak":
                prefill = "</think>\n" + prefill
            # Native Qwen can stop at the closing delimiter in either region.
            # The DeepSeek FIM path still uses the suffix only for visible text.
            suffix = CLOSE if middle and (region == "speak" or hasattr(self.api, "prefix")) else None
            answer = end_of_current_turn(self.complete_prefix(
                f"{label}:{part}", self.context(note), [], prefill, cap=2200, suffix=suffix))
            close = answer.find(CLOSE) if middle else -1
            if close >= 0:
                answer = answer[:close]
            boundary = CLOSE_THINK.search(answer)
            if boundary:
                answer = answer[:boundary.start()]
            answer, _, joined = self.expand(answer, region, depth, f"{label}:{part}", prefix+filled)
            filled += answer
            if not joined:
                if middle and close < 0 and suffix is None:
                    raise InferenceError("inline fragment did not close")
                if not filled.strip():
                    raise InferenceError("empty inline fragment")
                return filled
        raise InferenceError("inline join budget exceeded")

    def recover_segment(self, region, label, prefix):
        self.check_time()
        chunks = []
        start = 0
        for match, _ in controls(prefix):
            chunks.append(prefix[start:match.start()])
            start = match.end()
        chunks.append(prefix[start:])
        scope = "reasoning" if region == "think" else "answer"
        clean_prefix = "".join(chunks).rstrip()
        anchor = clean_prefix.rpartition("\n")[2].strip()
        target = (f"Complete this {scope} section: {anchor!r}. Return just its body. "
                  "The surrounding sections are handled separately.\n\nPrefix:\n" + clean_prefix)
        reply = response(self.api, f"compat:{label}", self.context() + [message("user", target)], [], cap=2200)
        text = (reply.get("content") or "").lstrip()
        first, _, rest = text.partition("\n")
        if rest and heading(first) == heading(anchor):
            text = rest.lstrip()
        if not text.strip() or any(controls(text)):
            raise InferenceError("compatibility segment did not produce text")
        return text

    def section(self, call, plan, region, depth, label):
        args = arguments(call)
        if set(args) != {"section"} or not isinstance(args["section"], str) or not args["section"].strip():
            raise InferenceError("expected a section")
        if any(controls(args["section"])):
            raise InferenceError("inline branch controls belong in reasoning or reply text")
        if not self.limits.allows(region, depth):
            raise InferenceError("section exceeds the regional depth limit")
        return self.section_text(args["section"], plan, region, depth+1, label)

    def section_text(self, section, plan, region, depth, label):
        action = "Answer only this reasoning question" if region == "think" else "Write only this part of the response"
        prompt = action + ": " + section
        # A plain-text child receives the actual reasoning even on paths that discard
        # the prior assistant reasoning when a new user message is present.
        if plan:
            prompt = "Work so far:\n" + plan + "\n\n" + prompt
        history = self.context() + [message("user", prompt)]
        tools = tool_views([], defer=False, virtual=[region] if self.limits.allows(region, depth) else [])
        for part in range(5):
            self.check_time()
            reply = response(self.api, f"section:{label}:{part}", history, tools)
            calls = reply.get("tool_calls") or []
            if not calls:
                text = reply.get("content") or ""
                if region == "think" and not text.strip():
                    text = reply.get("reasoning_content") or ""
                if not text.strip():
                    raise InferenceError("empty section")
                if any(controls(text)):
                    raise InferenceError("compatibility section returned a branch control")
                return text
            if any(call["function"]["name"] != region for call in calls):
                raise InferenceError("unexpected section tool")
            work = reply.get("reasoning_content") or plan
            values = self.wave(list(enumerate(calls)), lambda job: self.section(
                job[1], work, region, depth, f"{label}:{part}:{job[0]}"), region)
            if region == "speak":
                return "\n\n".join(filter(None, [reply.get("content"), *values]))
            history = history + [message("assistant", "", reasoning_content=work),
                                 message("user", "Continue this section using these results:\n" + "\n\n".join(values))]
        raise InferenceError("section join budget exceeded")

    def complete_file(self, index, call, file, plan, speech=""):
        name = call["function"]["name"]
        history = self.context()
        schema = [self.full[name]]
        label = f"defer:{self.turn}:{index}"
        if hasattr(self.api, "continue_file") and not (self.api.file_bundle and self.api.bundle_leaf == "chat"):
            try:
                values = self.api.continue_file(label + ":content", history, schema, name, file, plan, speech)
                return self.with_arguments(call, validate_tool(self.full[name], values))
            except (InferenceError, ValueError, KeyError) as exc:
                self.events.append(dict(event="file_prefix_fallback", turn=self.turn, file=file, error=str(exc)))
        target = f"Return the complete {name} call for {json.dumps(file)}."
        if name == "edits" and self.read_source:
            try:
                source = self.read_source(file)
            except OSError as exc:
                raise InferenceError(f"cannot read edit target {file}") from exc
            if source:
                target += "\n\nCurrent source excerpt:\n" + source
        prior = "\n\n".join(filter(None, (plan, speech)))
        if prior:
            target = "Work so far:\n" + prior + "\n\n" + target
        history.append(message("user", target))
        if getattr(self.api, "file_bundle", False) and self.api.bundle_leaf == "chat":
            try:
                reply = self.api.focused_file_call(label + ":focused", history, schema, name, TURN_CAP)
                return self.with_arguments(call, self.file_result(reply, name, file))
            except (InferenceError, ValueError, KeyError) as exc:
                self.events.append(dict(event="file_focus_fallback", turn=self.turn, file=file, error=str(exc)))
        try:
            reply = response(self.api, label, history, schema)
            values = self.file_result(reply, name, file)
        except (InferenceError, ValueError, KeyError) as exc:
            self.check_time()
            self.events.append(dict(event="file_retry", turn=self.turn, file=file, error=str(exc)))
            prompt = message("user", target + " Include both required arguments in a single call.")
            reply = response(self.api, f"{label}:retry", [*history[:-1], prompt], schema)
            values = self.file_result(reply, name, file)
        return self.with_arguments(call, values)

    def with_arguments(self, call, values):
        return dict(call, function=dict(call["function"], arguments=json.dumps(values, ensure_ascii=False)))

    def file_result(self, child, name, file):
        target = resource_id(file, self.cwd)
        matches, invalid = [], 0
        calls = child.get("tool_calls") or []
        for call in calls:
            if call["function"]["name"] != name:
                continue
            try:
                values = arguments(call)
                if resource_id(values.get("file"), self.cwd) != target:
                    continue
                valid = validate_tool(self.full[name], values)
                matches.append(dict(valid, file=file))
            except (ValueError, KeyError):
                invalid += 1
        if len(matches) != 1 or invalid:
            raise InferenceError("expected one valid completed call for the declared file")
        if len(calls) > 1:
            self.events.append(dict(event="discarded_extra_calls", turn=self.turn, count=len(calls)-1))
        return matches[0]

    def reply_batch(self, request, reasoning="", *, isolate_headings=False, tail_heading=""):
        values = validate_tool(REPLY_BATCH, request)
        headings = [title.strip().lstrip("#").strip() for title in values["headings"]]
        if (any(not title or len(title.splitlines()) != 1 for title in headings)
                or len({title.casefold() for title in headings}) != len(headings)):
            raise InferenceError("expected distinct visible sections")
        shared = "\n\n".join(filter(None, (reasoning, values.get("shared", ""))))

        def fill(job):
            index, title = job
            label = f"reply-bundle:{self.turn}:{index}"
            task = (f"body under the heading {title!r}. Follow the original section requirements. "
                    "The heading is already supplied.")
            content = self.section_text(task, shared, "speak", self.limits.output, label).strip()
            if isolate_headings:
                content = scoped_reply_body(content, title, headings, tail_heading)
            first, _, rest = content.partition("\n")
            if rest.strip() and heading(first) == heading(title):
                content = rest.lstrip()
            return f"## {title}\n{content}"

        sections = self.wave(list(enumerate(headings)), fill, "reply")
        return "\n\n".join(sections)

    def route_reply(self):
        note = ("Choose the reply layout before solving the task. Give only headings for substantial sections "
                "that can each be solved from the current context. Choose answer_directly for short or "
                "dependent replies. Leave the section details for generation.")
        try:
            routed = completion(self.api.chat(f"route:{self.turn}", self.context(note),
                                              tools=[ROUTED_SECTIONS, DIRECT_REPLY],
                                              tool_choice="required", max_tokens=min(TURN_CAP, 256)))
            calls = routed.get("tool_calls", [])
            if len(calls) != 1:
                raise InferenceError("expected exactly one reply route")
            name = calls[0]["function"]["name"]
            if name == REPLY_BATCH["function"]["name"]:
                reasoning = routed.get("reasoning_content") or ""
                content = self.reply_batch(validate_tool(ROUTED_SECTIONS, arguments(calls[0])), reasoning)
                self.events.append(dict(event="reply_route", decision="sections", turn=self.turn))
                return message("assistant", content, reasoning_content=reasoning)
            if name != DIRECT_REPLY["function"]["name"]:
                raise InferenceError("unknown reply route")
            validate_tool(DIRECT_REPLY, arguments(calls[0]))
            self.events.append(dict(event="reply_route", decision="direct", turn=self.turn))
        except (InferenceError, ValueError, KeyError) as exc:
            self.events.append(dict(event="reply_route", decision="fallback", turn=self.turn, error=str(exc)))
        return response(self.api, f"route-direct:{self.turn}", self.history, self.tools)

    def bundle_calls(self, calls):
        flattened, plans = [], {}
        for call in calls:
            if call["function"]["name"] != "complete_files":
                flattened.append(call)
                continue
            values = validate_tool(FILE_BATCH, arguments(call))
            generated = [tool_message(name, {"file": file})
                         for name, key in (("write", "write_paths"), ("edits", "edit_paths"))
                         for file in values.get(key, [])]
            if not generated:
                raise InferenceError("complete_files requires a target")
            for entry in generated:
                plans[entry["id"]] = values.get("shared", "")
            flattened.extend(generated)
        if plans:
            targets = [resource_id(arguments(call).get("file"), self.cwd)
                       for call in flattened if call["function"]["name"] in NAMES]
            if len(targets) != len(set(targets)):
                raise InferenceError("complete_files overlaps another change in the same turn")
            self.events.append(dict(event="file_batch", turn=self.turn, count=len(plans)))
        return flattened, plans

    def files(self, calls, plan, defer, plans=None, speech=""):
        result = list(calls)
        jobs, targets = [], set()
        for index, call in enumerate(calls):
            name = call["function"]["name"]
            values = arguments(call)
            if name not in self.full:
                raise InferenceError(f"unexpected tool {name}")
            if name not in NAMES or not (defer or (plans is not None and call["id"] in plans)):
                result[index] = self.with_arguments(call, validate_tool(self.full[name], values))
                continue
            file = values.get("file")
            target = resource_id(file, self.cwd)
            if target in targets:
                raise InferenceError("combine calls for the same file")
            targets.add(target)
            if name == "write" and isinstance(values.get("content"), str) and values["content"].strip():
                write = validate_tool(self.full[name], {key: values[key] for key in ("file", "content")})
                result[index] = self.with_arguments(call, write)
                self.events.append(dict(event="reused_write", turn=self.turn, file=file))
                continue
            if set(values) != {"file"}:
                self.events.append(dict(event="discarded_planner_arguments", turn=self.turn, file=file))
            jobs.append((index, call, file))
        completed = self.wave(jobs, lambda job: self.complete_file(*job, "\n\n".join(filter(None, (plan, (plans or {}).get(job[1]["id"])))), speech), "content")
        for (index, _, _), filled in zip(jobs, completed):
            result[index] = filled
        return result

    def run(self):
        think, speech = "", ""
        scopes = getattr(self.api, "ready_thoughts", ())
        tail = getattr(self.api, "ready_reply_tail", "")
        if not self.tools and scopes and tail and self.limits.allows("speak", 0):
            sections = self.reply_batch({"headings": list(scopes)}, isolate_headings=True, tail_heading=tail)
            history = self.context() + [message(
                "user", f"Completed sections:\n\n{sections}\n\n"
                f"Write only the following remaining part of the original reply: {tail}. "
                "Use the completed sections; do not repeat them.")]
            final = response(self.api, f"compose-tail:{self.turn}", history, [])
            content = final.get("content") or ""
            if not content.strip() or any(controls(content)):
                raise InferenceError("expected a complete final section")
            return dict(final, content=sections + "\n\n" + content.strip())
        if not self.tools and scopes and self.limits.allows("think", 0):
            values = self.wave(list(enumerate(scopes)), lambda job: self.section_text(
                job[1], "", "think", self.limits.think, f"ready:{job[0]}"), "ready-think")
            prefix = "Results of independent checks:\n" + "\n\n".join(
                f"{scope}\n{value}" for scope, value in zip(scopes, values, strict=True)) + "\n\n"
            continuation = self.complete_prefix(f"ready-join:{self.turn}", self.context(), [], prefix)
            reply, boundary = self.api.decode_prefix(prefix + continuation, [])
            if boundary != "explicit" or not (reply.get("content") or "").strip():
                self.events.append(dict(event="ready_boundary_recovery", turn=self.turn))
                history = self.context() + [message("user", prefix + "Use these results to finish the original task.")]
                reply = response(self.api, f"ready-join-fallback:{self.turn}", history, [])
                reply = dict(reply, reasoning_content=prefix + (reply.get("reasoning_content") or ""))
            return reply
        file_budget = self.limits.allows("speak", 0)
        if file_budget and not self.tools and getattr(self.api, "reply_router", False):
            return self.route_reply()
        bundle = file_budget and getattr(self.api, "file_bundle", False) and NAMES <= self.full.keys()
        rolling = getattr(self.api, "native_rolling", False) and NAMES <= self.full.keys()
        defer = file_budget and not (bundle or rolling)
        reply_bundle = file_budget and getattr(self.api, "reply_bundle", False)
        virtual = [region for region in VIRTUAL if self.virtual and not reply_bundle and self.limits.allows(region, 0)]
        tools = tool_views(self.tools, defer=defer, virtual=virtual)
        if bundle:
            tools.append(FILE_BATCH)
        if reply_bundle:
            tools.append(REPLY_BATCH)
        for round in range(6):
            self.check_time()
            label = f"{self.turn}:{round}"
            active = [region for region in ("think", "speak")
                      if self.limits.allows(region, 0) and (not speech or region == "speak")]
            note = ""
            if self.inline and active and not (rolling and getattr(self.api, "encoded_writes", False)):
                note = INLINE
                if not self.tools and "speak" in active and not speech:
                    note += " " + REPLY_OUTLINE
                if len(active) == 1 and not speech:
                    region = "reasoning" if active[0] == "think" else "visible answer"
                    note = f"Inline branches are available in the {region}. " + note
            if bundle:
                note += (" Group ready independent file changes with complete_files using workspace-relative paths. "
                         "The continuations see prior reads. Use ordinary file tools for sequential changes.")
            if rolling:
                note += (" Before independent file calls, settle the concrete shared and per-file decisions "
                         "in your reasoning so each file can be completed from that prefix.")
            resumed_in_chat = False
            if self.inline and (think or speech):
                prefill = think + ("</think>\n" + speech if speech else "")
                continuation = self.complete_prefix(f"branch:{label}", self.context(note), tools, prefill)
                reply, boundary = (self.api.decode_prefix(prefill + continuation, tools)
                                   if hasattr(self.api, "decode_prefix") else decode_completion(prefill + continuation))
                if think and not speech and boundary == "unknown":
                    # Presence of a control does not establish which region produced it.
                    # Preserve the reconstructed reasoning and let Chat separate the fields.
                    self.events.append(dict(event="reasoning_boundary_recovery", turn=self.turn))
                    history = self.context(note) + [message("user", "Continue using this reasoning:\n" + think)]
                    reply = response(self.api, f"boundary-recovery:{label}", history, tools)
                    resumed_in_chat = True
            else:
                history = self.context(note)
                if think:
                    history += [message("user", "Continue using this reasoning:\n" + think)]
                    resumed_in_chat = True
                if rolling:
                    from qwen_turn_fork import native_tool_turn
                    reply = native_tool_turn(self.api, history, tools, cap=TURN_CAP, fork=file_budget,
                                             cwd=self.cwd, events=self.events)
                else:
                    reply = response(self.api, f"branch:{label}", history, tools)
            reasoning, content = reply.get("reasoning_content") or "", reply.get("content") or ""
            if resumed_in_chat and not reasoning.startswith(think):
                reasoning = "\n\n".join(filter(None, [think, reasoning]))
            if self.inline:
                reasoning, changed, _ = self.expand(reasoning, "think", 0, label)
                if changed:
                    think, speech = reasoning, ""
                    continue
            calls = reply.get("tool_calls") or []
            if reply_bundle and any(call["function"]["name"] == "complete_sections" for call in calls):
                if len(calls) != 1:
                    raise InferenceError("complete_sections must stand alone")
                return message("assistant", self.reply_batch(arguments(calls[0]), reasoning), reasoning_content=reasoning)
            thoughts = [call for call in calls if call["function"]["name"] == "think"]
            if thoughts:
                if "think" not in virtual:
                    raise InferenceError("think tool is unavailable")
                self.events.append(dict(event="discarded_draft", turn=self.turn,
                                        calls=len(calls)-len(thoughts), chars=len(content)))
                values = self.wave(list(enumerate(thoughts)), lambda job: self.section(
                    job[1], reasoning, "think", 0, f"{label}:{job[0]}"), "think")
                think, speech = "\n\n".join(filter(None, [reasoning or think, *values])), ""
                continue
            if self.inline:
                content, changed, joined = self.expand(content, "speak", 0, label)
                if changed and (joined or calls):
                    think, speech = reasoning, content
                    continue
            speeches = [(i, call) for i, call in enumerate(calls) if call["function"]["name"] == "speak"]
            if speeches and "speak" not in virtual:
                raise InferenceError("speak tool is unavailable")
            output = self.wave(speeches, lambda job: self.section(
                job[1], reasoning or think, "speak", 0, f"{label}:{job[0]}"), "speak")
            external = [call for call in calls if call["function"]["name"] != "speak"]
            combined = "\n\n".join(filter(None, [content, *output]))
            if not external and not combined.strip():
                raise InferenceError("turn returned no visible reply or executable calls")
            external, plans = self.bundle_calls(external) if bundle else (external, None)
            materialized = self.files(external, reasoning or think, defer, plans, content)
            return message("assistant", combined,
                           reasoning_content=reasoning or think, tool_calls=materialized)
        raise InferenceError("root join budget exceeded")
