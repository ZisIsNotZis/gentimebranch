"""Local Qwen transport and per-trial logical decode clock."""
import json
import os
from pathlib import Path
import re
from threading import Lock, local
from time import monotonic, perf_counter, time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from inference import DeepSeek, InferenceError, completion, message
from qwen_file_codec import WRITE_OPEN, decode_write_payload, encoded_write_tools
from swe_agent import tool_message
from tool_arguments import reject_constant, unique_object


MODEL = "Qwen4-35B-A3B"
END = "<|im_end|>"
LOCAL_ORIGIN = "http://localhost:8080"
ENDPOINT_COOLDOWN = 30
REMOTE_TIMEOUT = 60
DIRECT_TRANSPORT = build_opener(ProxyHandler({}))


def qwen_origins():
    configured = os.getenv("GENTIME_QWEN_ORIGINS", LOCAL_ORIGIN)
    origins = tuple(dict.fromkeys(value.strip().rstrip("/") for value in configured.split(",") if value.strip()))
    if not origins:
        raise ValueError("GENTIME_QWEN_ORIGINS must contain an endpoint")
    return origins


class EndpointPool:
    def __init__(self):
        self.lock = Lock()
        self.in_flight = {}
        self.retry_after = {}
        self.seconds_per_token = {}

    def acquire(self, origins, attempted, *, generation=False):
        with self.lock:
            remaining = [origin for origin in origins if origin not in attempted]
            available = [origin for origin in remaining if self.retry_after.get(origin, 0) <= monotonic()]
            if not available and not attempted:
                available = remaining
            if not available:
                return None
            observed = [self.seconds_per_token[item] for item in available if item in self.seconds_per_token]
            estimate = min(observed, default=1)
            origin = min(available, key=lambda item: (
                (1 + self.in_flight.get(item, 0)) * self.seconds_per_token.get(item, estimate)
                if generation else self.in_flight.get(item, 0)))
            self.in_flight[origin] = self.in_flight.get(origin, 0) + 1
            return origin

    def release(self, origin, failed, *, sample=None):
        with self.lock:
            self.in_flight[origin] -= 1
            if failed:
                self.retry_after[origin] = monotonic() + ENDPOINT_COOLDOWN
            if sample is not None:
                prior = self.seconds_per_token.get(origin, sample)
                self.seconds_per_token[origin] = 0.75 * prior + 0.25 * sample

    def snapshot(self, origins):
        with self.lock:
            now = monotonic()
            return {origin: dict(in_flight=self.in_flight.get(origin, 0),
                                 cooldown_seconds=round(max(0, self.retry_after.get(origin, 0) - now), 1),
                                 seconds_per_token=self.seconds_per_token.get(origin))
                    for origin in origins}


POOL = EndpointPool()
REMOTE_PROBE_LOCK = Lock()
REMOTE_VERIFIED = set()
REMOTE_PROBE_RETRY = {}


class LocalQwen(DeepSeek):
    origin = LOCAL_ORIGIN

    def __init__(self, trace, timeout=180, context=16384, file_continuation=False, file_bundle=False,
                 virtual_branches=True, bundle_leaf="raw", native_rolling=False, reply_bundle=False,
                 serial_completion=False, reply_router=False, encoded_writes=False, serial_leaves=False,
                 ready_thoughts=(), ready_reply_tail=""):
        self.trace, self.timeout, self.context = trace, timeout, context
        self.origins = qwen_origins()
        self.controls = []
        token_file = Path.home() / ".config/gentimebranch/qwen-token"
        self.key = os.getenv("GENTIME_QWEN_API_KEY") or (token_file.read_text().strip() if token_file.exists() else None)
        self.file_continuation = file_continuation or (file_bundle and bundle_leaf == "raw")
        self.file_bundle = file_bundle
        self.bundle_leaf = bundle_leaf
        self.encoded_writes = encoded_writes
        self.serial_leaves = serial_leaves
        self.ready_thoughts = ready_thoughts
        self.ready_reply_tail = ready_reply_tail
        self.native_rolling = native_rolling
        self.serial_completion = serial_completion
        self.reply_bundle = reply_bundle
        self.reply_router = reply_router
        self.virtual_branches = virtual_branches
        self.clock = local()

    @property
    def ticks(self):
        return getattr(self.clock, "ticks", 0)

    @ticks.setter
    def ticks(self, value):
        self.clock.ticks = value

    def dispatch(self, send, *, origins, generation=False):
        attempted = set()
        last_error = None
        while origin := POOL.acquire(origins, attempted, generation=generation):
            attempted.add(origin)
            failed = False
            sample = None
            try:
                if origin != LOCAL_ORIGIN:
                    self.verify_remote(origin)
                timeout = min(self.timeout, REMOTE_TIMEOUT) if origin != LOCAL_ORIGIN else self.timeout
                start = perf_counter()
                result = send(origin, timeout)
                tokens = result.get("usage", {}).get("completion_tokens") if generation else None
                if tokens:
                    sample = (perf_counter() - start) / (tokens + 32)
                return result
            except InferenceError as exc:
                cause = exc.__cause__
                retry_statuses = (401, 403, 404, 408, 429) if origin != LOCAL_ORIGIN else (408, 429)
                if isinstance(cause, HTTPError) and cause.code not in retry_statuses and cause.code < 500:
                    raise
                failed = True
                last_error = exc
            finally:
                POOL.release(origin, failed, sample=sample)
        if last_error is not None:
            raise last_error
        raise InferenceError("no available Qwen endpoint")

    def verify_remote(self, origin):
        with REMOTE_PROBE_LOCK:
            if origin in REMOTE_VERIFIED:
                return
            if REMOTE_PROBE_RETRY.get(origin, 0) > monotonic():
                raise InferenceError("remote compatibility probe is cooling down")
            timeout = min(self.timeout, 3)
            probe = dict(messages=[dict(role="user", content="Probe: café\n\t<tool_call>")],
                         tools=[dict(type="function", function=dict(
                             name="probe", description="Probe transport.",
                             parameters=dict(type="object", properties={"text": {"type": "string"}})))],
                         add_generation_prompt=True, reasoning_effort="low")

            def signature(endpoint):
                template = self.control_request("/apply-template", probe, endpoint, timeout)["prompt"]
                tokens = self.control_request("/tokenize", dict(content=template, parse_special=True),
                                              endpoint, timeout)["tokens"]
                return template, tokens

            try:
                result = self.control_request("/v1/models", None, origin, timeout)
                if MODEL not in {item["id"] for item in result.get("data", [])}:
                    raise InferenceError("remote Qwen model ID does not match")
                if signature(origin) != signature(LOCAL_ORIGIN):
                    raise InferenceError("remote Qwen template or token IDs do not match")
            except (InferenceError, KeyError, TypeError) as exc:
                REMOTE_PROBE_RETRY[origin] = monotonic() + ENDPOINT_COOLDOWN
                raise InferenceError("remote Qwen compatibility probe failed") from exc
            REMOTE_VERIFIED.add(origin)

    def request(self, label, path, body=None, on_delta=None):
        send = super().request
        return self.dispatch(lambda origin, timeout: send(label, path, body, on_delta, origin=origin,
                                                           timeout=timeout, open_url=DIRECT_TRANSPORT.open),
                             origins=self.origins, generation=True)

    def control(self, path, body):
        origins = tuple(sorted(self.origins, key=lambda origin: origin != LOCAL_ORIGIN))
        return self.dispatch(lambda origin, timeout: self.control_request(path, body, origin, timeout),
                             origins=origins)

    def control_request(self, path, body, origin, timeout):
        req = Request(origin + path, data=json.dumps(body).encode() if body is not None else None,
                      headers={"Content-Type": "application/json"} |
                      ({"Authorization": "Bearer " + self.key} if self.key else {}))
        start = perf_counter()
        record = dict(path=path, origin=origin, utc=time())
        self.controls.append(record)
        try:
            with DIRECT_TRANSPORT.open(req, timeout=timeout) as response:
                record["status"] = response.status
                return json.load(response)
        except (OSError, ValueError) as exc:
            record["error"] = type(exc).__name__
            raise InferenceError(f"{path}: {type(exc).__name__}") from exc
        finally:
            record["seconds"] = perf_counter() - start

    def render(self, messages, tools, thinking=True, **options):
        body = dict(messages=messages, add_generation_prompt=True,
                    reasoning_effort="low" if thinking else "none")
        if tools:
            body["tools"] = tools
        return self.control("/apply-template", body)["prompt"]

    def generate(self, label, path, body, prompt):
        tokens = self.control("/tokenize", dict(content=prompt, parse_special=True))["tokens"]
        remaining = self.context - len(tokens)
        if remaining <= 0:
            raise InferenceError(f"context budget exceeded: {len(tokens)} >= {self.context}")
        body["max_tokens"] = min(body["max_tokens"], remaining)
        start = self.ticks
        result = self.request(label, path, body)
        usage = result.get("usage", {})
        emitted = usage.get("completion_tokens")
        if emitted is None:
            raise InferenceError("local provider omitted completion token usage")
        self.ticks = start + emitted
        return result

    def chat(self, label, messages, *, beta=False, thinking=True, max_tokens=1600, **params):
        if beta or params.get("on_delta"):
            raise InferenceError("local chat supports nonstreaming requests")
        params = dict(params)
        if not params.get("tools"):
            params.pop("tools", None)
        body = dict(model=MODEL, messages=messages, max_tokens=max_tokens,
                    reasoning_effort="low" if thinking else "none", **params)
        return self.generate(label, "/v1/chat/completions", body,
                             self.render(messages, params.get("tools", []), thinking))

    def prefix(self, label, messages, tools, prefill, cap, suffix):
        prompt = self.render(messages, tools) + prefill
        body = dict(model=MODEL, prompt=prompt, max_tokens=cap,
                    stop=["<|im_start|>", END] + ([suffix] if suffix else []), temperature=0)
        choice = self.generate(label, "/v1/completions", body, prompt)["choices"][0]
        if choice["finish_reason"] != "stop":
            raise InferenceError(f"{label}: {choice['finish_reason']}")
        if suffix == "</fork>":
            if choice.get("stop_reason") != suffix:
                raise InferenceError(f"{label}: missing native branch closure")
            return choice["text"] + suffix
        return choice["text"]

    def focused_file_call(self, label, history, schema, name, cap):
        # The local tool grammar can apply a path enum to other string fields.
        # Bind the function here and validate the exact destination after generation.
        tool_choice = {"type": "function", "function": {"name": name}}
        return completion(self.chat(label, history, tools=schema,
                                    tool_choice=tool_choice, max_tokens=cap))

    def file_content(self, label, history, schema, name, file):
        return self.continue_file(label, history, schema, name, file, "", "")

    def continue_file(self, label, history, schema, name, file, reasoning, speech):
        if any(mark in file for mark in ("<", ">", "\n", "\r")):
            raise InferenceError("path cannot be encoded in the Qwen tool prefix")
        opener = (f"{reasoning}</think>{speech}<tool_call>\n<function={name}>\n"
                  f"<parameter=file>\n{file}\n</parameter>\n<parameter=content>\n")
        encoded = self.encoded_writes and name == "write"
        if encoded:
            schema = encoded_write_tools(schema)
            opener += WRITE_OPEN
        prompt = self.render(history, schema) + opener
        close = "\n</parameter>" if encoded else "</parameter>"
        body = dict(model=MODEL, prompt=prompt, max_tokens=2200,
                    stop=[close, END, "<|im_start|>"], temperature=0)
        choice = self.generate(label, "/v1/completions", body, prompt)["choices"][0]
        if choice.get("stop_reason") != close:
            raise InferenceError("file continuation did not close its content parameter")
        content = choice["text"].removesuffix("\n")
        if encoded:
            content = decode_write_payload(WRITE_OPEN + content)
        if name == "edits":
            content = json.loads(content, object_pairs_hook=unique_object, parse_constant=reject_constant)
        return {"file": file, "content": content}

    def decode_prefix(self, text, tools):
        text = text.split(END, 1)[0].split("<|im_start|>", 1)[0]
        reasoning, delimiter, body = text.partition("</think>")
        if not delimiter:
            if "<tool_call>" in text:
                reasoning, _, body = text.partition("<tool_call>")
                body = "<tool_call>" + body
            else:
                return message("assistant", text), "unknown"
        speech, _, calls_text = body.partition("<tool_call>")
        schemas = {tool["function"]["name"]: tool["function"]["parameters"]["properties"]
                   for tool in tools}
        calls = []
        if calls_text:
            for block in ("<tool_call>" + calls_text).split("<tool_call>")[1:]:
                call = re.fullmatch(r"\s*<function=([\w-]+)>\s*(.*?)</function>\s*</tool_call>(.*)", block, re.S)
                if call is None or call[1] not in schemas:
                    raise InferenceError("invalid Qwen prefix tool call")
                values = {}
                for field in re.finditer(r"<parameter=([\w-]+)>\n?(.*?)\n?</parameter>", call[2], re.S):
                    key, value = field.groups()
                    if key in values or key not in schemas[call[1]]:
                        raise InferenceError("unexpected Qwen prefix tool parameter")
                    values[key] = value if schemas[call[1]][key].get("type") == "string" else json.loads(value, object_pairs_hook=unique_object, parse_constant=reject_constant)
                if call[3].strip():
                    speech += call[3]
                calls.append(tool_message(call[1], values))
        return message("assistant", speech, reasoning_content=reasoning, tool_calls=calls), "explicit" if delimiter else "tool-opener"
