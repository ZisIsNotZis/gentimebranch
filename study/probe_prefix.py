"""Compare prefix transports on controlled reply slots and tool generation."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
import json
from pathlib import Path

from direct_agent import FILE_TOOLS, SYSTEM
from dsml_probe import load_encoder
from inference import DeepSeek, InferenceError, MODEL, message


ROUTES = ("Write a one-sentence note per route in your reply. The inbound code is N77 "
          "and the outbound code is C99. Use Inbound route and Outbound route as headings.")
FILES = (
    ("write", "Create notes.txt whose entire text is N77.",
     "Use write with file notes.txt and exactly N77 as its content."),
    ("edits", 'In answer.txt, replace the single line "north: old" with "north: new".',
     "Use edits on answer.txt, with one literal replacement."),
)


def chat(history, *, thinking=True, **fields):
    body = dict(model=MODEL, messages=history, thinking={"type": "enabled" if thinking else "disabled"},
                max_tokens=200, **fields)
    if thinking:
        body["reasoning_effort"] = "low"
    return body


def requests(probe, encoder):
    slots = [entry for entry in probe["requests"] if entry["label"].startswith("inline:")]
    for repeat in range(3):
        for index, slot in enumerate(slots):
            body = deepcopy(slot["request"])
            body.pop("suffix", None)
            if index == 0:
                body["stop"].insert(0, "</fork>")
            yield f"completion-no-suffix:{repeat}:{index}", slot["path"], body
            reply = "Inbound route\n<fork>\n" if index == 0 else "Inbound route\n<fork/>\n\nOutbound route\n"
            note = " Continue with one sentence under the last heading."
            note += " End the fragment with </fork>." if index == 0 else " The earlier <fork/> is already scheduled."
            history = [message("system", SYSTEM + note), message("user", ROUTES),
                       message("assistant", reply, prefix=True)]
            yield f"chat-reply-prefix:{repeat}:{index}", "/beta/chat/completions", chat(
                history, thinking=False, stop=["</fork>"])
        history = [message("system", "Solve the task."), message("user", "Give the product of 17 and 23 as digits only."),
                   message("assistant", "", prefix=True, reasoning_content="17×20=340 and 17×3=51. Add them.")]
        yield f"chat-reasoning-prefix:{repeat}", "/beta/chat/completions", chat(history)
        for name, question, plan in FILES:
            tools = [tool for tool in FILE_TOOLS if tool["function"]["name"] == name]
            history = [message("system", "Solve the task."), message("user", question),
                       message("assistant", "", prefix=True, reasoning_content=plan)]
            yield f"chat-reasoning-tools:{name}:{repeat}", "/beta/chat/completions", chat(history, tools=tools)
            template = encoder.render_tools(encoder.tools_from_openai_format(tools))
            history[0]["content"] += "\n\n" + template
            yield f"chat-template-tools:{name}:{repeat}", "/beta/chat/completions", chat(history)
            prefix = encoder.encode_messages([dict(history[0], content="Solve the task.", tools=tools), history[1]],
                                             thinking_mode="thinking", reasoning_effort="low")
            yield f"completion-template-tools:{name}:{repeat}", "/beta/completions", dict(
                model=MODEL, prompt=prefix + plan, max_tokens=350, temperature=0,
                stop=["<｜end▁of▁sentence｜>", "<｜User｜>"])


def request(job):
    entries = []
    api = DeepSeek(entries, timeout=35)
    try:
        api.request(*job)
    except InferenceError:
        pass
    entry, = entries
    print(entry["label"], entry.get("status"), flush=True)
    return entry


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--encoder", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with gzip.open(args.probe, "rt") as stream:
        probe = json.load(stream)
    with ThreadPoolExecutor(max_workers=6) as executor:
        results = list(executor.map(request, requests(probe, load_encoder(args.encoder))))
    with gzip.open(args.out, "xt") as stream:
        json.dump(results, stream, ensure_ascii=False)


if __name__ == "__main__":
    main()
