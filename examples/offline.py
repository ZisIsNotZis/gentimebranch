"""Run native tool branching with a deterministic, model-free provider fixture."""
import json
from unittest.mock import patch

from direct_agent import FILE_TOOLS
from qwen_provider import LocalQwen
from qwen_turn_fork import CLOSE, CONTENT, native_tool_turn
from tool_arguments import arguments


def run(serial):
    api = LocalQwen([], serial_leaves=serial)
    targets = {f"native-parent:{i}": name for i, name in enumerate(("a.txt", "b.txt"))}
    events = []

    def generate(label, path, body, prefix):
        if label in targets:
            name = targets[label]
            text = f"<tool_call>\n<function=write>\n<parameter=file>\n{name}\n</parameter>\n"
            tokens, stop = 30, CONTENT
        elif label.startswith("content-slot:"):
            text = ("alpha" if label.endswith(":0") else "beta") + "\n\n"
            tokens, stop = 50, CLOSE
        elif label == "native-parent:2":
            text, tokens, stop = "", 10, "<|im_end|>"
        else:
            raise AssertionError(f"Unexpected fixture request {label}")
        api.ticks += tokens
        return {"choices": [{"finish_reason": "stop", "text": text, "stop_reason": stop}]}

    with patch.object(api, "render", return_value="fixture prefix"), patch.object(api, "generate", side_effect=generate):
        output = native_tool_turn(api, [], FILE_TOOLS, cap=100, fork=True, events=events)
    return [arguments(call) for call in output["tool_calls"]], api.ticks / 200


if __name__ == "__main__":
    parallel, parallel_seconds = run(serial=False)
    serial, serial_seconds = run(serial=True)
    assert parallel == serial == [
        {"file": "a.txt", "content": "alpha\n"},
        {"file": "b.txt", "content": "beta\n"},
    ]
    assert parallel_seconds < serial_seconds
    print("Offline fixture | two native write continuations")
    print(json.dumps(parallel, indent=2))
    print(f"Logical time at 200 token/s: {serial_seconds:.3f}s serial, {parallel_seconds:.3f}s parallel")
    print("Provider output and token counts are scripted.")
