"""Streaming prefix continuations for visible text and DeepSeek reasoning, without tools."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import re
from threading import Lock
from time import perf_counter

from bench import ProtocolError, prices
from inference import DeepSeek, InferenceError, completion, message


FORK, JOIN, CLOSE = "<fork/>", "<join/>", "</fork>"
MARKERS = re.compile("|".join(map(re.escape, (FORK, JOIN, CLOSE))))
GUIDE = """Only in the chosen channel, use these reserved controls for independent portions.
The parent writes each heading then immediately <fork/>. Do not write the heading's
body. After the last placeholder, write <join/> then <halt/> and wait.
Example parent: Heading A: <fork/> Heading B: <fork/> <join/><halt/>
If the prefix ends in <fork>, fill ONLY the latest heading's body, then write
</fork><halt/>. Earlier unresolved placeholders belong to other continuations.
If the prefix ends in <fork depth-limit="reached">, complete the section directly
and end with </fork><halt/>. Use no additional forks at depth limit.
If the prefix ends in <joined/>, continue from the integrated text and finish the
task. Do not repeat the sections or emit more markers unless asked explicitly.
Never emit an opening <fork> or <joined/> on your own."""
VOLUNTEERS = (
    "Write three standalone paragraphs for a museum volunteer briefing. Use headings "
    "Opening, Visitors, Closing, in that order, then a single closing sentence. Each paragraph "
    "has 55–95 words. Opening covers keys and checklist, Visitors covers tickets and "
    "accessibility, Closing covers lights and incident log. Do not use Markdown formatting."
)
ARITHMETIC = (
    "In your reasoning, independently solve three checks with headings East, West, South. "
    "For each input list compute twice its median plus the number of values strictly greater "
    "than its median. East: 5,19,3,11,3,2. West: 12,4,16,6,7. South: 6,22,1,10,15,1,8. "
    "Your visible answer must be exactly three integers separated by commas, in that order."
)


class Scanner:
    """Incremental parser with a bounded buffer for possible split markers."""
    def __init__(self, on_text, on_marker):
        self.on_text = on_text
        self.on_marker = on_marker
        self.buffer = ""

    def feed(self, chunk):
        self.buffer += chunk
        while match := MARKERS.search(self.buffer):
            plain, self.buffer = self.buffer[:match.start()], self.buffer[match.end():]
            self.on_text(plain)
            if not self.on_marker(match[0]):
                self.buffer = ""
                return
        keep = max((i for token in (FORK, JOIN, CLOSE) for i in range(1, len(token))
                    if self.buffer.endswith(token[:i])), default=0)
        end = len(self.buffer) - keep
        self.on_text(self.buffer[:end])
        self.buffer = self.buffer[end:]

    def finish(self):
        self.on_text(self.buffer)
        self.buffer = ""


class NativeRun:
    def __init__(self, api, messages, events, *, channel, schedule, max_depth=1, max_forks=9, refined=False, stage_prompt=None, allow_implicit_close=False, leaf_seed=None):
        self.api = api
        self.messages = messages
        self.events = events
        self.channel = channel
        self.schedule = schedule
        self.max_depth = max_depth
        self.max_forks = max_forks
        self.fork_count = 0
        self.refined = refined
        self.stage_prompt = stage_prompt
        self.allow_implicit_close = allow_implicit_close
        self.leaf_seed = leaf_seed
        self.lock = Lock()
        self.start = perf_counter()

    def log(self, event, label, **fields):
        self.events.append(dict(event=event, label=label, seconds=perf_counter() - self.start, **fields))

    def run(self):
        with ThreadPoolExecutor(max_workers=self.max_forks) as self.workers:
            return self.scope("", "root", 0)

    def scope(self, initial, label, depth):
        prefix = initial
        visible = ""
        for wave in range(4):
            parts = []
            done_marker = None
            last_text = ""

            def on_text(text):
                nonlocal last_text
                if text and not done_marker:
                    parts.append(text)
                    last_text = (last_text + text)[-120:]

            def on_marker(marker):
                nonlocal done_marker
                if self.refined and self.channel == "reasoning_content":
                    # Reserve line-leading controls. Mentions inside prose have no effect.
                    if last_text.rsplit("\n", 1)[-1].strip():
                        on_text(marker)
                        return True
                if marker != FORK:
                    done_marker = marker
                    self.log("marker", label, marker=marker)
                    return False
                with self.lock:
                    self.fork_count += 1
                    index = self.fork_count
                if depth >= self.max_depth or index > self.max_forks:
                    done_marker = "fork limit violated"
                    return False
                opening = ('<fork depth-limit="reached">' if depth + 1 == self.max_depth else '<fork>')
                before = prefix + "".join(part if isinstance(part, str) else FORK for part in parts)
                child_label = f"{label}/{wave}.{index}"
                seed = self.leaf_seed(before) if self.leaf_seed else ""
                child_args = (before + opening + seed, child_label, depth + 1)
                self.log("fork", child_label, parent=label, wave=wave)
                future = self.workers.submit(self.scope, *child_args) if self.schedule == "parallel" else None
                parts.append((child_args, future, seed))
                return True

            scanner = Scanner(on_text, on_marker)

            def delta(chunk):
                if not done_marker and chunk.get(self.channel):
                    scanner.feed(chunk[self.channel])

            assistant = message("assistant", prefix if self.channel == "content" else "", prefix=True)
            if self.channel == "reasoning_content" and prefix:
                assistant[self.channel] = prefix
            request_messages = self.messages
            if self.stage_prompt is not None:
                guidance = self.stage_prompt(depth, wave)
                if isinstance(guidance, list):
                    request_messages = guidance
                elif guidance["role"] == "system":
                    request_messages = [guidance] + request_messages
                else:
                    request_messages = request_messages + [guidance]
            answer = self.api.chat(f"{label}:{wave}", request_messages + [assistant],
                                   beta=True, thinking=self.channel == "reasoning_content",
                                   stream=True, stream_options={"include_usage": True},
                                   stop=["<halt/>"], max_tokens=1500, on_delta=delta)
            if not done_marker:
                scanner.finish()
            msg = (answer["choices"][0]["message"] if done_marker and self.refined
                   else completion(answer))
            if done_marker == "fork limit violated" or (done_marker == CLOSE and depth == 0):
                raise ProtocolError(f"{label}: {done_marker}")
            if depth and done_marker is None:
                if not self.allow_implicit_close:
                    raise ProtocolError(f"{label}: missing branch close")
                self.log("implicit_close", label)
                done_marker = CLOSE
            has_forks = any(not isinstance(part, str) for part in parts)
            if done_marker == JOIN and not has_forks:
                raise ProtocolError(f"{label}: empty join")
            materialized = ""
            for part in parts:
                if isinstance(part, str):
                    materialized += part
                else:
                    child_args, future, seed = part
                    child_text, _ = future.result() if future else self.scope(*child_args)
                    if not child_text.strip():
                        raise ProtocolError(f"{child_args[1]}: empty branch")
                    materialized += seed + child_text
            prefix += materialized
            if has_forks:
                self.log("resolved", label, wave=wave, explicit=(done_marker == JOIN))
            if done_marker == CLOSE:
                return prefix[len(initial):].replace("<joined/>", ""), ""
            if done_marker == JOIN or has_forks:
                # After an implicit reasoning boundary discard any visible draft.
                prefix += "\n<joined/>"
                continue
            visible = msg.get("content", "") if self.channel == "reasoning_content" else ""
            return prefix[len(initial):].replace("<joined/>", ""), visible
        raise ProtocolError(f"{label}: exceeded wave budget")


def score(task, text, refined=False):
    if task == "reasoning":
        return bool(re.fullmatch(r"\s*11\s*,\s*16\s*,\s*19\s*", text))
    pattern = (r"(?m)^(Opening|Visitors|Closing)[ \t]*(?::[ \t]*|\n)" if refined
               else r"\b(Opening|Visitors|Closing)\s*:")
    headings = re.split(pattern, text, flags=re.I)
    if len(headings) != 7:
        return False
    for heading, body, tokens in zip(headings[1::2], headings[2::2], (
            ("opening", "keys", "checklist"), ("visitors", "tickets", "accessibility"),
            ("closing", "lights", "incident log"))):
        if refined and heading.lower() == "closing":
            body = body.strip().split("\n\n", 1)[0]
        if heading.lower() != tokens[0] or not all(term in body.lower() for term in tokens[1:]):
            return False
        if not 55 <= len(body.split()) <= (110 if heading.lower() == "closing" and not refined else 95):
            return False
    return True


def trial(task, mode, depth, refined=False):
    requests, events = [], []
    api = DeepSeek(requests)
    started = perf_counter()
    channel = "reasoning_content" if task == "reasoning" else "content"
    task_prompt = ARITHMETIC if task == "reasoning" else VOLUNTEERS
    if refined and task == "visible":
        task_prompt += " Use exact terms as written, and separate the final sentence with a blank line."
    result = dict(task=task, mode=mode, depth=depth, requests=requests, events=events)
    try:
        if mode == "direct":
            data = api.chat("direct", [message("user", task_prompt)],
                            thinking=channel == "reasoning_content", max_tokens=1500)
            text = completion(data)["content"]
        else:
            system = "The chosen channel is " + ("your reasoning stream." if task == "reasoning" else "your answer text.")
            system += " " + GUIDE
            if refined:
                system = (
                    "Use exact control syntax only in the active channel. The parent emits each"
                    " heading followed by a newline and a line starting with <fork/>. After"
                    " all headings emit a new line starting with <join/><halt/>."
                    " For an assistant prefix ending in an opening fork tag, output only"
                    " that heading's body followed by a newline and a line starting with"
                    " </fork><halt/>. Ignore earlier placeholders. Never fork inside a child"
                    ' at depth-limit="reached". If the prefix ends in <joined/>, proceed'
                    " directly to the final answer without further tags or repetition."
                    " Start the requested work immediately. Do not discuss the instructions."
                    " Active channel: " + ("reasoning before the final answer." if task == "reasoning"
                                             else "visible answer.")
                )
            elif task == "reasoning":
                system += " Final visible answer follows the user request, after processing the join in reasoning."
            run = NativeRun(api, [message("system", system), message("user", task_prompt)],
                            events, channel=channel, schedule=mode, max_depth=depth, refined=refined)
            reconstructed, visible = run.run()
            result["reconstructed"] = reconstructed
            text = visible if task == "reasoning" else reconstructed
        result.update(text=text, success=score(task, text, refined))
    except (InferenceError, ProtocolError) as exc:
        result.update(error=str(exc), success=False)
    result.update(seconds=perf_counter() - started, usage=prices(requests))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--depth", type=int, default=1)
    parser.add_argument("--refined", action="store_true")
    args = parser.parse_args()
    rng = random.Random(193)
    with args.out.open("x") as stream:
        stream.write(json.dumps({"config": dict(repeats=args.repeats, depth=args.depth, seed=193, refined=args.refined)}) + "\n")
        for repeat in range(args.repeats):
            cells = [(task, mode) for task in ("visible", "reasoning")
                     for mode in ("direct", "serial", "parallel")]
            rng.shuffle(cells)
            for task, mode in cells:
                result = trial(task, mode, args.depth, args.refined) | {"repeat": repeat}
                stream.write(json.dumps(result, ensure_ascii=False) + "\n")
                stream.flush()
                print(task, mode, result["success"], round(result["seconds"], 2),
                      len(result["events"]), result.get("error", ""), flush=True)


if __name__ == "__main__":
    main()
