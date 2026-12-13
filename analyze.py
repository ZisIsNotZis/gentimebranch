"""Summarize archived traces into per-trial and per-condition metrics."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import re
from statistics import median

from bench import prices
from native_controlled import check
from reconstruct import read_rows


def report_overlap(outputs):
    fragments = Counter()
    for text in outputs.values():
        tokens = re.findall(r"\w+", text.lower())
        fragments.update(set(zip(tokens, tokens[1:], tokens[2:], tokens[3:], tokens[4:])))
    return sum(count > 1 for count in fragments.values())


def measure(suite, row):
    if suite == "local-tool":
        endings = [entry["chunks"][-1][1] for entry in row["requests"]]
        local_input = sum(packet["timings"]["prompt_n"] + packet["timings"]["cache_n"] for packet in endings)
        return dict(suite=suite, task=row["task"], mode=row["mode"], repeat=row["repeat"],
                    success=int(row["success"]), first_success=int(row["success"]),
                    seconds=row["seconds"], plan_seconds=0, branch_stage_seconds=0, branches=2,
                    input_tokens=local_input, cached_tokens=sum(packet["timings"]["cache_n"] for packet in endings),
                    output_tokens=sum(packet["timings"]["predicted_n"] for packet in endings),
                    reasoning_tokens=0, estimated_usd=0, protocol_or_transport_error=0, repair_seconds=0)
    usage = row["usage"]
    trace = row["requests"]
    plan_trace = row.get("plan_requests", [])
    joined = next((event for event in row["events"] if event["event"] == "join"), {})
    branches = joined.get("targets", [])
    mode = row["mode"]
    if suite.startswith("native"):
        branches = [event["label"] for event in row["events"] if event["event"] == "fork"]
    branch_seconds = [entry["seconds"] for entry in trace if entry["label"].split(":")[0] in branches]
    repair = next((entry["seconds"] for entry in trace if entry["label"] == "repair"), 0)
    duplicate_ngrams = report_overlap(row["outputs"]) if row["task"] == "report" and "outputs" in row else None
    raw = row.get("final", {})
    first = row.get("first", {})
    success = int(row.get("success", raw.get("success", False)))
    case = dict(suite=suite, task=row["task"], mode=mode, repeat=row["repeat"], success=success,
                seconds=row["seconds"], plan_seconds=row.get("plan_seconds", 0),
                branch_stage_seconds=joined.get("branch_seconds", 0),
                branch_request_sum=sum(branch_seconds), branch_request_max=max(branch_seconds, default=0),
                repair_seconds=repair, branches=len(branches),
                protocol_or_transport_error=int(bool(row.get("error"))),
                first_success=int(first.get("success", success)), tests_or_checks_passed=raw.get(
                    "passed", sum(raw.get("checks", {}).values())),
                duplicate_5grams=duplicate_ngrams,
                sibling_bytes=sum(len(m["content"].split("\nCompleted siblings available as context:\n")[1].encode())
                                  for e in trace for m in e["request"].get("messages", [])[-1:]
                                  if "\nCompleted siblings available as context:\n" in (m["content"] or "")),
                max_prompt_tokens=max(((entry.get("response", {}).get("usage") or {}).get(
                    "prompt_tokens", 0) for entry in plan_trace + trace), default=0), **usage)
    if suite in {"native-staged", "native-explicit", "native-outline"} and "text" in row:
        checks = check(row["text"], strict_headings=False)
        case["format_relaxed_success"] = int(checks["ids"] and checks["paragraphs"] == 4)
    return case


def summarize(suites, output):
    trials = []
    billable = {}
    for path in suites:
        name = path.name.split(".")[0]
        rows = read_rows(path)
        next(rows)  # configuration
        for row in rows:
            trials.append(measure(name, row))
            if name != "local-tool":
                for entry in row.get("plan_requests", []) + row["requests"]:
                    # Shared plans and the frozen width replay have identical records.
                    billable[entry["utc"]] = entry
    metrics = sorted({key for row in trials for key in row})
    with (output / "trials.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=metrics)
        writer.writeheader()
        writer.writerows(trials)
    observed = prices(billable.values())
    (output / "usage.json").write_text(json.dumps(observed, indent=2) + "\n")

    groups = defaultdict(list)
    for row in trials:
        groups[row["suite"], row["task"], row["mode"]].append(row)
    with (output / "summary.md").open("w") as stream:
        stream.write("# Experimental aggregates\n\nMedians use all trials, including failures. "
                     "USD is estimated from hosted provider usage and published prices. "
                     "The local tool fixture has no API charge.\n\n")
        stream.write("| Suite | Task | Mode | Success | First pass | Wall s | Plan s | Branch stage s | "
                     "Forks | Input | Cache hit % | Output | Reasoning | Est. USD | Errors | Repairs |\n")
        stream.write("|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|\n")
        for (suite, task, mode), rows in sorted(groups.items()):
            n = len(rows)
            hit = sum(r["cached_tokens"] for r in rows)
            total = sum(r["input_tokens"] for r in rows)
            mid = {key: median(r[key] for r in rows) for key in
                   ("seconds", "plan_seconds", "branch_stage_seconds", "branches", "input_tokens",
                    "output_tokens", "reasoning_tokens", "estimated_usd")}
            stream.write(f'| {suite} | {task} | {mode} | {sum(r["success"] for r in rows)}/{n} | '
                         f'{sum(r["first_success"] for r in rows)}/{n} | {mid["seconds"]:.2f} | '
                         f'{mid["plan_seconds"]:.2f} | {mid["branch_stage_seconds"]:.2f} | '
                         f'{mid["branches"]:.0f} | {mid["input_tokens"]:.0f} | '
                         f'{hit / max(1, total):.1%} | {mid["output_tokens"]:.0f} | '
                         f'{mid["reasoning_tokens"]:.0f} | {mid["estimated_usd"]:.5f} | '
                         f'{sum(r["protocol_or_transport_error"] for r in rows)} | '
                         f'{sum(bool(r["repair_seconds"]) for r in rows)} |\n')
        stream.write("\n## Paired scheduling comparisons\n\n"
                     "Only blocks in which both arms launched at least one branch enter this table. "
                     "A ratio above 1 favors parallel scheduling.\n\n"
                     "| Suite | Task | Paired blocks | Median serial / parallel wall | "
                     "Median serial / parallel branch stage | Both succeeded |\n"
                     "|---|---|---:|---:|---:|---:|\n")
        for suite, task, mode in sorted(groups):
            if mode != "parallel":
                continue
            serial = groups.get((suite, task, "isolated"), groups.get((suite, task, "serial"), []))
            parallel = groups[suite, task, "parallel"]
            pairs = [(s, p) for s in serial for p in parallel if s["repeat"] == p["repeat"]
                     and s["branches"] and p["branches"]]
            if not pairs:
                continue
            ratios = [s["seconds"] / p["seconds"] for s, p in pairs]
            stage_ratios = [s["branch_stage_seconds"] / p["branch_stage_seconds"]
                            for s, p in pairs if p["branch_stage_seconds"]]
            stage = f"{median(stage_ratios):.2f}×" if stage_ratios else "—"
            stream.write(f'| {suite} | {task} | {len(pairs)} | {median(ratios):.2f}× | '
                         f'{stage} | {sum(s["success"] and p["success"] for s, p in pairs)} |\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("traces", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, default=Path("results"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    summarize(args.traces, args.out)


if __name__ == "__main__":
    main()
