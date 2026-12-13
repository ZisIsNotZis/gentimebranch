"""Summarize paired standard benchmark runs, using archived outputs for BBH scoring."""
import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path
from statistics import median

from direct_summary import MODE_LABELS, interpret
from run_standard import MODES, answer_text, grade_reasoning


SUITE_LABELS = {
    "formal-reasoning-release": "BBH 修订后，三轮",
    "formal-swe": "SWE-bench Pro V2 首轮",
    "formal-swe-release": "SWE-bench Pro V2 修订后复测",
    "formal-terminal-release": "Terminal-Bench 4.1 指标",
    "formal-swe-structured": "SWE-bench Pro V2",
    "formal-terminal-structured": "Terminal-Bench 4.1",
}


def read_trace(path):
    with gzip.open(path, "rt") as stream:
        return json.load(stream)


def collect(directory):
    config = json.loads((directory / "config.json").read_text())
    suite = config["suite"]
    rows = []
    for line in (directory / "trials.jsonl").read_text().splitlines():
        trial = json.loads(line)
        if "trace" in trial:
            trace = read_trace(directory / trial["trace"])
            trial.update(interpret(trace))
            if suite == "reasoning":
                grade = grade_reasoning(answer_text(trace["agent"]), trace["verifier"]["expected"],
                                        trial["task"].rsplit(".", 1)[0])
                trial["archived_success"] = trial["success"]
                trial.update(grade)
        rows.append(trial)
    return rows


def show(suite, rows):
    pairs = defaultdict(dict)
    for row in rows:
        pairs[row["task"], row["repeat"]][row["mode"]] = row
    if not rows:
        return
    print(f"\n### {SUITE_LABELS.get(suite, suite)}\n")
    print("| 模式 | 通过 / 已判 | 基础设施无效 | 中位耗时 s | 总耗时 s | API 活跃 s | 验收总耗时 s | 输入 | 缓存命中 | 输出 | 峰值上下文 | API 次数 | 工具调用 | 分支 | 分支重叠 s | 回退 | 估计 USD |")
    print("|---|" + "---:|" * 16)
    for mode in MODES:
        arm = [row for row in rows if row["mode"] == mode]
        graded = [row for row in arm if row["valid"]]
        measured = [row for row in arm if "calls" in row]
        if not measured:
            print(f'| {MODE_LABELS[mode]} | 0/{len(graded)} | {len(arm)-len(graded)} |' + ' — |' * 14)
            continue
        def total(key):
            return sum(row[key] for row in measured)
        print(f'| {MODE_LABELS[mode]} | {sum(row["success"] for row in graded)}/{len(graded)} | '
              f'{len(arm)-len(graded)} | {median(row["agent_seconds"] for row in measured):.2f} | '
              f'{total("agent_seconds"):.2f} | {total("api_active"):.2f} | {total("verifier_seconds"):.2f} | {total("tokens_in"):,} | '
              f'{total("cache"):,} | {total("tokens_out"):,} | {max(row["max_context"] for row in measured):,} | '
              f'{total("calls")} | {total("tools")} | {total("branches")} | {total("leaf_overlap"):.2f} | '
              f'{total("root_fallbacks") + total("reasoning_recoveries")} | '
              f'{total("peak_cost")/2:.4f}–{total("peak_cost"):.4f} |')
    print("\n| 分支模式 | 有效配对 | 同时通过 | 同时通过的中位提速 |")
    print("|---|---:|---:|---:|")
    for mode in MODES[1:]:
        paired = [(arms["normal"], arms[mode]) for arms in pairs.values()
                  if all(arm in arms and arms[arm]["valid"] for arm in ("normal", mode))]
        joint = [normal["agent_seconds"] / branch["agent_seconds"]
                 for normal, branch in paired if normal["success"] and branch["success"]]
        speedup = f"{median(joint):.2f}×" if joint else "—"
        print(f"| {MODE_LABELS[mode]} | {len(paired)} | {len(joint)} | {speedup} |")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=Path)
    parser.add_argument("--details", type=Path)
    args = parser.parse_args()
    details = {}
    for folder in args.directories:
        cohort = folder / "cohort.json"
        if cohort.is_file():
            indexes = [folder / location / "trials.jsonl" for location in json.loads(cohort.read_text())]
        elif (folder / "trials.jsonl").is_file():
            indexes = [folder / "trials.jsonl"]
        else:
            indexes = sorted(folder.glob("*/trials.jsonl"))
        if indexes:
            details[folder.name] = [row for index in indexes for row in collect(index.parent)]
            show(folder.name, details[folder.name])
    if args.details:
        args.details.write_text(json.dumps(details, ensure_ascii=False))


if __name__ == "__main__":
    main()
