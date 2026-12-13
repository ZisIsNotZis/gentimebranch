"""Independent Wave 24 file-generation holdout and local evaluator."""
import ast
import csv
from dataclasses import dataclass
from io import StringIO
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib
import xml.etree.ElementTree as ET

VERSION = "short-branch-wave24-v1"
EVALUATOR = "short-branch-wave24-evaluator-v2"


def _json(text):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate JSON key")
        return result
    return json.loads(text, object_pairs_hook=unique)


def _toml(text):
    return tomllib.loads(text)


def _csv(text):
    return list(csv.reader(StringIO(text), strict=True))


def _ast(text):
    return ast.parse(text)


@dataclass
class Case:
    prompt: str
    inputs: dict
    outputs: dict
    validators: dict
    contract: object = None
    variants: tuple = ()

    def score(self, folder):
        actual = {p.relative_to(folder).as_posix() for p in folder.rglob("*")
                  if not p.is_dir() or p.is_symlink()}
        allowed = self.inputs.keys() | self.outputs.keys()
        checks = {"_workspace_scope": actual <= allowed}
        seen = {}
        for name in allowed:
            try:
                path = folder / name
                if path.is_symlink():
                    raise ValueError("symbolic link")
                content = path.read_bytes().decode("utf-8")
                seen[name] = content
                if name in self.outputs:
                    checks[name] = bool(self.validators[name](content))
                else:
                    checks[name] = content == self.inputs[name]
            except (OSError, UnicodeError, ValueError, SyntaxError, csv.Error, TypeError, ET.ParseError):
                checks[name] = False
        if self.contract:
            try:
                checks["_artifact_contract"] = bool(self.contract(seen))
            except (KeyError, ValueError, TypeError, IndexError):
                checks["_artifact_contract"] = False
        return {"success": all(checks.values()), "checks": checks}


def _eq(expected):
    return lambda value: value == expected


def _semantic(parser, expected):
    return lambda value: parser(value) == expected


def _case_dispatch():
    src = """team,person,role,shift
""" + """cedar,Imani,lead,early
cedar,Jon,desk,late
birch,Luz,lead,late
birch,Cal,desk,early
"""
    output = {
        "handoff/cedar.md": """# Cedar desk handoff

Lead: Imani
Early coverage: Imani
Late coverage: Jon

Before leaving, reconcile the open parcel tray, record unresolved delivery questions in the shared log, and leave the desk key in the numbered lockbox. If a parcel has no matching entry, keep it aside and alert the shift lead before changing its status.
""",
        "handoff/birch.md": """# Birch desk handoff

Lead: Luz
Early coverage: Cal
Late coverage: Luz

Before leaving, reconcile the open parcel tray, record unresolved delivery questions in the shared log, and leave the desk key in the numbered lockbox. If a parcel has no matching entry, keep it aside and alert the shift lead before changing its status.
""",
    }
    def valid_team(team):
        def valid(text):
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            if not lines or not re.match(r"^#+\s", lines[0]) or not text.endswith("\n"):
                return False
            if not re.search(rf"\b{team}\b", lines[0], re.I):
                return False
            body = " ".join(lines[4:]).casefold()
            return all(re.search(term, body) for term in (
                r"reconcil", r"tray", r"unresolved", r"log|notes|write down|record",
                r"key", r"return|leave|put", r"unmatched|no match|can.t be matched|cannot be matched",
                r"hold|set .*aside|keep .*aside",
            ))
        return valid

    def contract(obs):
        for team, expected in {"cedar": ["Imani", "Imani", "Jon"], "birch": ["Luz", "Cal", "Luz"]}.items():
            lines = [line.strip().lstrip("-* ").strip() for line in obs[f"handoff/{team}.md"].splitlines()
                     if line.strip()]
            fields = [re.fullmatch(r"(Lead|Early(?: coverage)?|Late(?: coverage)?):\s*(.*)", line, re.I)
                      for line in lines[1:4]]
            if len(fields) != 3 or not all(fields):
                return False
            if [field[1].split()[0].casefold() for field in fields] != ["lead", "early", "late"]:
                return False
            if [field[2] for field in fields] != expected:
                return False
        return True
    return Case("Use shifts.csv to write handoff/cedar.md and handoff/birch.md. For each team, identify its lead and who covers early and late from the role and shift columns. Use a Markdown heading naming the desk, then the three labeled lines in that order. Add a short practical closeout paragraph covering tray reconciliation, logging unresolved questions, key return, and what to do with an unmatched parcel. Keep the source unchanged and end each note with a newline.\n\n" + src,
                {"shifts.csv": src}, output,
                {"handoff/cedar.md": valid_team("cedar"), "handoff/birch.md": valid_team("birch")}, contract)


def _catalog():
    src = '{"items":[{"sku":"moss","count":3,"price_cents":125},{"sku":"ash","count":2,"price_cents":450},{"sku":"moss","count":1,"price_cents":125}]}\n'
    summary = {"distinct_skus": 2, "line_count": 3, "total_cents": 1400}
    by_sku = [{"sku": "ash", "units": 2}, {"sku": "moss", "units": 4}]
    outputs = {"out/summary.json": json.dumps(summary, indent=2) + "\n",
               "out/by-sku.json": json.dumps(by_sku, indent=2) + "\n"}
    def contract(o):
        rows = _json(src)["items"]
        return _json(o["out/summary.json"]) == {"distinct_skus": len({r["sku"] for r in rows}), "line_count": len(rows), "total_cents": sum(r["count"] * r["price_cents"] for r in rows)} and _json(o["out/by-sku.json"]) == [{"sku": k, "units": sum(r["count"] for r in rows if r["sku"] == k)} for k in sorted({r["sku"] for r in rows})]
    variants = ({"out/summary.json": '{ "total_cents": 1400, "line_count": 3, "distinct_skus": 2 }\n',
                 "out/by-sku.json": '[ {"sku":"ash","units":2}, {"sku":"moss","units":4} ]'},)
    return Case("Read inventory.json. Create out/summary.json with distinct_skus, line_count, and total_cents, where each line contributes count times price_cents. Create out/by-sku.json as an array sorted by sku, with one object per SKU containing sku and summed units. Preserve inventory.json. JSON whitespace and object-key order may vary; values and array order must be correct.", {"inventory.json": src}, outputs,
                {k: _semantic(_json, _json(v)) for k, v in outputs.items()}, contract, variants)


def _configs():
    inputs = {"config/test.toml": '[app]\nname = "cairn"\nport = 7300\n\n[worker]\nthreads = 2\nqueue = "short"\n',
              "config/live.toml": '[app]\nname = "cairn"\nport = 7400\n\n[worker]\nthreads = 4\nqueue = "long"\n'}
    outputs = {p: v.replace('queue = "short"', 'queue = "standard"').replace('queue = "long"', 'queue = "standard"') for p, v in inputs.items()}
    expected = {p: _toml(v) for p, v in outputs.items()}
    variants = ({"config/test.toml": '[worker]\nqueue="standard"\nthreads=2\n[app]\nport=7300\nname="cairn"\n',
                 "config/live.toml": '[worker]\nqueue="standard"\nthreads=4\n[app]\nport=7400\nname="cairn"\n'},)
    return Case("In both config/test.toml and config/live.toml, change the worker queue to standard. Keep each app name, port, thread count, and all other settings intact. Update the existing TOML files in place. TOML key and table order may vary.", inputs, outputs,
                {p: _semantic(_toml, expected[p]) for p in outputs}, variants=variants)


def _module():
    before = '"""Window calculations."""\n\nBASE_MINUTES: int = 15\nMAX_WINDOWS: int = 4\n\ndef window_sizes():\n    return [BASE_MINUTES * i for i in range(1, MAX_WINDOWS + 1)]\n'
    expected = ast.parse(before.replace("BASE_MINUTES: int = 15", "BASE_MINUTES: int = 20").replace("MAX_WINDOWS: int = 4", "MAX_WINDOWS: int = 3"))
    output = ast.unparse(expected) + "\n"
    def equivalent(text):
        tree = _ast(text)
        return ast.dump(tree, include_attributes=False) == ast.dump(expected, include_attributes=False)
    variant = '"""Window calculations."""\nBASE_MINUTES:int=20\nMAX_WINDOWS:int=3\ndef window_sizes ( ) :\n return [ BASE_MINUTES*i for i in range (1,MAX_WINDOWS+1) ]\n'
    return Case("Edit windowing.py: set BASE_MINUTES to 20 and MAX_WINDOWS to 3. Preserve the docstring, annotations, function name, and calculation. Formatting may change; the Python syntax tree must express the same declarations and function.", {"windowing.py": before}, {"windowing.py": output}, {"windowing.py": equivalent}, variants=({"windowing.py": variant},))


def _singleton():
    before = "Visitor information\n\nDesk: South entrance\nHours: 08:00-16:00\nBring: photo ID\n"
    output = "Visitor information\n\nDesk: South entrance\nHours: 08:30-16:30\nBring: photo ID\nAfter hours: call building security.\n"
    def valid(text):
        return text.endswith("\n") and text.splitlines().count("After hours: call building security.") == 1 and (
            [line for line in text.splitlines() if line != "After hours: call building security."]
            == before.replace("08:00-16:00", "08:30-16:30").splitlines()
        ) and text.splitlines().index("After hours: call building security.") in (4, 5)
    return Case("Update visitors.txt with new hours 08:30-16:30 and add 'After hours: call building security.' on the next line. Preserve all other lines, their order, and the final newline.", {"visitors.txt": before}, {"visitors.txt": output}, {"visitors.txt": valid})


def _xml_feed():
    src = """<feed><entry id="p4"><title>Harbor walk</title><status>open</status><minutes>25</minutes></entry><entry id="p9"><title>Ridge loop</title><status>closed</status><minutes>40</minutes></entry><entry id="p2"><title>Garden path</title><status>open</status><minutes>15</minutes></entry></feed>\n"""
    output = """<?xml version='1.0' encoding='utf-8'?>
<walks><walk id="p4"><name>Harbor walk</name><duration>25</duration></walk><walk id="p2"><name>Garden path</name><duration>15</duration></walk></walks>
"""
    def parse(text):
        root = ET.fromstring(text)
        if root.tag != "walks" or any(e.tag != "walk" or [field.tag for field in e] != ["name", "duration"] for e in root):
            raise ValueError("invalid feed shape")
        return [(e.attrib.get("id"), e.findtext("name"), int(e.findtext("duration"))) for e in root]
    expected = [("p4", "Harbor walk", 25), ("p2", "Garden path", 15)]
    return Case("From walks.xml, create open-walks.xml with a root element named walks. Include only open entries in source order. Each child walk carries the original id attribute and has name and duration children populated from title and minutes. A declaration and indentation are optional. Keep walks.xml unchanged.", {"walks.xml": src}, {"open-walks.xml": output}, {"open-walks.xml": _semantic(parse, expected)}, variants=({"open-walks.xml": '<walks><walk id="p4"><name>Harbor walk</name><duration>25</duration></walk><walk id="p2"><name>Garden path</name><duration>15</duration></walk></walks>'},))


def _consistent_routes():
    src = """stop,route,minutes
Elm,green,7
Pier,blue,11
Museum,green,4
Depot,blue,6
"""
    out = {"routes/green.txt": "Green route\nElm — 7 min\nMuseum — 4 min\nTotal: 11 min\n",
           "routes/blue.txt": "Blue route\nPier — 11 min\nDepot — 6 min\nTotal: 17 min\n",
           "routes/index.json": '{"green":11,"blue":17}\n'}
    def contract(obs):
        rows = _csv(src)
        totals = {route: sum(int(r[2]) for r in rows[1:] if r[1] == route) for route in ("green", "blue")}
        return _json(obs["routes/index.json"]) == totals and all(f"Total: {totals[r]} min\n" in obs[f"routes/{r}.txt"] for r in totals)
    def note(route):
        def valid(text):
            lines = text.splitlines()
            stops = [f"{stop} — {minutes} min" for stop, which, minutes in _csv(src)[1:] if which == route]
            return bool(lines and re.search(rf"\b{route}\b", lines[0], re.I)
                        and lines[1:-1] == stops and text.endswith("\n"))
        return valid
    return Case("Use stops.csv to produce a text route sheet for each route under routes/green.txt and routes/blue.txt. List stops in input order as 'NAME — N min', with a heading and total minutes line. Also write routes/index.json mapping each route to its total. The totals in the sheets and JSON must agree with the source. Preserve stops.csv.", {"stops.csv": src}, out,
                {"routes/green.txt": note("green"), "routes/blue.txt": note("blue"), "routes/index.json": _semantic(_json, {"green": 11, "blue": 17})}, contract)


def _byte_edges():
    source = "key,value\r\nalpha,one\r\nbeta,two\r\n"
    output = "alpha=one\nbeta=two\n\n"
    return Case("Convert pairs.csv into pairs.env. Write each row as key=value in source order, with LF line endings and exactly one blank line after the final pair (the file therefore ends in two LF bytes). Keep pairs.csv byte-for-byte unchanged.", {"pairs.csv": source}, {"pairs.env": output}, {"pairs.env": _eq(output)})


def _cohort():
    return {"dispatch-notes": _case_dispatch(), "inventory-reports": _catalog(), "paired-configs": _configs(),
            "python-module": _module(), "single-notice": _singleton(), "xml-filter": _xml_feed(),
            "route-consistency": _consistent_routes(), "newline-edge": _byte_edges()}


def cases():
    return {name: (case.prompt, case.inputs, case.score) for name, case in _cohort().items()}


def qualify():
    """Check canonical and alternate positives, then per-artifact and scope negatives."""
    for name, case in _cohort().items():
        with TemporaryDirectory() as directory:
            root = Path(directory)
            def write(path, text):
                p = root / path
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(text.encode("utf-8"))
            def reset(outputs):
                for p in list(root.rglob("*")):
                    if p.is_file() or p.is_symlink():
                        p.unlink()
                for path, text in case.inputs.items():
                    write(path, text)
                for path, text in outputs.items():
                    write(path, text)
            reset({})
            assert not case.score(root)["success"], name
            reset(case.outputs)
            assert case.score(root)["success"], (name, case.score(root))
            for alternative in case.variants:
                reset(case.outputs | alternative)
                assert case.score(root)["success"], (name, "alternate", case.score(root))
            for path, text in case.outputs.items():
                reset(case.outputs)
                write(path, "MUTATED\n")
                assert not case.score(root)["success"], (name, path)
            reset(case.outputs)
            for path, text in case.inputs.items():
                write(path, "changed source\n")
                assert not case.score(root)["success"], (name, "source", path)
                write(path, text)
            write("unexpected.bin", "x")
            assert not case.score(root)["checks"]["_workspace_scope"], name
            print(name, "qualified")


if __name__ == "__main__":
    import argparse
    from short_branch_wave22 import regrade

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--regrade", type=Path)
    args = parser.parse_args()
    qualify()
    if args.regrade:
        regrade(args.regrade, cases(), EVALUATOR)
