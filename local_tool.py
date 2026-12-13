"""Constrained raw llama.cpp probe for automatic, typed tool-content forks."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import re
from time import perf_counter
from urllib.request import Request, urlopen

from bench import ProtocolError


BOUNDARY = ',"content":'
STOP = "</fork>"
DATA = {
    "note.txt": ("write", ["Welcome to the museum.\n", 'Welcome to the "City Museum".\n']),
    "sign.txt": ("edits", [[{"from": "Closed", "to": "Open"}],
                         [{"from": "Closed", "to": "Open today"}]]),
}
TASK = ("Museum opening. Write a welcome message to note.txt and update the sign in sign.txt. "
        "Tools take a file and a content value. A pending value will appear as null.\n")


def request(endpoint, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    return urlopen(Request(endpoint + path, data=data, headers={"Content-Type": "application/json"}),
                   timeout=30)


def completion(endpoint, trace, label, prefix, grammar, stop):
    payload = dict(prompt=prefix, grammar=grammar, stop=[stop], n_predict=128,
                   temperature=0, seed=501, stream=True, cache_prompt=True)
    capture = dict(label=label, request=payload, chunks=[])
    trace.append(capture)
    started = perf_counter()
    with request(endpoint, "/completion", payload) as stream:
        for line in stream:
            if line.startswith(b"data: "):
                chunk = json.loads(line[6:])
                capture["chunks"].append([perf_counter() - started, chunk])
    capture["seconds"] = perf_counter() - started
    if not capture["chunks"]:
        raise ProtocolError("no local completion events")
    final = capture["chunks"][-1][1]
    if final.get("stop_type") != "word" or final.get("stopping_word") != stop:
        raise ProtocolError("local completion did not stop at the expected boundary")
    return "".join(chunk.get("content", "") for _, chunk in capture["chunks"])


def literal(text):
    # JSON's string escaping is accepted in GBNF terminal literals.
    return json.dumps(text, ensure_ascii=False)


def identify(raw, available):
    match = re.fullmatch(r'(write|edits)\(\{"file":("[^"\\]*")', raw)
    if not match:
        raise ProtocolError("stop appeared outside the registered tool boundary")
    kind, file_literal = match.groups()
    filename = json.loads(file_literal)
    if filename not in available or available[filename][0] != kind:
        raise ProtocolError("unexpected or duplicate filename")
    return kind, filename


def trial(endpoint, mode):
    trace = []
    started = perf_counter()
    parent_prefix = TASK
    pending = []
    available = DATA.copy()

    def generate(filename, prefix):
        _, choices = DATA[filename]
        grammar = "root ::= " + " | ".join(literal(json.dumps(choice) + STOP) for choice in choices)
        raw = completion(endpoint, trace, filename, prefix + "<fork>", grammar, STOP)
        value = json.loads(raw)
        if value not in choices:
            raise ProtocolError(f"malformed tool value for {filename}")
        return value

    with ThreadPoolExecutor(max_workers=2) as workers:
        while available:
            grammar = "root ::= " + " | ".join(
                literal(f'{kind}({{"file":{json.dumps(filename)}{BOUNDARY}')
                for filename, (kind, _) in available.items())
            raw = completion(endpoint, trace, "parent", parent_prefix, grammar, BOUNDARY)
            kind, filename = identify(raw, available)
            del available[filename]
            branch_prefix = parent_prefix + raw + BOUNDARY
            future = workers.submit(generate, filename, branch_prefix) if mode == "parallel" else None
            pending.append((kind, filename, branch_prefix, future))
            parent_prefix = branch_prefix + "null})\n"
        calls = []
        for kind, filename, prefix, future in pending:
            value = future.result() if future is not None else generate(filename, prefix)
            calls.append(dict(type="function", function=dict(name=kind, arguments=json.dumps(
                {"file": filename, "content": value}))))
    return dict(task="typed_tool_fixture", mode=mode, success=True, calls=calls,
                seconds=perf_counter() - started, requests=trace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default="http://127.0.0.1:18765")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rng = random.Random(900)
    with request(args.endpoint, "/props") as connection:
        backend = json.load(connection)["model_alias"].split("/")[-1]
    with args.out.open("x") as stream:
        stream.write(json.dumps(dict(config=dict(seeds=[900, 501], model=backend, repeats=3))) + "\n")
        for repeat in range(3):
            modes = ["serial", "parallel"]
            rng.shuffle(modes)
            for mode in modes:
                row = trial(args.endpoint, mode) | dict(repeat=repeat)
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                stream.flush()
                print(mode, round(row["seconds"], 3), row["calls"], flush=True)


if __name__ == "__main__":
    main()
