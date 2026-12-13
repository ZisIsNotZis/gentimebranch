"""Summarize one local-provider campaign without pooling other models."""
import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path
from statistics import median


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--reference", type=Path, help="Reuse an equivalent ordinary-mode run")
    parser.add_argument("--independent", nargs="+", default=[],
                        help="Preregistered independent multi-output cases")
    args = parser.parse_args()
    root = args.run
    config = json.loads((root / "config.json").read_text())
    if config["provider"] != "qwen-local":
        parser.error("expected a local Qwen campaign")
    groups = defaultdict(list)
    normal = {}
    def rows(folder):
        for line in (folder / "trials.jsonl").read_text().splitlines():
            row = json.loads(line)
            with gzip.open(folder / row["trace"], "rt") as stream:
                trace = json.load(stream)
            requests = trace["agent"]["requests"]
            tools = trace["agent"].get("executed_tools")
            if tools is None:
                tools = sum(e.get("role") == "tool" for e in trace["agent"].get("messages", []))
            usage = [(r.get("response") or {}).get("usage") or {} for r in requests]
            items = [right for item, right in trace.get("grade", {}).get("checks", {}).items() if item.isdecimal()]
            yield row | dict(output=sum(u.get("completion_tokens", 0) for u in usage),
                             input=sum(u.get("prompt_tokens", 0) for u in usage),
                             cached=sum((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0 for u in usage),
                             cache_observed=sum((u.get("prompt_tokens_details") or {}).get("cached_tokens") is not None
                                                for u in usage),
                             generation_requests=len(requests),
                             peak=max((u.get("prompt_tokens", 0) for u in usage), default=0),
                             tools=tools,
                             controls=len(trace["agent"].get("provider_controls", [])),
                             joined_outputs=max((e.get("outputs", e["count"]) for e in trace["agent"]["events"]
                                                 if e.get("event") == "join" and e.get("kind") in
                                                 ("native-content", "content", "reply", "inline-speak", "ready-think")),
                                                default=0),
                             item_passes=sum(items), item_total=len(items),
                             raw=sum(r["path"] == "/v1/completions" for r in requests),
                             missing=sum("completion_tokens" not in u for u in usage))

    if args.reference:
        reference = json.loads((args.reference / "config.json").read_text())
        controls = ("provider", "model", "reasoning_effort", "logical_tokens_per_second", "endpoint",
                    "context", "token_budget", "turn_max_tokens", "turns", "guided")
        hashes = config.get("tasks_sha256", {})
        endpoints = lambda data: data.get("endpoints", [data.get("endpoint")])
        if (not hashes or endpoints(config) != endpoints(reference)
                or any(config.get(key) != reference.get(key) for key in controls)
                or any(reference.get("tasks_sha256", {}).get(task) != digest for task, digest in hashes.items())
                or any(config["sha256"].get(source) != reference["sha256"].get(source)
                       for source in ("short_branch_dataset.py", "short_branch_confirm.py",
                                      "short_reply_dataset.py", "short_branch_wave15.py", "short_branch_wave22.py", "short_branch_wave24.py", "reasoning_wave26.py", "visible_sections_wave16.py"))):
            parser.error("reference settings, tasks and evaluator must match")
        for row in rows(args.reference):
            if row["mode"] == "normal":
                normal[row["task"], row["repeat"]] = row

    for row in rows(root):
        groups[row["mode"]].append(row)
        if row["mode"] == "normal":
            normal[row["task"], row["repeat"]] = row
    print(f'# Qwen local results ({sum(map(len, groups.values()))}/{len(config["schedule"])} trials)')
    if args.reference:
        print(f"\nPaired ordinary trials: `{args.reference}`.")
    print()
    print("| Mode | Passed | Logical median (s) | Wall median (s) | Output tokens | Input tokens | Reported cached tokens | Peak input | Tools | Forks | Raw calls | Control calls | Unmetered requests | Paired logical speedup |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for mode in config["modes"]:
        rows = groups[mode]
        if not rows:
            continue
        ratios = [normal[r["task"], r["repeat"]]["logical_seconds"] / r["logical_seconds"] for r in rows
                  if mode != "normal" and r["success"] and r["logical_seconds"] > 0
                  and (r["task"], r["repeat"]) in normal
                  and normal[r["task"], r["repeat"]]["success"]
                  and not r["missing"] and not normal[r["task"], r["repeat"]]["missing"]]
        ratio = f"{median(ratios):.2f}× (n={len(ratios)})" if ratios else "—"
        cache_count = sum(r["cache_observed"] for r in rows)
        requests = sum(r["generation_requests"] for r in rows)
        cache = f'{sum(r["cached"] for r in rows):,} ({cache_count}/{requests} requests)' if cache_count else "—"
        print(f'| {mode} | {sum(r["success"] for r in rows)}/{len(rows)} | '
              f'{median(r["logical_seconds"] for r in rows):.2f} | {median(r["agent_seconds"] for r in rows):.2f} | '
              f'{sum(r["output"] for r in rows):,} | {sum(r["input"] for r in rows):,} | '
              f'{cache} | {max(r["peak"] for r in rows):,} | '
              f'{sum(r["tools"] for r in rows)} | {sum(r["forks"] for r in rows)} | '
              f'{sum(r["raw"] for r in rows)} | {sum(r["controls"] for r in rows)} | '
              f'{sum(r["missing"] for r in rows)} | {ratio} |')
    if normal and any(mode != "normal" for mode in groups):
        print("\n| Task | Repeat | Candidate | Ordinary pass | Candidate pass | Logical ordinary → candidate (s) | Forks | Joined outputs | Logical scheduling headroom (s) |")
        print("|---|---:|---|---|---|---:|---:|---:|---:|")
        for mode, rows in groups.items():
            if mode == "normal":
                continue
            for row in sorted(rows, key=lambda r: (r["task"], r["repeat"])):
                base = normal.get((row["task"], row["repeat"]))
                if base:
                    saved = f'{row["output"] / 200 - row["logical_seconds"]:.3f}' if not row["missing"] else "—"
                    print(f'| {row["task"]} | {row["repeat"]} | {mode} | {base["success"]} | {row["success"]} | '
                          f'{base["logical_seconds"]:.3f} → {row["logical_seconds"]:.3f} | {row["forks"]} | '
                          f'{row["joined_outputs"]} | {saved} |')
    if config.get("split") in ("bbh-replies", "bbh-ready-synthesis", "bbh-sealed-synthesis", "bbh-tail-synthesis"):
        print("\n| Mode | Labeled answers correct | Complete groups passed |")
        print("|---|---:|---:|")
        for mode, rows in groups.items():
            print(f'| {mode} | {sum(r["item_passes"] for r in rows)}/{sum(r["item_total"] for r in rows)} | '
                  f'{sum(r["success"] for r in rows)}/{len(rows)} |')
    if args.independent:
        print("\nIndependent multi-output cases named before inference.")
        cap = min(config["turn_max_tokens"], config["token_budget"])
        for mode, rows in groups.items():
            if mode == "normal":
                continue
            matched = [(normal[r["task"], r["repeat"]], r) for r in rows
                       if (r["task"], r["repeat"]) in normal]
            losses = [r["task"] for base, r in matched if base["success"] and not r["success"]]
            paired = [(base, r) for base, r in matched if r["task"] in args.independent
                      and base["success"] and r["success"] and not (base["missing"] or r["missing"])
                      and r["logical_seconds"] > 0]
            wins = [r["task"] for base, r in paired if r["joined_outputs"] >= 2
                    and r["logical_seconds"] < base["logical_seconds"]]
            budget_review = [r["task"] for _, r in paired if r["output"] > cap]
            ratio = median(base["logical_seconds"] / r["logical_seconds"] for base, r in paired) if paired else None
            print(f'- {mode}: {len(losses)} ordinary passes lost ({", ".join(losses) or "none"}); '
                  f'{len(wins)} multi-output scheduling wins ({", ".join(wins) or "none"}).')
            if ratio is not None:
                print(f'  Paired independent logical median speedup {ratio:.2f}× across {len(paired)} both-pass cases.')
            if budget_review:
                print(f'  Per-turn budget audit required ({", ".join(budget_review)}).')
    print()
    print("Logical decode uses 200 tokens/s per active continuation. Unmetered requests have unknown decode time. "
          "Paired speedups include jointly passing trials with complete metering only. Scheduling headroom is the "
          "emitted tokens of that exact trace at a single serial clock minus its measured logical critical path. "
          "It does not predict what a serial model would have emitted.")


if __name__ == "__main__":
    main()
