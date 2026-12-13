"""Run paired hosted agent trials with the upstream SWE-bench Pro V2 verifier."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import random
from time import perf_counter

from dsml_probe import load_encoder
from swe_agent import run
from direct_agent import run as run_direct
from swe_environment import sandbox


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks-root", required=True, type=Path)
    parser.add_argument("--images", required=True, type=Path)
    parser.add_argument("--tasks", required=True, type=Path)
    parser.add_argument("--encoder", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--host-fallback", type=Path, help="mapping of task IDs to absolute source and venv paths")
    parser.add_argument("--direct", action="store_true")
    parser.add_argument("--guided", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--seed", type=int, default=245)
    parser.add_argument("--fork-policy", choices=("inline", "slots"), default="inline")
    parser.add_argument("--turns", type=int, default=30)
    parser.add_argument("--seconds", type=int, default=480)
    parser.add_argument("--modes", nargs="+", choices=("normal", "fork", "tool", "auto", "serial", "prefix-control", "auto-guided", "tool-guided", "tool-lean",
                                 "branch-native", "branch-tool", "branch-hybrid"),
                        default=["normal", "fork", "tool"])
    args = parser.parse_args()
    if not args.direct and any(mode not in {"normal", "fork", "tool"} for mode in args.modes):
        parser.error("legacy prefix and prompt controls require --direct")
    if args.direct and "fork" in args.modes:
        parser.error("use auto for the direct automatic mode")
    encoder = load_encoder(args.encoder)
    ids = args.tasks.read_text().splitlines()
    fallbacks = json.loads(args.host_fallback.read_text()) if args.host_fallback else {}
    args.images.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True)
    rng = random.Random(args.seed)
    source_files = [p for p in sorted(Path(__file__).parent.glob("*.py")) if not p.name.startswith("test_")]
    source_files.append(Path(__file__).resolve().parents[1] / "inference.py")
    code = {p.name: sha256(p.read_bytes()).hexdigest() for p in source_files}
    config = {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}
    config.update(code_sha256=code, encoder_sha256=sha256(args.encoder.read_bytes()).hexdigest(),
                  requested_tasks=ids, host_fallbacks=fallbacks)
    (args.out / "config.json").write_text(json.dumps(config, indent=2) + "\n")

    def options(task_id):
        entry = fallbacks.get(task_id)
        return {key: Path(value) for key, value in entry.items()} if entry else {}

    qualified = []
    for task_id in ids:
        task = args.tasks_root / task_id
        base = args.images / task_id
        kw = options(task_id)
        if not kw and not (base / "image.ref").exists():
            print(task_id, "missing benchmark image", flush=True)
            continue
        oracle = (task / "solution" / "gold_patch.diff").read_text()
        with sandbox(base, **kw) as clean:
            revision = clean.run("git rev-parse HEAD")
            blank = clean.grade(task, "")
        with sandbox(base, **kw) as clean:
            positive = clean.grade(task, oracle)
        data = dict(task=task_id, revision=revision, empty=blank, oracle=positive,
                    environment="adapted-host" if kw else "rootless-official-rootfs")
        (args.out / f"{task_id}.preflight.json").write_text(json.dumps(data, ensure_ascii=False))
        good = positive.get("valid") and positive.get("success") and blank.get("valid") and not blank.get("success")
        print(task_id, "oracle and empty checks", good, flush=True)
        if good:
            qualified.append(task_id)

    if args.check_only:
        return
    with (args.out / "trials.jsonl").open("x") as table:
        for repeat in range(args.repeats):
            block = qualified.copy()
            rng.shuffle(block)
            for task_id in block:
                task = args.tasks_root / task_id
                base = args.images / task_id
                kw = options(task_id)
                modes = args.modes.copy()
                rng.shuffle(modes)
                for mode in modes:
                    relative = f"{task_id}.{repeat}.{mode}.json.gz"
                    checkpoint = args.out / f"{relative}.checkpoint"

                    def save_checkpoint(data):
                        staging = checkpoint.with_suffix(".tmp")
                        with gzip.open(staging, "wt", encoding="utf-8") as stream:
                            json.dump(data, stream, ensure_ascii=False)
                        staging.replace(checkpoint)

                    with sandbox(base, **kw) as agent:
                        runner = run_direct if args.direct else run
                        engine = mode if mode.startswith("branch-") else mode.partition("-")[0]
                        extra = {"guided": args.guided or engine != mode, "lean": mode.endswith("-lean")} if args.direct else {}
                        record = runner((task / "instruction.md").read_text(), agent, engine, encoder,
                                     turns=args.turns, seconds=args.seconds, checkpoint=save_checkpoint,
                                     fork_policy=args.fork_policy, **extra)
                        capture = agent.snapshot()
                    save_checkpoint(dict(agent=record, capture=capture))
                    patch = capture["stdout"]
                    started = perf_counter()
                    with sandbox(base, **kw) as verifier:
                        score = verifier.grade(task, patch) if capture["code"] == 0 else {"valid": False}
                    trial = dict(task=task_id, repeat=repeat, mode=mode, trace=relative,
                                 agent_seconds=record["seconds"], verifier_seconds=perf_counter() - started,
                                 success=score.get("success", False), valid=score.get("valid", False),
                                 end=record["end"], requests=len(record["requests"]),
                                 batches=sum(e["event"] == "batch_declared" for e in record["events"]),
                                 forks=sum(e["event"] == "fork" for e in record["events"]),
                                 joins=sum(e["event"] == "join" for e in record["events"]))
                    with gzip.open(args.out / relative, "wt", encoding="utf-8") as file:
                        json.dump(trial | dict(agent=record, capture=capture, verifier=score), file, ensure_ascii=False)
                    checkpoint.unlink(missing_ok=True)
                    table.write(json.dumps(trial) + "\n")
                    table.flush()
                    print(mode, trial["success"], trial["agent_seconds"], trial["batches"], flush=True)


if __name__ == "__main__":
    main()
