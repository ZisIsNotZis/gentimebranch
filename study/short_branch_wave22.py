"""Fresh sealed Wave 22 file-generation cases with local objective evaluators."""
import ast
from base64 import b64decode
import gzip
import csv
from dataclasses import dataclass
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib
from typing import Callable

VERSION = "short-branch-wave22-v1"
EVALUATOR = "short-branch-wave22-evaluator-v2"


def _same(value):
    return value


def _json(text):
    def unique(pairs):
        out = dict(pairs)
        if len(out) != len(pairs):
            raise ValueError("duplicate key")
        return out
    return json.dumps(json.loads(text, object_pairs_hook=unique), sort_keys=True)


def _python(text):
    return ast.dump(ast.parse(text), include_attributes=False)


def _toml(text):
    return json.dumps(tomllib.loads(text), sort_keys=True)


def _csv(text):
    return list(csv.reader(StringIO(text), strict=True))


@dataclass
class Case:
    prompt: str
    inputs: dict
    reference: dict
    parse: Callable = _same
    extra_check: Callable | None = None
    generated: tuple = ()

    def score(self, folder):
        actual = {p.relative_to(folder).as_posix() for p in folder.rglob("*")
                  if not p.is_dir() or p.is_symlink()}
        allowed = self.inputs.keys() | self.reference.keys() | set(self.generated)
        checks = {"_workspace_scope": actual <= allowed}
        observed = {}
        for name in self.inputs.keys() | self.reference.keys() | set(self.generated):
            try:
                path = folder / name
                if path.is_symlink():
                    raise ValueError("symlink")
                value = path.read_bytes().decode("utf-8")
                observed[name] = value
                if name in self.reference and name not in self.generated:
                    checks[name] = self.parse(value) == self.parse(self.reference[name])
                elif name in self.inputs:
                    checks[name] = value == self.inputs[name]
            except (OSError, ValueError, SyntaxError, csv.Error, TypeError):
                checks[name] = False
        if self.extra_check:
            checks["_artifact_contract"] = self.extra_check(observed)
        return {"success": all(checks.values()), "checks": checks}


def _copy_edit():
    inputs = {
        "config/runtime.toml": '[runtime]\nname = "orchid"\nworkers = 3\n\n[logging]\nlevel = "info"\n',
        "src/limits.py": '"""Queue limits."""\n\nDEFAULT_QUEUE: int = 16\nBURST_QUEUE: int = 24\n\ndef limits():\n    return DEFAULT_QUEUE, BURST_QUEUE\n',
    }
    ref = {
        "config/runtime.toml": '[runtime]\nname = "orchid"\nworkers = 5\n\n[logging]\nlevel = "info"\n',
        "src/limits.py": inputs["src/limits.py"].replace("DEFAULT_QUEUE: int = 16", "DEFAULT_QUEUE: int = 20").replace("BURST_QUEUE: int = 24", "BURST_QUEUE: int = 32"),
    }
    return Case("Update the existing runtime configuration to use 5 workers. In src/limits.py, set DEFAULT_QUEUE to 20 and BURST_QUEUE to 32. Preserve every other setting, declaration, and function; edit these files in place.", inputs, ref)


def _independent_packets():
    rows = (("north", "N-14", "ready", "4"), ("south", "S-03", "hold", "2"),
            ("north", "N-21", "ready", "1"), ("west", "W-08", "ready", "3"),
            ("south", "S-17", "ready", "5"), ("west", "W-11", "hold", "6"))
    src = "zone,parcel,status,boxes\n" + "".join(",".join(r) + "\n" for r in rows)
    refs = {}
    for zone in ("north", "south", "west"):
        selected = [r for r in rows if r[0] == zone and r[2] == "ready"]
        refs[f"out/{zone}.csv"] = "parcel,boxes\n" + "".join(f"{r[1]},{r[3]}\n" for r in selected)
    return Case("Read parcels.csv and create out/north.csv, out/south.csv, and out/west.csv. Each output has the header parcel,boxes and contains only ready parcels for that zone in source order. Keep parcels.csv unchanged.", {"parcels.csv": src}, refs, _csv)


def _single_note():
    before = "Workshop schedule\n\nRoom: Cedar 2\nStart: 09:00\nBring: notebook\n"
    after = "Workshop schedule\n\nRoom: Cedar 2\nStart: 09:30\nBring: notebook\nEnd: 11:00\n"
    return Case("Edit schedule.txt: change the start time to 09:30 and add End: 11:00 after the Bring line. Preserve all other text and the final newline.", {"schedule.txt": before}, {"schedule.txt": after})


def _shared_choice():
    policy = "The launch region must be either larch or willow.\n"
    ref = {
        "launch.toml": '[launch]\nregion = "larch"\nchannels = ["canary", "stable"]\n',
        "status.txt": "Region: larch\nCanary: larch-canary\nStable: larch-stable\n",
        "brief.md": "Launch region larch is approved for canary and stable.\n",
    }
    def check(obs):
        try:
            config = obs["launch.toml"]
            launch = tomllib.loads(config)
            region = launch["launch"]["region"]
            if not config.endswith("\n") or launch != {"launch": {"region": region, "channels": ["canary", "stable"]}}:
                return False
            return region in {"larch", "willow"} and obs["status.txt"] == f"Region: {region}\nCanary: {region}-canary\nStable: {region}-stable\n" and obs["brief.md"] == f"Launch region {region} is approved for canary and stable.\n"
        except (KeyError, TypeError, ValueError):
            return False
    return Case("Read launch-policy.txt and select either permitted region. Write launch.toml with a [launch] table containing your chosen region and channels = [\"canary\", \"stable\"]. In status.txt include Region: REGION, Canary: REGION-canary, Stable: REGION-stable, each on its own line. In brief.md write: Launch region REGION is approved for canary and stable. End each file with a newline. Keep the policy unchanged.", {"launch-policy.txt": policy}, ref, extra_check=check, generated=tuple(ref))


def _derived_manifest():
    source = '{"batch":"K7","items":[{"sku":"fern","qty":2},{"sku":"reed","qty":5},{"sku":"fern","qty":1}]}\n'
    ref = {
        "manifest.json": '{"batch":"K7","line_count":3,"total_units":8}\n',
        "labels.txt": "K7 fern x2\nK7 reed x5\nK7 fern x1\n",
    }
    def check(obs):
        try:
            data = _json(obs["manifest.json"])
            labels = obs["labels.txt"].splitlines()
            items = json.loads(source)["items"]
            return data == json.dumps({"batch": "K7", "line_count": len(items), "total_units": sum(x["qty"] for x in items)}, sort_keys=True) and labels == [f"K7 {x['sku']} x{x['qty']}" for x in items]
        except (ValueError, KeyError, TypeError):
            return False
    return Case("From shipment.json, create manifest.json with batch, line_count (number of item rows), and total_units (sum of qty). Also create labels.txt with one line per input item in input order, formatted BATCH SKU xQTY. Keep shipment.json unchanged and terminate labels.txt with a newline.", {"shipment.json": source}, ref, extra_check=check, generated=("manifest.json",))


def _code_module():
    before = '"""Retry schedule helpers."""\n\nBASE_DELAY: int = 4\nMAX_ATTEMPTS: int = 3\n\ndef delays():\n    return [BASE_DELAY * n for n in range(MAX_ATTEMPTS)]\n'
    after = before.replace("BASE_DELAY: int = 4", "BASE_DELAY: int = 6").replace("MAX_ATTEMPTS: int = 3", "MAX_ATTEMPTS: int = 5")
    return Case("In retry_policy.py, set BASE_DELAY to 6 and MAX_ATTEMPTS to 5. Keep the type annotations, docstring, and delays() implementation intact.", {"retry_policy.py": before}, {"retry_policy.py": after}, _python)


def _config_bundle():
    inputs = {"env/dev.toml": '[service]\nname = "ledger"\nport = 8100\n\n[cache]\nenabled = false\n',
              "env/prod.toml": '[service]\nname = "ledger"\nport = 8200\n\n[cache]\nenabled = false\n'}
    refs = {"env/dev.toml": inputs["env/dev.toml"].replace("enabled = false", "enabled = true"),
            "env/prod.toml": inputs["env/prod.toml"].replace("enabled = false", "enabled = true")}
    return Case("Enable [cache].enabled in both env/dev.toml and env/prod.toml. Preserve each service name, port, and all other content. Update the existing files in place.", inputs, refs)


def _generated_code_and_doc():
    ref = {"src/constants.py": '"""Generated service constants."""\n\nSERVICE = "harbor"\n\nTIMEOUT_SECONDS = 18\n\nRETRYABLE = ("busy", "reset")\n',
           "README.txt": "Service harbor\nTimeout: 18 seconds\nRetryable errors: busy, reset\n"}
    def check(obs):
        source = obs.get("src/constants.py", "")
        try:
            module = ast.parse(source)
        except SyntaxError:
            return False
        if not ast.get_docstring(module) or not source.endswith("\n"):
            return False
        assignments = ref["src/constants.py"].partition("\n\n")[2]
        actual = source.splitlines()
        positions = [actual.index(line) if line in actual else -1 for line in assignments.splitlines() if line]
        if -1 in positions or positions != sorted(positions):
            return False
        if any(not any(not line.strip() for line in actual[a + 1:b]) for a, b in zip(positions, positions[1:])):
            return False
        return (ast.dump(ast.Module(body=module.body[1:], type_ignores=[])) == ast.dump(ast.parse(assignments))
                and obs.get("README.txt") == ref["README.txt"])
    return Case("Create src/constants.py and README.txt for a service named harbor. The Python file must contain the supplied service name, timeout 18, and retryable errors busy and reset as a tuple, using the exact lines shown by this specification: SERVICE = \"harbor\", TIMEOUT_SECONDS = 18, RETRYABLE = (\"busy\", \"reset\"). Put a short module docstring, blank lines between the assignments, and a final newline. README.txt must have these three lines: Service harbor; Timeout: 18 seconds; Retryable errors: busy, reset. End it with a newline.", {}, ref, extra_check=check, generated=("src/constants.py",))


def _cohort():
    return {
        "multi-file-edit": _copy_edit(),
        "independent-file-generation": _independent_packets(),
        "single-file-notice": _single_note(),
        "shared-region-decision": _shared_choice(),
        "source-derived-outputs": _derived_manifest(),
        "python-module-edit": _code_module(),
        "paired-config-edit": _config_bundle(),
        "new-code-and-document": _generated_code_and_doc(),
    }


def cases():
    return {name: (case.prompt, case.inputs, case.score) for name, case in _cohort().items()}


def qualify():
    """Exercise positive and negative evaluator controls locally; no model calls."""
    for name, case in _cohort().items():
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            def write(path, content):
                target = folder / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content.encode("utf-8"))
            for path, content in case.inputs.items():
                write(path, content)
            assert not case.score(folder)["success"], name
            for path, content in case.reference.items():
                write(path, content)
            assert case.score(folder)["success"], (name, case.score(folder))
            for path, content in case.reference.items():
                write(path, "deliberately altered\n")
                assert not case.score(folder)["success"], (name, path)
                write(path, content)
            for path, content in case.inputs.items():
                if path not in case.reference:
                    write(path, "changed source\n")
                    assert not case.score(folder)["success"], (name, path)
                    write(path, content)
            write("unexpected.txt", "extra\n")
            assert not case.score(folder)["checks"]["_workspace_scope"], name
            print(name, "qualified")


def regrade(run, fixtures=None, evaluator=EVALUATOR):
    fixtures = cases() if fixtures is None else fixtures
    records = {}
    for path in sorted(run.glob("*.json.gz")):
        with gzip.open(path, "rt") as stream:
            trial = json.load(stream)
        _, inputs, evaluate = fixtures[trial["task"]]
        restored = {name: text.encode() for name, text in (inputs | trial["outputs"]).items()}
        restored.update((name, b64decode(value)) for name, value in trial.get("binary_outputs", {}).items())
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            for name, value in restored.items():
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(value)
            grade = evaluate(root)
        if not trial["grade"]["checks"]["_workspace_scope"]:
            grade["checks"]["_workspace_scope"] = grade["success"] = False
        records[path.name] = {"original": trial["grade"], "reevaluated": grade}
    (run / "reevaluation-file-v2.json").write_text(
        json.dumps({"evaluator": evaluator, "traces": records}, indent=2) + "\n")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--regrade", type=Path)
    args = parser.parse_args()
    qualify()
    if args.regrade:
        regrade(args.regrade)
