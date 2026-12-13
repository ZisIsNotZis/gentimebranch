"""Summarize the hosted DSML experiments and completed benchmark blocks."""
import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path
from statistics import median

from dsml_probe import EOS
from bench import prices


def rows(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def trial_latency(row):
    calls = row["requests"]
    return max(c["utc"] + c["seconds"] for c in calls) - min(c["utc"] for c in calls)


def analyze_cloud(paths):
    print("| Fixture | Mode | Success | Exact typed bodies | Exact readback, EOS normalized | Median s | Cut requests |")
    print("|---|---|---:|---:|---:|---:|---:|")
    for path in paths:
        groups = defaultdict(list)
        for row in rows(path):
            if "mode" in row:
                groups[row["mode"]].append(row)
        for mode, data in sorted(groups.items()):
            bodies = sum("readback" in r for r in data)
            normalized = sum(r.get("readback", "").strip().removesuffix(EOS).replace(" ", "") == "J7N82,X9Y28"
                             for r in data)
            success = sum(r["success"] for r in data)
            wall = median(map(trial_latency, data))
            cuts = sum(q.get("client_stop", False) for r in data for q in r["requests"])
            print(f"| {path.name.split('.')[0]} | {mode} | {success}/{len(data)} | {bodies}/{len(data)} | "
                  f"{normalized}/{len(data)} | {wall:.2f} | {cuts} |")


def analyze_bench(folders):
    groups = defaultdict(list)
    for folder in folders:
        table = folder / "trials.jsonl"
        if table.exists():
            for row in rows(table):
                groups[(folder, row["mode"])].append(row)
    if not groups:
        return
    generation = {key: data for key, data in groups.items() if "agent_seconds" in data[0]}
    fixed = {key: data for key, data in groups.items() if "agent_seconds" not in data[0]}
    print("\n| Suite | Mode | Success / graded | Agent s | Batches | Forks | Join | Cache/input | USD metered |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for (folder, mode), data in sorted(generation.items()):
        time = median(r["agent_seconds"] for r in data)
        counts = [sum(r[key] for r in data) for key in ("batches", "forks", "joins")]
        trace = []
        for row in data:
            with gzip.open(folder / row["trace"], "rt") as stream:
                trace.extend(json.load(stream)["agent"]["requests"])
        usage = prices(trace)
        charge = f'{usage["estimated_usd"]:.5f}' + ("+" if usage["usage_calls"] < len(trace) else "")
        hit = usage["cached_tokens"] / max(1, usage["input_tokens"])
        print(f"| {folder.name} | {mode} | {sum(r['success'] for r in data)}/{sum(r['valid'] for r in data)} "
              f"| {time:.2f} | {counts[0]} | {counts[1]} | {counts[2]} | {hit:.0%} | {charge} |")
    print("\nA + after cost marks requests without provider usage, including client-truncated streams.")
    if fixed:
        print("\n| Fixed checkpoint | Mode | Success | Stage median s | Incomplete batches |")
        print("|---|---|---:|---:|---:|")
        for (folder, mode), data in sorted(fixed.items()):
            print(f"| {folder.name} | {mode} | {sum(row['success'] for row in data)}/{len(data)} | "
                  f"{median(row['seconds'] for row in data):.2f} | "
                  f"{sum(bool(row['error']) for row in data)} |")



COMPARISON_SUITES = {
    "完整任务": ("swe-ansible-v3", "swe-ansible-extra", "swe-openlibrary-v3",
                 "swe-openlibrary-extra", "swe-openlibrary-old-final", "swe-qutebrowser-v4",
                 "swe-qutebrowser-slots"),
    "固定批次": ("swe-fixed-slots", "swe-qutebrowser-checkpoint", "swe-openlibrary-checkpoint"),
}
MODE_NAMES = {"normal": "正常", "fork": "DSML fork", "tool": "延迟工具参数"}


def comparison(root):
    print("| 口径 | 模式 | 通过 | 耗时中位 / 合计 | 累计输入 token | 生成 token（含推理） | "
          "最大单请求上下文 | API 请求 | 工具执行 / 已应用编辑 | 用量覆盖 |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for scope, suites in COMPARISON_SUITES.items():
        by_mode = defaultdict(list)
        for suite in suites:
            folder = root / suite
            for row in rows(folder / "trials.jsonl"):
                with gzip.open(folder / row["trace"], "rt", encoding="utf-8") as stream:
                    trial = json.load(stream)
                agent = trial.get("agent")
                requests = (agent or trial)["requests"]
                usage_packets = [packet for request in requests
                                 if (packet := request.get("response", {}).get("usage"))]
                if agent is None:
                    targets = json.loads((folder / "config.json").read_text())["targets"]
                    tools = len(targets) if trial["patch"] else 0
                else:
                    tools = sum(event["event"] == "tool_result" for event in agent["events"])
                by_mode[row["mode"]].append(dict(
                    success=row["success"], wall=row.get("agent_seconds", row.get("seconds")),
                    requests=len(requests), tools=tools, metered=len(usage_packets),
                    input=sum(packet["prompt_tokens"] for packet in usage_packets),
                    output=sum(packet["completion_tokens"] for packet in usage_packets),
                    context=max((packet["prompt_tokens"] for packet in usage_packets), default=None),
                ))
        for mode, name in MODE_NAMES.items():
            trials = by_mode[mode]
            coverage = sum(row["metered"] for row in trials)
            calls = sum(row["requests"] for row in trials)
            partial = "†" if coverage < calls else ""

            def mid(key):
                return median(row[key] for row in trials if row[key] is not None)

            elapsed = sum(row["wall"] for row in trials)
            metered_trials = sum(row["metered"] > 0 for row in trials)

            def token_mid(key):
                if metered_trials * 2 <= len(trials):
                    return "—"
                return f"{mid(key):,.0f}{partial}"

            print(f'| {scope} | {name} | {sum(row["success"] for row in trials)}/{len(trials)} | '
                  f'{mid("wall"):.2f} s / {elapsed:.2f} s | {token_mid("input")} | '
                  f'{token_mid("output")} | {token_mid("context")} | {mid("requests"):g} | '
                  f'{mid("tools"):g} | {coverage}/{calls} |')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cloud", nargs="*", type=Path, default=[])
    parser.add_argument("--swe", nargs="*", type=Path, default=[])
    parser.add_argument("--comparison", type=Path, help="result directory for the two-scope comparison")
    args = parser.parse_args()
    if args.cloud:
        analyze_cloud(args.cloud)
    analyze_bench(args.swe)
    if args.comparison:
        comparison(args.comparison)


if __name__ == "__main__":
    main()
