"""Controlled visible-text reconstruction test, including a readback after the join."""
import argparse
import json
from pathlib import Path
import random
import re
from time import perf_counter

from bench import ProtocolError, prices
from inference import DeepSeek, InferenceError, completion, message
from native import NativeRun


SECTIONS = {
    "Receiving": ("manifest", "inspection"),
    "Packing": ("padding", "label"),
    "Dispatch": ("schedule", "loading"),
    "Returns": ("receipt", "damage"),
}
PROMPT = (
    "Write a four-paragraph shift handoff for a museum exhibition moving supplies between storerooms. "
    "Use these named headings, in order, as standalone lines each ending in a colon. Each paragraph "
    "must have 85–130 words, include these exact terms, and end with a novel synthetic tracking ID "
    "formatted as ID- followed by five digits. Use a different ID in each paragraph. "
    + " ".join(f"{heading}: {', '.join(terms)}." for heading, terms in SECTIONS.items())
    + " After the four paragraphs, write a separate final line containing 'IDs: ' followed by the four "
    "IDs in paragraph order, separated by comma and space. Do not add an introduction or Markdown."
)


def stage(depth, wave, explicit=False):
    if depth:
        text = (
            "Continue the existing assistant text after its open fork. Write only the one paragraph "
            "for the heading immediately before that open fork. The heading is already present. "
            "Use every exact term and end the paragraph with the required synthetic tracking ID. "
            "Start the paragraph on a new line. End with </fork><halt/>. Never add placeholders or other sections."
        )
    elif wave:
        text = (
            "The assistant prefix contains four complete paragraphs. After <joined/>, produce only "
            "the final IDs line by reading the IDs from the actual paragraphs. Start on a new line. "
            "Do not use any control markers or repeat the paragraphs."
        )
    else:
        outline = "\n\n".join(f"{heading}:\n<fork/>" for heading in SECTIONS)
        text = ("Output the following exact outline using no other text. The continuations will "
                "fill each paragraph and write the final line.\n" + outline + "\n<join/><halt/>")
    return message("user" if explicit else "system", text)


def check(text, strict_headings=True):
    pattern = r"(?m)^(Receiving|Packing|Dispatch|Returns):[ \t]*"
    if strict_headings:
        pattern += r"\n"
    headings = re.split(pattern, text)
    if len(headings) != 9 or headings[1::2] != list(SECTIONS):
        return dict(complete=False, ids=False, paragraphs=0)
    bodies = headings[2::2]
    closing = re.split(r"(?m)^IDs:[ \t]*", bodies[-1])
    bodies[-1] = closing[0]
    ids = [re.findall(r"\bID-\d{5}\b", body) for body in bodies]
    readback = [val.strip() for val in closing[1].strip().split(",")] if len(closing) == 2 else []
    good = sum(85 <= len(body.split()) <= 130 and all(term in body.lower() for term in terms)
               and len(numbers) == 1 and body.rstrip().rstrip(".").endswith(numbers[0])
               for body, terms, numbers in zip(bodies, SECTIONS.values(), ids))
    return dict(complete=True, ids=all(len(numbers) == 1 for numbers in ids)
                and len(set(readback)) == 4 and readback == [numbers[0] for numbers in ids],
                paragraphs=good)


def run(mode, explicit=False, outline_only=False, focused=False):
    trace, events = [], []
    api = DeepSeek(trace)
    started = perf_counter()
    context = [message("user", PROMPT)]
    result = dict(task="handoff", mode=mode, requests=trace, events=events)
    try:
        if mode == "direct":
            text = completion(api.chat("direct", context, thinking=False))["content"]
        else:
            def stage_context(depth, wave):
                guidance = stage(depth, wave, explicit)
                if outline_only:
                    if not depth and not wave:
                        return [guidance]
                    if focused and depth:
                        words = "; ".join(f"{heading}: {', '.join(terms)}" for heading, terms in SECTIONS.items())
                        return [message("user",
                            "Continue the assistant prefix for a museum storeroom handoff. Fill the "
                            "one paragraph immediately after the last heading and its open fork. Earlier "
                            "<fork/> placeholders are already scheduled. Write 85 to 130 words and end "
                            "with one synthetic tracking ID, format ID-12345. Use these exact words "
                            "for that heading: " + words + ". Stop after the tracking ID.")]
                    if focused:
                        return [message("user", "From the four museum handoff paragraphs already in "
                            "the assistant prefix, copy their tracking IDs in order. Continue with a "
                            "single new line starting with IDs: and join the exact IDs with comma and space.")]
                    return [message("user", PROMPT + "\n\n" + guidance["content"])]
                return guidance

            engine = NativeRun(api, context, events, channel="content", schedule=mode,
                               refined=True, stage_prompt=stage_context, allow_implicit_close=focused)
            text, _ = engine.run()
        checks = check(text)
        forks = sum(event["event"] == "fork" for event in events)
        satisfied_topology = not explicit or mode == "direct" or forks == len(SECTIONS)
        result.update(text=text, checks=checks, forks=forks,
                      success=satisfied_topology and checks["ids"] and checks["paragraphs"] == 4)
    except (InferenceError, ProtocolError) as exc:
        result.update(error=str(exc), success=False)
    return result | dict(seconds=perf_counter() - started, usage=prices(trace))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--repeats", default=3, type=int)
    parser.add_argument("--explicit", action="store_true")
    parser.add_argument("--outline-only", action="store_true")
    parser.add_argument("--focused", action="store_true")
    args = parser.parse_args()
    rng = random.Random(327)
    with args.out.open("x") as stream:
        stream.write(json.dumps({"config": dict(repeats=args.repeats, seed=327, explicit=args.explicit, outline_only=args.outline_only, focused=args.focused)}) + "\n")
        for repeat in range(args.repeats):
            modes = ["direct", "serial", "parallel"]
            rng.shuffle(modes)
            for mode in modes:
                result = run(mode, args.explicit or args.outline_only or args.focused,
                             args.outline_only or args.focused, args.focused) | {"repeat": repeat}
                stream.write(json.dumps(result, ensure_ascii=False) + "\n")
                stream.flush()
                print(mode, result["success"], round(result["seconds"], 2),
                      result.get("checks", result.get("error")), flush=True)


if __name__ == "__main__":
    main()
