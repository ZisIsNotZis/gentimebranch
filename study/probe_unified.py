"""Hosted checks of fixed branch declarations, independent of routing decisions."""
import argparse
import gzip
import json
from pathlib import Path
from time import perf_counter

from direct_agent import FILE_TOOLS, SYSTEM
from dsml_probe import load_encoder
from inference import DeepSeek, InferenceError, message
from swe_agent import call_arguments, tool_message
from unified_branch import UnifiedTurn


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--encoder", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    encoder = load_encoder(args.encoder)
    requests, events, probes = [], [], {}
    api = DeepSeek(requests, timeout=40)
    task = ("Write a one-sentence note per route in your reply. The inbound code is N77 "
            "and the outbound code is C99. Use Inbound route and Outbound route as headings.")
    history = [message("system", SYSTEM), message("user", task)]
    turn = UnifiedTurn(api, encoder, history, FILE_TOOLS, "branch-hybrid", events, 0,
                       perf_counter()+150, "/app")

    def record(name, generate, check):
        try:
            value = generate()
            probes[name] = dict(success=check(value), value=value)
        except (InferenceError, ValueError, KeyError) as exc:
            probes[name] = dict(success=False, error=str(exc))
        print(name, probes[name], flush=True)

    draft = "Inbound route\n<fork/>\nOutbound route\n<fork/>\n"
    record("inline", lambda: turn.expand(draft, "speak", 0, "fixed")[0],
           lambda value: value.count("N77") == 1 and value.count("C99") == 1
           and value.index("N77") < value.index("Outbound") < value.index("C99"))

    for kind in ("think", "speak"):
        calls = [tool_message(kind, {"section": f"Give the {route} route code in one short sentence."})
                 for route in ("inbound", "outbound")]
        record(kind, lambda: turn.wave(list(enumerate(calls)), lambda job: turn.section(
            job[1], "", kind, 0, f"probe:{kind}:{job[0]}"), kind),
            lambda values: ("N77" in values[0] and "C99" not in values[0]
                            and "C99" in values[1] and "N77" not in values[1]))

    file_task = [message("system", SYSTEM),
                 message("user", "Write alpha.txt containing only N77 and beta.txt containing only C99.")]
    turn = UnifiedTurn(api, encoder, file_task, FILE_TOOLS, "branch-hybrid", events, 1,
                       perf_counter()+150, "/app")
    calls = [tool_message("write", {"file": file}) for file in ("alpha.txt", "beta.txt")]
    record("content", lambda: [call_arguments(call) for call in turn.files(calls, "", True)],
           lambda values: [value["content"].strip() for value in values] == ["N77", "C99"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(args.out, "xt") as stream:
        json.dump(dict(probes=probes, requests=requests, events=events), stream, ensure_ascii=False)


if __name__ == "__main__":
    main()
