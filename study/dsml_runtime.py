"""Inline tool-argument branching over DeepSeek's hosted raw completions."""
from concurrent.futures import ThreadPoolExecutor
import json
import re
from time import perf_counter

from dsml_probe import END_CALLS, END_INVOKE, END_PARAMETER, EOS, OPEN, TAG, boundary
from inference import InferenceError, MODEL

# Both spellings appeared in hosted traces. Interpret these only as DSML tags.
DSML_TOKEN = r"｜{1,2}DSML｜{1,2} "
TAG_RE = re.compile(r"(</?)" + DSML_TOKEN + r"(calls|invoke|parameter)(?=[ >])")
BOUNDARIES = {
    "write": f'<{TAG}parameter name="content" string="true">',
    "edits": f'<{TAG}parameter name="content" string="false">',
}
FIELD = re.compile(rf'<{TAG}parameter name="([a-zA-Z_]+)" string="(true|false)">(.*?){END_PARAMETER}',
                   re.S)
INVOKE = re.compile(rf'<{TAG}invoke name="([a-zA-Z_]+)">\s*')
TRAIL = re.compile(r'\s*')


def canonical(text):
    return TAG_RE.sub(lambda match: match[1] + TAG + match[2], text)


def fields(text):
    result = {}
    position = 0
    while position < len(text):
        position = TRAIL.match(text, position).end()
        if position == len(text):
            break
        match = FIELD.match(text, position)
        if not match:
            raise InferenceError("malformed DSML argument")
        key, kind, value = match.groups()
        if key in result:
            raise InferenceError("duplicate DSML argument")
        try:
            result[key] = value if kind == "true" else json.loads(value)
        except ValueError as exc:
            raise InferenceError("invalid typed DSML argument") from exc
        position = match.end()
    return result


def parse_calls(text):
    text = canonical(text)
    opening = text.find(OPEN)
    if opening < 0:
        if TAG in text:
            raise InferenceError("malformed DSML call block")
        return text.removesuffix(EOS), []
    ending = text.find(END_CALLS, opening + len(OPEN))
    if ending < 0 or text[ending + len(END_CALLS):].strip().removesuffix(EOS).strip():
        raise InferenceError("unclosed DSML call block or unexpected trailing text")
    body = text[opening + len(OPEN):ending]
    calls = []
    position = 0
    while position < len(body):
        position = TRAIL.match(body, position).end()
        if position == len(body):
            break
        match = INVOKE.match(body, position)
        if not match:
            raise InferenceError("malformed DSML invocation")
        stop = body.find(END_INVOKE, match.end())
        if stop < 0:
            raise InferenceError("unclosed DSML invocation")
        calls.append((match[1], fields(body[match.end():stop])))
        position = stop + len(END_INVOKE)
    if not calls:
        raise InferenceError("empty DSML call block")
    return text[:opening], calls


def candidate(text):
    """Recognize a content opener only at an open invocation with one file field."""
    text = canonical(text)
    start = text.find(OPEN)
    if start < 0 or END_CALLS in text[start:]:
        return None
    match = list(INVOKE.finditer(text, start))
    if not match:
        return None
    invocation = match[-1]
    name = invocation[1]
    boundary = BOUNDARIES.get(name)
    if not boundary:
        return None
    content = text.find(boundary, invocation.end())
    if content < 0:
        return None
    try:
        args = fields(text[invocation.end():content])
    except InferenceError:
        return None
    if set(args) != {"file"} or not isinstance(args["file"], str):
        return None
    return text[:content + len(boundary)], name, args["file"]


def raw(api, label, prompt, cap, *, stop=None, observe=None):
    parameters = dict(model=MODEL, prompt=prompt, max_tokens=cap, stream=True)
    if stop is not None:
        parameters["stop"] = stop
    result = api.request(label, "/beta/completions", parameters,
                         None if observe is None else lambda delta: observe(delta.get("content") or ""))
    choice = result["choices"][0]
    return choice["message"]["content"], choice["finish_reason"]


def argument(api, prefix, name, file, cap, cut_stream):
    collected = ""

    def observe_leaf(delta):
        nonlocal collected
        collected += delta
        if cut_stream and END_PARAMETER in canonical(collected):
            return False
        return None

    text, finish = raw(api, f"leaf:{file}", prefix, cap, observe=observe_leaf)
    value, sep, _ = canonical(text).partition(END_PARAMETER)
    if not sep or not value:
        raise InferenceError(f"{file}: missing validated parameter close ({finish})")
    if name == "edits":
        try:
            value = json.loads(value)
        except ValueError as exc:
            raise InferenceError(f"{file}: malformed edit array") from exc
    return value


def generate(api, prompt, events, *, schedule="parallel", cap=1800, max_targets=6, initial_text="", cut_stream=False, isolate_leaf=False):
    """Launch a leaf as soon as its boundary is streamed, then resume the parent."""
    base = perf_counter()
    pending = []
    body_parts = [initial_text]
    context = prompt + initial_text

    def stamp(event, **details):
        events.append(dict(event=event, seconds=perf_counter() - base, **details))

    with ThreadPoolExecutor(max_workers=max_targets) as workers:
        for wave in range(max_targets + 1):
            segment = ""
            discovered = None

            def observe(delta):
                nonlocal segment, discovered
                if discovered is not None:
                    return
                segment += delta
                # A subsequent request resumes inside an existing block.
                added = OPEN + "\n" if pending else initial_text
                found = candidate(added + segment)
                if not found or wave == max_targets:
                    return
                before, name, file = found
                before = before[len(added):]
                if isolate_leaf and pending and before.lstrip().startswith(OPEN):
                    stamp("repeated_batch_open", wave=wave)
                    before = before.lstrip()[len(OPEN):].lstrip()
                if any(old_file == file for _, old_file, _, _ in pending):
                    raise InferenceError(f"duplicate target {file}")
                prefix = context + before
                leaf_prefix = prefix
                if isolate_leaf:
                    invocation = list(INVOKE.finditer(before))[-1]
                    leaf_prefix = prompt + "\n\n" + OPEN + "\n" + before[invocation.start():]
                stamp("fork", tool=name, file=file, wave=wave)
                future = workers.submit(argument, api, leaf_prefix, name, file, cap, cut_stream) if schedule == "parallel" else None
                discovered = before, name, file, prefix, leaf_prefix, future
                if cut_stream:
                    return False
                return None

            text, finish = raw(api, f"parent:{wave}", context, cap, observe=observe)
            if discovered is None:
                if finish != "stop":
                    raise InferenceError(f"parent incomplete ({finish})")
                body_parts.append(text)
                break
            before, name, file, prefix, leaf_prefix, future = discovered
            body_parts.append(before)
            body_parts.append((name, file))
            body_parts.append(END_PARAMETER + "\n" + END_INVOKE + "\n")
            pending.append((name, file, prefix, future))
            if schedule == "serial":
                pending[-1] = (name, file, prefix, argument(api, leaf_prefix, name, file, cap, cut_stream))
            placeholder = "[pending]" if name == "write" else "[]"
            context = prefix + placeholder + END_PARAMETER + "\n" + END_INVOKE + "\n"
        values = {}
        for name, file, prefix, result in pending:
            values[name, file] = result.result() if schedule == "parallel" else result
        rebuilt = "".join(part if isinstance(part, str) else (
            values[part] if part[0] == "write" else json.dumps(values[part], ensure_ascii=False))
                          for part in body_parts)
        answer, calls = parse_calls(rebuilt)
        stamp("join", files=[file for _, file, _, _ in pending], calls=len(calls))
        return answer, calls, rebuilt


def generate_slots(api, prompt, expected, events, *, cap=3300, cut_stream=True, retry_leaf=False):
    """Expand target slots that were already chosen by the model's planner."""
    def fill(target):
        name, file = target
        if any(tag in file for tag in ("<", ">", "\n", '"')):
            raise InferenceError("file identifier cannot be serialized in DSML")
        opener = boundary(name, file, string=name == "write")
        prefix = prompt + "\n\n" + OPEN + "\n" + opener
        try:
            value = argument(api, prefix, name, file, cap, cut_stream)
        except InferenceError as exc:
            if not retry_leaf:
                raise
            events.append(dict(event="leaf_retry", file=file, error=str(exc),
                               seconds=perf_counter() - started))
            value = argument(api, prefix, name, file, cap, cut_stream)
        return opener, value

    started = perf_counter()
    with ThreadPoolExecutor(max_workers=len(expected)) as pool:
        for name, file in expected:
            events.append(dict(event="fork", tool=name, file=file, seconds=perf_counter() - started))
        values = list(pool.map(fill, expected))
    sections = []
    for (name, file), (opener, value) in zip(expected, values):
        payload = value if name == "write" else json.dumps(value, ensure_ascii=False)
        sections.append(opener + payload + END_PARAMETER + "\n" + END_INVOKE + "\n")
    text = "\n\n" + OPEN + "\n" + "".join(sections) + END_CALLS
    answer, calls = parse_calls(text)
    events.append(dict(event="join", files=[file for _, file in expected], calls=len(calls),
                       seconds=perf_counter() - started))
    return answer, calls, text
