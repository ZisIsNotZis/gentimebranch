"""Manifest and execute pre-fix Qwen conditions that used changed branch paths."""
import argparse
import json
import os
from pathlib import Path
from select import select
import subprocess
import sys


def finalize(output):
    plan = json.loads((output / "manifest.json").read_text())
    rows = []
    for item in plan:
        if not item["affected_trials"]:
            continue
        trial_file = Path(item["output"]) / "trials.jsonl"
        trials = [json.loads(line) for line in trial_file.read_text().splitlines()] if trial_file.exists() else []
        rows.append(dict(source=item["source"], expected=item["affected_trials"],
                         recorded=len(trials), passed=sum(trial["success"] for trial in trials)))
    result = {key: sum(row[key] for row in rows) for key in ("expected", "recorded", "passed")}
    result["campaigns"] = rows
    (output / "completion.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"{result['recorded']}/{result['expected']} recorded, {result['passed']} passed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--finalize-after", type=int, metavar="PID")
    args = parser.parse_args()
    if args.finalize_after:
        try:
            descriptor = os.pidfd_open(args.finalize_after)
        except ProcessLookupError:
            pass
        else:
            try:
                select([descriptor], [], [])
            finally:
                os.close(descriptor)
        finalize(args.out)
        return
    args.out.mkdir(parents=True, exist_ok=args.plan_only)
    plan = []
    configs = sorted(Path("results").glob("qwen-wave*/config.json"))
    configs.extend(Path("results", name, "config.json") for name in ("qwen-local-unified", "qwen-local-smoke"))
    configs.sort(key=lambda p: (p.parent.name != "qwen-wave15-file-confirm", p.parent.name))
    for path in configs:
        name = path.parent.name
        if name.startswith("qwen-wave20"):
            continue
        data = json.loads(path.read_text())
        schedule = data.get("schedule", [])
        if not schedule:
            continue
        modes = data["modes"]
        scope = data.get("scope")
        ready_file = scope == "ready checkpoint only"
        if ready_file:
            selected = [m for m in modes if m in {"native-rolling", "branch-tool+prefix", "branch-tool+bundle", "staged"}]
        elif scope == "ready reply sections only":
            selected = []
        else:
            selected = [m for m in modes if m in {"branch-tool+sections", "branch-tool+route"}
                        or (data.get("split") not in {"short-replies", "visible-dev", "visible-holdout", "bbh-replies"}
                            and m in {"branch-tool", "branch-tool+prefix", "branch-tool+bundle",
                                      "branch-hybrid", "branch-native", "branch-native+rolling"})]
        row = dict(source=str(path.parent), affected_trials=sum(m in selected for _, _, m in schedule),
                   excluded_modes=[m for m in modes if m not in selected], modes=selected)
        plan.append(row)
        if not selected:
            continue
        cases = list(dict.fromkeys(task for _, task, mode in schedule if mode in selected))
        output = args.out / name
        if ready_file:
            command = ["study/replay_ready_wave.py", "--reference", data["paired_reference"],
                       "--split", "wave15" if data.get("dataset") == "short-branch-wave15-v1" else "short-dev"]
        else:
            command = ["study/direct_workloads.py", "--provider", "qwen-local", "--split", data["split"],
                       "--context", str(data.get("context", 16384)), "--turns", str(data.get("turns", 14)),
                       "--token-budget", str(data.get("token_budget", 12000)), "--workers", str(args.workers),
                       "--bundle-leaf", data.get("bundle_leaf", "raw")]
            for flag in ("guided", "file_continuation", "file_bundles_only"):
                if data.get(flag):
                    command.append("--" + flag.replace("_", "-"))
            if data.get("prompt_from"):
                command += ["--prompt-from", data["prompt_from"]]
            if data["split"] == "bbh-replies":
                command += ["--bbh-cache", "results/direct-bbh/data"]
        row["cap"] = data.get("turn_max_tokens", data.get("cap", 4096))
        row["command"] = [sys.executable, *command, "--repeats", str(data.get("repeats", 1)),
                          "--out", str(output), "--cases", *cases, "--modes", *selected]
        row["output"] = str(output)
    (args.out / "manifest.json").write_text(json.dumps(plan, indent=2) + "\n")
    print(f"{sum(row['affected_trials'] for row in plan)} affected trials in "
          f"{sum(bool(row['affected_trials']) for row in plan)} campaigns", flush=True)
    if args.plan_only:
        return
    with (args.out / "journal.jsonl").open("a", buffering=1) as journal:
        for row in plan:
            if not row["affected_trials"]:
                continue
            env = os.environ | {"PYTHONPATH": "study:.", "GENTIME_TURN_MAX_TOKENS": str(row["cap"])}
            code = subprocess.run(row["command"], env=env).returncode
            journal.write(json.dumps(dict(source=row["source"], output=row["output"], returncode=code)) + "\n")
            if code == 0:
                output = Path(row["output"])
                with (output / "summary.md").open("w") as report:
                    subprocess.run([sys.executable, "study/summarize_qwen.py", str(output)], stdout=report)
    finalize(args.out)


if __name__ == "__main__":
    main()
