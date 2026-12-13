"""Minimal DeepSeek adapter. Request records exclude transport headers."""
from http.client import HTTPException
import json
import os
from pathlib import Path
from time import perf_counter, time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


MODEL = "deepseek-flash"


class InferenceError(Exception):
    pass


def message(role, content, **fields):
    return dict(role=role, content=content, **fields)


def function(name, description, properties, required=None):
    return dict(type="function", function=dict(
        name=name, description=description,
        parameters=dict(type="object", properties=properties,
                        required=list(properties) if required is None else required,
                        additionalProperties=False),
    ))


class DeepSeek:
    origin = "https://api.deepseek.com"
    def __init__(self, trace, timeout=90):
        self.trace = trace
        self.timeout = timeout
        self.key = os.environ.get("DEEPSEEK_API_KEY")
        if not self.key:
            auth = Path.home() / ".pi/agent/auth.json"
            self.key = json.loads(auth.read_text())["deepseek"]["key"]

    def request(self, label, path, body=None, on_delta=None, *, origin=None, timeout=None, open_url=None):
        stream = bool(body and body.get("stream"))
        payload = json.dumps(body).encode() if body is not None else None
        # Keep the sent snapshot. The caller may append to its conversation list.
        recorded = json.loads(payload) if payload is not None else None
        entry = dict(label=label, path=path, request=recorded, utc=time())
        if origin is not None:
            entry["origin"] = origin
        self.trace.append(entry)
        start = perf_counter()
        request = Request(
            (origin or self.origin) + path,
            data=payload,
            headers={"Content-Type": "application/json"} | ({"Authorization": "Bearer " + self.key} if self.key else {}),
        )
        try:
            with (open_url or urlopen)(request, timeout=self.timeout if timeout is None else timeout) as response:
                entry["status"] = response.status
                if not stream:
                    result = json.load(response)
                else:
                    chunks = entry["chunks"] = []
                    done = False
                    for line in response:
                        if not line.startswith(b"data:"):
                            continue
                        data = line[5:].strip()
                        if data == b"[DONE]":
                            done = True
                            break
                        event = json.loads(data)
                        chunks.append([perf_counter() - start, event])
                        if on_delta and event.get("choices"):
                            choice = event["choices"][0]
                            keep_streaming = on_delta(choice.get("delta", {"content": choice.get("text")}))
                            if keep_streaming is False:
                                entry["client_stop"] = True
                                break
                    result = collect_stream(chunks)
                    entry["stream_done"] = done
                    if entry.get("client_stop"):
                        result["choices"][0]["finish_reason"] = "client_stop"
                    elif not done:
                        raise InferenceError("SSE stream ended without [DONE]")
                entry["response"] = result
                return result
        except HTTPError as exc:
            entry["status"] = exc.code
            entry["error"] = exc.read(1500).decode(errors="replace").replace(self.key or "\0", "[redacted]")
            raise InferenceError(f"HTTP {exc.code}") from exc
        except (HTTPException, URLError, TimeoutError, OSError, ValueError, InferenceError) as exc:
            entry["error"] = str(exc).replace(self.key or "\0", "[redacted]")
            raise InferenceError(type(exc).__name__) from exc
        finally:
            entry["seconds"] = perf_counter() - start

    def chat(self, label, messages, *, beta=False, thinking=True, max_tokens=1600, **params):
        on_delta = params.pop("on_delta", None)
        body = dict(model=MODEL, messages=messages, max_tokens=max_tokens,
                    thinking={"type": "enabled" if thinking else "disabled"}, **params)
        if thinking:
            body["reasoning_effort"] = "low"
        return self.request(label, ("/beta" if beta else "") + "/chat/completions",
                            body, on_delta)


def collect_stream(chunks):
    result = {}
    choice = {"message": message("assistant", ""), "finish_reason": None}
    calls = {}
    for _, event in chunks:
        if "error" in event:
            raise InferenceError("provider SSE error: " + str(event["error"]))
        for key in ("id", "model", "system_fingerprint", "usage"):
            if event.get(key) is not None:
                result[key] = event[key]
        if not event.get("choices"):
            continue
        item = event["choices"][0]
        if item.get("finish_reason"):
            choice["finish_reason"] = item["finish_reason"]
        msg = choice["message"]
        for key in ("content", "reasoning_content"):
            delta = item.get("delta", {}).get(key) if key != "content" else (
                item.get("delta", {}).get(key) or item.get("text"))
            if delta:
                msg[key] = msg.get(key, "") + delta
        for call in item.get("delta", {}).get("tool_calls", []):
            target = calls.setdefault(call["index"], {"type": "function", "function": {}})
            if call.get("id"):
                target["id"] = call["id"]
            for key, value in call.get("function", {}).items():
                target["function"][key] = target["function"].get(key, "") + value
    if calls:
        choice["message"]["tool_calls"] = [calls[i] for i in sorted(calls)]
    result["choices"] = [choice]
    return result


def completion(result):
    choice = result["choices"][0]
    if choice["finish_reason"] not in {"stop", "tool_calls"}:
        raise InferenceError(f"incomplete generation: {choice['finish_reason']}")
    return choice["message"]
