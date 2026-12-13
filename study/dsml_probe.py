"""Probe hosted DSML without registering API tools."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from inference import DeepSeek, InferenceError, MODEL, function, message


TAG = "｜DSML｜ "
OPEN = f"<{TAG}calls>"
END_PARAMETER = f"</{TAG}parameter>"
END_INVOKE = f"</{TAG}invoke>"
END_CALLS = f"</{TAG}calls>"
EOS = "<｜end▁of▁sentence｜>"
STRING = {"type": "string"}


def load_encoder(path):
    spec = importlib.util.spec_from_file_location("official_deepseek_encoding", path)
    if not spec or not spec.loader:
        raise ValueError(f"Cannot import encoder from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def boundary(tool, path, *, string):
    return (f'<{TAG}invoke name="{tool}">\n'
            f'<{TAG}parameter name="file" string="true">{path}{END_PARAMETER}\n'
            f'<{TAG}parameter name="content" string="{str(string).lower()}">')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--encoder", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    enc = load_encoder(args.encoder)
    trace, checks = [], []
    api = DeepSeek(trace)
    expected = {"note.txt": 'Museum "North"\nOpen', "sign.txt": [{"from": "Closed", "to": "Open"}]}
    tools = [
        function("write", "Write a text file.", {"file": STRING, "content": STRING}),
        function("edits", "Apply an ordered list of literal replacements.", {
            "file": STRING, "content": {"type": "array", "items": {"type": "object",
                "properties": {"from": STRING, "to": STRING}, "required": ["from", "to"]}},
        }),
    ]
    system = "Apply the user's request using the declared tools."
    user = (
        'Write note.txt as two lines: Museum "North" then Open. '
        'In sign.txt replace the exact string Closed with Open. '
        'Use write for note.txt first, then edits for sign.txt, in a single tool batch.'
    )
    chat = [message("system", system + "\n\n" + enc.render_tools(tools)), message("user", user)]
    wire = [message("system", system, tools=tools), message("user", user)]
    encoded = enc.encode_messages(wire, thinking_mode="chat")
    root = "\n\n" + OPEN + "\n"
    first = boundary("write", "note.txt", string=True)
    second = boundary("edits", "sign.txt", string=False)
    placeholder = first + "[pending]" + END_PARAMETER + "\n" + END_INVOKE + "\n"
    bundled = root + first + expected["note.txt"] + END_PARAMETER + "\n" + END_INVOKE + "\n"
    bundled += (second + json.dumps(expected["sign.txt"]) + END_PARAMETER + "\n"
                + END_INVOKE + "\n" + END_CALLS)

    def invoke(transport, label, prefix="", *, stop=None, suffix=None, messages=chat, max_tokens=300):
        settings = {"stream": True}
        if stop:
            settings["stop"] = [stop]
        if transport == "raw":
            if suffix is not None:
                settings["suffix"] = suffix
            result = api.request(label, "/beta/completions", dict(model=MODEL,
                prompt=encoded + prefix if messages is chat else messages, max_tokens=max_tokens, **settings))
        else:
            result = api.chat(label, messages + [message("assistant", prefix, prefix=True)], beta=True,
                              thinking=False, max_tokens=max_tokens,
                              stream_options={"include_usage": True}, **settings)
        reply = result["choices"][0]
        return reply["message"]["content"], reply["finish_reason"]

    def check_batch(text):
        parsed = enc.parse_message_from_completion_text(text.removesuffix(EOS) + EOS, "chat")
        calls = [json.loads(c["function"]["arguments"]) for c in parsed["tool_calls"]]
        return {c["file"]: c["content"] for c in calls} == expected

    def record(label, operation, predicate):
        try:
            text, finish = operation()
            try:
                valid = predicate(text)
            except (AssertionError, KeyError, TypeError, ValueError):
                valid = False
            checks.append(dict(label=label, valid=valid, finish=finish, characters=len(text)))
        except InferenceError as exc:
            checks.append(dict(label=label, valid=False, error=str(exc)))
        print(checks[-1], flush=True)

    for transport in ("chat", "raw"):
        record(f"{transport}:batch", lambda: invoke(transport, f"{transport}:batch"), check_batch)
        record(f"{transport}:open", lambda: invoke(transport, f"{transport}:open", root + first,
               stop=END_PARAMETER), lambda text: text == expected["note.txt"])
        record(f"{transport}:parent", lambda: invoke(transport, f"{transport}:parent", root + placeholder,
               stop=second.splitlines()[-1]), lambda text: text.strip() ==
               second.rsplit("\n", 1)[0].strip())
        record(f"{transport}:array", lambda: invoke(transport, f"{transport}:array",
               root + placeholder + second, stop=END_PARAMETER),
               lambda text: json.loads(text) == expected["sign.txt"])
        record(f"{transport}:close-visible", lambda: invoke(transport, f"{transport}:close-visible",
               root + first, stop=None), lambda text: END_PARAMETER in text and END_CALLS in text)

    record("raw:fim-array", lambda: invoke("raw", "raw:fim-array", root + placeholder + second,
           suffix=END_PARAMETER + "\n" + END_INVOKE + "\n" + END_CALLS,
           stop=END_PARAMETER), lambda text: json.loads(text) == expected["sign.txt"])
    parsed = enc.parse_message_from_completion_text(bundled + EOS, "chat")
    for number, call in enumerate(parsed["tool_calls"]):
        call["id"] = f"call_fixture_{number}"
    results = [message("tool", content, tool_call_id=call["id"]) for content, call in
               zip(("Receipt N4W89.", "Receipt E7Z52."), parsed["tool_calls"])]
    readback_user = message("user", "Return the two receipt IDs separated by a comma.")
    readback_context = wire + [parsed] + results + [readback_user]
    for transport in ("raw", "chat"):
        if transport == "raw":
            followup = enc.encode_messages(readback_context, thinking_mode="chat")
        else:
            followup = chat + [message("assistant", bundled), message("user", "\n".join(
                f"<tool_result>{r['content']}</tool_result>" for r in results)
                + "\n" + readback_user["content"])]
        record(f"{transport}:readback", lambda: invoke(transport, f"{transport}:readback",
               messages=followup, max_tokens=80),
               lambda text: text.strip().replace(" ", "") == "N4W89,E7Z52")
    with args.out.open("x") as stream:
        json.dump(dict(checks=checks, requests=trace), stream, ensure_ascii=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
