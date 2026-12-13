"""Compare one batch and identical serial/concurrent jobs at a SWE checkpoint."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import random
from time import perf_counter

from direct_agent import FILE_TOOLS, workspace_tools
from inference import DeepSeek, InferenceError, completion, message
from swe_agent import resource_id
from swe_environment import sandbox
from tool_arguments import arguments, validate_tool


SCROLLBAR_FILES = (
    "qutebrowser/config/configdata.yml",
    "qutebrowser/config/configfiles.py",
    "qutebrowser/config/configinit.py",
)
SCROLLBAR_CONTRACT = (
    "Implement the three required source changes in the original issue. "
    "Declare overlay as a valid value and preserve the default. "
    "Map legacy False to overlay, preserving True to always. "
    "In the QtWebEngine argument path, enable OverlayScrollbar only for "
    "the overlay value, runtime Qt >= 5.11, and non-macOS, using the specified helpers."
)
ROUTE_FILES = (
    "lib/ansible/modules/network/f5/bigip_message_routing_route.py",
    "test/units/modules/network/f5/test_bigip_message_routing_route_local.py",
)
ROUTE_CONTRACT = (
    "Implement the public interface in the original issue using the surrounding F5 modules "
    "as examples. Deliver the module and focused offline tests. Tests rely on the published "
    "constructor inputs and behavior: module and API labels map to the same attributes, "
    "peer names preserve their partition, equivalent configuration is idempotent, "
    "and the result shows only provided or changed fields. Use mocked device operations "
    "if testing CRUD. Avoid assuming private implementation details in the tests."
)
ROUTE_TEST_CONTRACT = (
    "Write offline pytest tests for ansible.modules.network.f5.bigip_message_routing_route. "
    "The module is generated separately, and this test request has the fixed public contract. "
    "Import ModuleParameters, ApiParameters, and Difference from that module. "
    "Construct parameter objects as ModuleParameters(params=values) or ApiParameters(params=values). "
    "ModuleParameters exposes name, partition, description, src_address, dst_address, "
    "peer_selection_mode, and peers. Qualify relative peers as /<partition>/<name> and preserve "
    "already absolute peers. ApiParameters maps sourceAddress, destinationAddress and "
    "peerSelectionMode to the corresponding snake-case attributes. Difference(want, have) "
    "compares a field via compare(field), returning the desired value when it changes. "
    "Test the parameter and comparison contract with in-memory values. "
    "Submit one complete write call for " + ROUTE_FILES[1] + "."
)
CASES = {
    "instance_qutebrowser__qutebrowser-233cb1": {
        "checkpoint": "chat:10", "files": SCROLLBAR_FILES, "contract": SCROLLBAR_CONTRACT,
        "tool": "edits", "max_tokens": 3000, "seed": 233,
    },
    "instance_ansible__ansible-c1f2df": {
        "checkpoint": "chat:32", "files": ROUTE_FILES, "contract": ROUTE_CONTRACT,
        "tool": "write", "max_tokens": 10000, "seed": 251,
    },
}


def run(prefix, mode, case, task, images, options, *, leaf_prompt="full"):
    trace = []
    api = DeepSeek(trace)
    name = case["tool"]
    tool = next(t for t in FILE_TOOLS if t["function"]["name"] == name)
    files = case["files"]

    def generate(targets):
        action = "In this request, edit only: " + ", ".join(targets) + "."
        history = prefix + [message("user", action)]
        if leaf_prompt == "scoped" and targets == (ROUTE_FILES[1],):
            action = (
                f"Write only {ROUTE_FILES[1]} as one complete write call. "
                "The module is being implemented separately against the public contract above. "
                "Use that contract to write tests now without inspecting or implementing the module."
            )
            history = prefix + [message("user", action)]
        if leaf_prompt == "projected" and targets == (ROUTE_FILES[1],):
            history = [message("user", ROUTE_TEST_CONTRACT)]
        msg = completion(api.chat(",".join(targets), history,
                                  tools=[tool], max_tokens=case["max_tokens"]))
        records = {}
        for call in msg.get("tool_calls") or []:
            if call["function"]["name"] != name:
                raise ValueError("unexpected tool")
            args = validate_tool(tool, arguments(call))
            target = resource_id(args["file"], "/app")
            if target not in targets or target in records:
                raise ValueError(f"unexpected or duplicate edit: {target}")
            records[target] = args
        return records

    def attempt(targets):
        try:
            records = generate(targets)
            missing = set(targets) - records.keys()
            return records, f"missing targets: {sorted(missing)}" if missing else None
        except (InferenceError, KeyError, ValueError) as exc:
            return {}, str(exc)

    with sandbox(images / task.name, **options) as work:
        _, execute = workspace_tools(work)
        jobs = [(target,) for target in files]
        started = perf_counter()
        if mode == "batch":
            outputs = [attempt(files)]
        elif mode == "serial":
            outputs = list(map(attempt, jobs))
        else:
            with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
                outputs = list(pool.map(attempt, jobs))
        generation_seconds = perf_counter() - started
        errors = [error for _, error in outputs if error]
        receipts = {}
        for output, _ in outputs:
            for target, args in output.items():
                try:
                    receipts[target] = execute(name, args)
                except (OSError, ValueError) as exc:
                    errors.append(f"{target}: {exc}")
        snapshot = work.snapshot()
        local_tests = (json.loads(execute("test", {"paths": [files[1]]}))
                       if name == "write" and files[1] in receipts else None)
    return dict(error="\n".join(errors) or None, generation_seconds=generation_seconds,
                requests=trace, receipts=receipts, capture=snapshot, local_tests=local_tests)


def grade(trial, task, images, options):
    snapshot = trial.pop("capture")
    patch = snapshot["stdout"]
    with sandbox(images / task.name, **options) as verifier:
        score = verifier.grade(task, patch) if snapshot["code"] == 0 else {"valid": False}
    return trial | dict(success=score.get("success", False), valid=score.get("valid", False),
                        patch=patch, verifier=score)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--verify-workers", type=int, default=1)
    parser.add_argument("--leaf-prompt", choices=("full", "scoped", "projected"), default="full",
                        help="Try an alternative test context in the Ansible parallel arm")
    args = parser.parse_args()
    prior = json.loads((args.archive.parent / "config.json").read_text())
    with gzip.open(args.archive, "rt") as file:
        archive = json.load(file)
    case = next((case for key, case in CASES.items() if archive["task"].startswith(key)), None)
    if case is None or archive["mode"] != "normal":
        parser.error("expected a supported ordinary-mode archive")
    if args.leaf_prompt != "full" and case["files"] != ROUTE_FILES:
        parser.error("alternative leaf prompts require the Ansible archive")
    checkpoint = next(r for r in archive["agent"]["requests"] if r["label"] == case["checkpoint"])
    contract = (case["contract"] + " The only files in scope for this round are "
                + ", ".join(case["files"]) + f". Return one complete {case['tool']} call per requested file in this round.")
    prefix = checkpoint["request"]["messages"] + [message("user", contract)]
    fallbacks = json.loads(Path(prior["host_fallback"]).read_text())
    task = Path(prior["tasks_root"]) / archive["task"]
    options = {key: Path(value) for key, value in fallbacks.get(task.name, {}).items()}
    args.out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(case["seed"])
    images = Path(prior["images"])
    with (args.out / "trials.jsonl").open("x") as table:
        trials = []
        for repeat in range(args.repeats):
            modes = ["batch", "serial", "parallel"] if args.leaf_prompt == "full" else ["parallel"]
            rng.shuffle(modes)
            for mode in modes:
                trial = run(prefix, mode, case, task, images, options, leaf_prompt=args.leaf_prompt)
                trial.update(repeat=repeat, mode=mode, trace=f"{repeat}.{mode}.json.gz")
                trials.append(trial)
                print(mode, repeat, round(trial["generation_seconds"], 2), trial["error"], flush=True)
        with ThreadPoolExecutor(max_workers=args.verify_workers) as pool:
            for trial in pool.map(lambda trial: grade(trial, task, images, options), trials):
                row = {key: trial[key] for key in ("repeat", "mode", "trace", "generation_seconds",
                                                   "success", "valid", "error")}
                with gzip.open(args.out / row["trace"], "wt", encoding="utf-8") as file:
                    json.dump(trial, file, ensure_ascii=False)
                table.write(json.dumps(row) + "\n")
                table.flush()
                print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
