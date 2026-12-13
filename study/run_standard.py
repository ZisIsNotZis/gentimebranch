"""Run four matched configurations on frozen, unmodified benchmark tasks."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import gzip
from hashlib import sha256
import json
from pathlib import Path
import random
import re
from subprocess import SubprocessError
from time import perf_counter
from types import SimpleNamespace

from direct_agent import TURN_CAP, run
from dsml_probe import load_encoder
from swe_environment import sandbox, verify_terminal
from unified_branch import PROFILES


MODES = ("normal", "branch-hybrid", "branch-native", "branch-tool")
assert set(MODES[1:]) == PROFILES.keys()
SYSTEM = "Solve the task."
WORKSPACE_SYSTEM = "Solve the task in the provided workspace. Verify your work when appropriate."
REASONING = (
    ("logical_deduction_seven_objects", 29),
    ("multistep_arithmetic_two", 37),
    ("temporal_sequences", 53),
    ("tracking_shuffled_objects_seven_objects", 67),
)
CHOICE = re.compile(
    r"(?:(?i:(?:so\s+)?(?:the\s+)?(?:correct\s+)?(?:answer|option)(?:\s+is)?)[ :]+)?"
    r"\(([A-Z])\)(?:\s*[^()]{0,80})?"
)


def answer_text(agent):
    return next((message["content"] for message in reversed(agent["messages"])
                 if message["role"] == "assistant" and not message.get("tool_calls")), "") or ""


def grade_reasoning(text, expected, category):
    # Accept an unambiguous answer line with an explanation on other lines.
    lines = [line.strip().replace("**", "").strip("`") for line in text.splitlines() if line.strip()]
    value = ""
    if category == "multistep_arithmetic_two":
        closing = re.compile(r"(?:\\[\])]|</[a-zA-Z][\w-]*>)+$")
        math_lines = [plain for line in lines if (plain := closing.sub("", line).strip()) and plain != r"\["]
        last = math_lines[-1] if math_lines else ""
        last = re.sub(r"\\boxed\{(-?\d+)\}", r"\1", last)
        last = re.sub(r"\\[()\[\]]", "", last)
        match = re.search(r"(-?\d+)\s*[.!]*$", last)
        value = match[1] if match else ""
    else:
        choices = set()
        for line in lines:
            match = CHOICE.fullmatch(line)
            if not match:
                match = re.fullmatch(r"(?:[Aa]nswer:?\s*)?([A-Z])[.!]?", line)
            if match:
                choices.add(match[1])
        if len(choices) == 1:
            value = f"({choices.pop()})"
    return {"valid": True, "success": value == expected, "answer": value, "expected": expected}


def select_tasks(args):
    if args.suite == "reasoning":
        return [(f"{category}.{index}", args.tasks_root / f"{category}.json", (category, index))
                for category, index in REASONING]
    return [(task_id, args.tasks_root / task_id, None)
            for task_id in args.tasks.read_text().splitlines() if task_id.strip()]


def write_trace(path, record):
    with gzip.open(path, "wt", encoding="utf-8") as file:
        json.dump(record, file, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["swe", "terminal", "reasoning"], required=True)
    parser.add_argument("--tasks-root", type=Path, required=True)
    parser.add_argument("--tasks", type=Path)
    parser.add_argument("--images", type=Path)
    parser.add_argument("--host-fallback", type=Path)
    parser.add_argument("--terminal-vm", type=Path, help="QEMU and kernel bundle for separate verifiers")
    parser.add_argument("--encoder", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--turns", type=int, default=35)
    parser.add_argument("--seconds", type=int, default=160)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--seed", type=int, default=41025)
    parser.add_argument("--max-tasks", type=int)
    args = parser.parse_args()
    if args.suite != "reasoning" and (not args.tasks or not args.images):
        parser.error("--tasks and --images are required for workspace suites")
    if min(args.workers, args.turns, args.seconds, args.repeats, TURN_CAP) < 1:
        parser.error("budgets and repetitions must be positive")
    args.out.mkdir(parents=True, exist_ok=False)
    encoder = load_encoder(args.encoder)
    items = select_tasks(args)
    fallbacks = json.loads(args.host_fallback.read_text()) if args.host_fallback else {}
    files = ("run_standard.py", "direct_agent.py", "unified_branch.py", "tool_arguments.py",
             "prefix_protocol.py", "swe_environment.py", "swe_agent.py", "terminal_vm.py")
    hashes = {name: sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in files}
    hashes["inference.py"] = sha256(Path(__file__).resolve().parents[1].joinpath("inference.py").read_bytes()).hexdigest()
    config = vars(args) | {"tasks": [t[0] for t in items], "modes": MODES, "turn_max_tokens": TURN_CAP,
                          "workspace_tools": "structured",
                          "source_sha256": hashes, "encoder_sha256": sha256(args.encoder.read_bytes()).hexdigest()}
    (args.out / "config.json").write_text(json.dumps(config, default=str, indent=2))

    def environment_options(task_id):
        base = args.images / task_id
        if args.suite == "terminal":
            verifier = args.images / f"{task_id}-verifier"
            if (base / "image.ref").exists() and (verifier / "image.ref").exists():
                return base, {"terminal": True}
            return base, None
        if (base / "image.ref").exists():
            return base, {}
        alternate = fallbacks.get(task_id)
        return base, {key: Path(value) for key, value in alternate.items()} if alternate else None

    environments = {task_id: environment_options(task_id) for task_id, _, _ in items} if args.images else {}

    def terminal_grade(task, working, base):
        verifier = base.with_name(f"{base.name}-verifier")
        return verify_terminal(task, working, verifier, virtual_machine=args.terminal_vm)

    def qualify(item):
        task_id, task, _ = item
        base, alternate = environments[task_id]
        if alternate is None:
            return {"task": task_id, "qualified": False, "error": "environment unavailable"}
        base.parent.mkdir(parents=True, exist_ok=True)
        try:
            with sandbox(base, **alternate) as empty:
                negative = (terminal_grade(task, empty, base)
                            if args.suite == "terminal" else empty.grade(task, ""))
            if not negative.get("valid") or negative.get("success"):
                return dict(task=task_id, qualified=False, empty=negative)
            with sandbox(base, **alternate) as oracle:
                if args.suite == "swe":
                    patch = (task / "solution" / "gold_patch.diff").read_text()
                    positive = oracle.grade(task, patch)
                else:
                    reference = oracle.run_argv(["bash", "/solution/solve.sh"], time_limit=600,
                                                solution=task / "solution")
                    positive = (terminal_grade(task, oracle, base)
                                if reference["code"] == 0 else dict(valid=False, reference=reference))
            qualified = bool(negative.get("valid") and not negative["success"] and positive.get("success"))
            return dict(task=task_id, qualified=qualified, empty=negative, oracle=positive,
                        environment=("terminal-verifier-vm" if args.terminal_vm else
                                     "official-recipes-rootless" if args.suite == "terminal" else
                                     "adapted-rootless" if alternate else "official-image-rootless"))
        except (OSError, ValueError, KeyError, SubprocessError) as exc:
            return dict(task=task_id, qualified=False, error=str(exc))

    if args.suite != "reasoning":
        # Gate every task without model output, then freeze task inclusion before inference.
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            preflight = list(executor.map(qualify, items))
        accepted = {p["task"] for p in preflight if p["qualified"]}
        items = [item for item in items if item[0] in accepted][:args.max_tasks]
        write_trace(args.out / "qualification.json.gz", preflight)
        print("qualified", len(items), "of", len(preflight), flush=True)

    def evaluate(item, repeat, mode):
        task_id, task, kind = item
        trace_name = f"{task_id}.{repeat}.{mode}.json.gz"
        if kind:
            category, index = kind
            example = json.loads(task.read_text())["examples"][index]
            instruction = example["input"]
            agent = run(instruction, SimpleNamespace(cwd="/app"), mode, encoder, turns=args.turns,
                        seconds=args.seconds, toolbox=lambda _: ([], None), system_prompt=SYSTEM)
            grade = grade_reasoning(answer_text(agent), example["target"], category)
            elapsed, patch = 0, ""
        else:
            instruction = (task / "instruction.md").read_bytes().decode("utf-8")
            base, alternate = environments[task_id]
            with sandbox(base, **alternate) as working:
                agent = run(instruction, working, mode, encoder, turns=args.turns, seconds=args.seconds,
                            system_prompt=WORKSPACE_SYSTEM)
                start = perf_counter()
                if args.suite == "terminal":
                    patch = ""
                    grade = terminal_grade(task, working, base)
                else:
                    capture = working.snapshot()
                    patch = capture["stdout"]
                    if capture["code"] == 0:
                        with sandbox(base, **alternate) as verifier:
                            grade = verifier.grade(task, patch)
                    else:
                        grade = {"valid": False, "capture": capture}
                elapsed = perf_counter() - start
        row = dict(task=task_id, repeat=repeat, mode=mode, trace=trace_name, end=agent["end"],
                   agent_seconds=agent["seconds"], verifier_seconds=elapsed, valid=grade["valid"],
                   success=bool(grade.get("success")), prompt_sha256=sha256(instruction.encode()).hexdigest())
        first = agent["requests"][0] if agent["requests"] else None
        if first:
            # Fresh rounds use the same original user turn in every mode.
            assert first["request"]["messages"][1]["content"] == instruction
            assert not any("strict" in tool["function"]
                           for req in agent["requests"] for tool in req["request"].get("tools", []))
        write_trace(args.out / trace_name, row | {"agent": agent, "verifier": grade, "patch": patch})
        return row

    schedules = []
    rng = random.Random(args.seed)
    for repeat in range(args.repeats):
        block = list(items)
        rng.shuffle(block)
        for item in block:
            modes = list(MODES)
            rng.shuffle(modes)
            schedules.append((item, repeat, modes))
    (args.out / "schedule.json").write_text(json.dumps(schedules, default=str, indent=2))
    def block(job):
        item, repeat, modes = job
        for mode in modes:
            try:
                yield evaluate(item, repeat, mode)
            except (OSError, ValueError, KeyError, SubprocessError) as exc:
                yield {"task": item[0], "repeat": repeat, "mode": mode, "valid": False,
                       "success": False, "error": str(exc)}
    def trace_block(job):
        return list(block(job))
    with (args.out / "trials.jsonl").open("x") as stream, ThreadPoolExecutor(max_workers=args.workers) as executor:
        for future in as_completed([executor.submit(trace_block, job) for job in schedules]):
            for row in future.result():
                stream.write(json.dumps(row) + "\n")
                stream.flush()
                print(row, flush=True)


if __name__ == "__main__":
    main()
