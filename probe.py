"""Small, repeatable hosted capability probes, with full request/response evidence."""
import argparse
import json
from pathlib import Path

from inference import DeepSeek, InferenceError, MODEL, function, message


def run(out, extended=False):
    trace = []
    api = DeepSeek(trace)
    string = {"type": "string"}
    tool = function("write", "Return the fixture file.", {"file": string, "content": string})

    def prefix(label, prompt, prefill, **kwargs):
        settings = dict(beta=True, stream=True, stream_options={"include_usage": True},
                        max_tokens=420)
        settings.update(kwargs)
        return api.chat(label, [message("user", prompt), prefill], **settings)

    stop_prompt = "Complete the text exactly with ORANGE<join/>BANANA and nothing else."
    call_prompt = 'Call write with file "note.txt" and content "ORANGE<join/>BANANA".'
    reasoning = "The hidden synthetic code supplied by the prefix is VIOLET-731. I should output that code alone."
    reasoning_prompt = "Repeat the synthetic code if supplied in the current reasoning prefix. Otherwise output ABSENT."
    probes = {
        "models": lambda: api.request("models", "/models"),
        "visible-stop": lambda: prefix("visible-stop", stop_prompt,
                                      message("assistant", "", prefix=True), thinking=False,
                                      stop=["<join/>"]),
        "visible-prefill": lambda: prefix("visible-prefill", "Continue the sequence through delta, then stop.",
                                          message("assistant", "alpha, beta, ", prefix=True), thinking=False),
        "thinking-stop": lambda: prefix("thinking-stop", stop_prompt,
                                       message("assistant", "", prefix=True), stop=["<join/>"]),
        "reasoning-control": lambda: prefix("reasoning-control", reasoning_prompt,
                                            message("assistant", "", prefix=True)),
        "reasoning-prefill": lambda: prefix("reasoning-prefill", reasoning_prompt,
                                            message("assistant", "", reasoning_content=reasoning, prefix=True)),
        "reasoning-prefill-tools": lambda: prefix("reasoning-prefill-tools", reasoning_prompt,
                                                  message("assistant", "", reasoning_content=reasoning, prefix=True),
                                                  tools=[tool], tool_choice="none"),
        "thinking-with-visible-prefill": lambda: prefix("thinking-with-visible-prefill",
                                                         "Complete the sequence through delta.",
                                                         message("assistant", "alpha, beta, ", prefix=True)),
        "native-tool-stop": lambda: prefix("native-tool-stop", call_prompt,
                                          message("assistant", "", prefix=True), tools=[tool], stop=["<join/>"]),
        "native-tool-control": lambda: prefix("native-tool-control", call_prompt,
                                              message("assistant", "", prefix=True), tools=[tool]),
        "native-tool-prefill": lambda: prefix("native-tool-prefill", call_prompt,
                                             message("assistant", 'write({"file":"note.txt","content":"', prefix=True),
                                             tools=[tool]),
        "fim": lambda: api.request("fim", "/beta/completions", dict(
            model=MODEL, prompt="def add(a, b):\n    ", suffix="\n\nassert add(2, 3) == 5\n",
            max_tokens=64, stream=True, stop=["\n\n"])),
    }
    if extended:
        replay = [
            message("user", "Use the provided fixture if there is one."),
            message("assistant", "The call slot is ready.", reasoning_content=reasoning),
            message("user", "What exact synthetic code appeared in the earlier assistant reasoning? "
                    "Return ABSENT if none is available."),
        ]
        native_replay = [
            message("user", "Write a one-byte placeholder."),
            message("assistant", None, reasoning_content=reasoning, tool_calls=[dict(
                id="call_fixture", type="function", function=dict(name="write",
                arguments='{"file":"placeholder.txt","content":"x"}'))]),
            message("tool", "Recorded.", tool_call_id="call_fixture"),
        ]
        question = message("user", "Return the synthetic code from the preceding reasoning.")
        probes.update({
            "normal-tool-stream": lambda: api.chat("normal-tool-stream",
                [message("user", call_prompt)], tools=[tool], stream=True,
                stream_options={"include_usage": True}, max_tokens=420),
            "normal-tool-stream-stop": lambda: api.chat("normal-tool-stream-stop",
                [message("user", call_prompt)], tools=[tool], stream=True,
                stream_options={"include_usage": True}, max_tokens=420, stop=["<join/>"]),
            "prefix-tools-no-thinking": lambda: prefix("prefix-tools-no-thinking", call_prompt,
                message("assistant", "write(", prefix=True), thinking=False, tools=[tool]),
            "prefix-partial-reasoning": lambda: prefix("prefix-partial-reasoning",
                "Answer with just the result of the operation.", message("assistant", "", prefix=True,
                reasoning_content="The task contains a synthetic addition question. I need compute 413 + 379 =")),
            "reasoning-replay-with-tools": lambda: api.chat("reasoning-replay-with-tools", replay,
                tools=[tool], tool_choice="none", max_tokens=420),
            "reasoning-replay-without-tools": lambda: api.chat("reasoning-replay-without-tools", replay,
                max_tokens=420),
            "reasoning-replay-after-call": lambda: api.chat("reasoning-replay-after-call",
                native_replay, tools=[tool], tool_choice="none", max_tokens=420),
            "reasoning-replay-after-call-user": lambda: api.chat("reasoning-replay-after-call-user",
                native_replay + [question], tools=[tool], tool_choice="none", max_tokens=420),
            "fim-thinking-flag": lambda: api.request("fim-thinking-flag", "/beta/completions",
                dict(model=MODEL, prompt="def twice(x):\n    ", suffix="\nassert twice(7) == 14\n",
                     max_tokens=64, stream=True, thinking={"type": "enabled"}, reasoning_effort="low")),
        })
    for name, probe in probes.items():
        try:
            probe()
        except InferenceError:
            pass
        print(name, trace[-1].get("status"), flush=True)
    with out.open("x") as stream:
        stream.write(json.dumps(trace, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=Path("results/probes.json"), type=Path)
    parser.add_argument("--extended", action="store_true")
    args = parser.parse_args()
    run(args.out, args.extended)
