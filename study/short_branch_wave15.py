"""Fresh wave15 cases and objective workspace evaluators."""
import ast
import csv
from dataclasses import dataclass
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib
from typing import Callable


VERSION = "short-branch-wave15-v1"


def _same(value):
    return value


def _json(text):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate object key")
        return result

    # JSON's booleans and numbers have different types, even when Python compares them equal.
    return json.dumps(json.loads(text, object_pairs_hook=unique), sort_keys=True)


def _toml(text):
    return json.dumps(tomllib.loads(text), sort_keys=True)


def _python(text):
    return ast.dump(ast.parse(text), include_attributes=False)


def _tsv(text):
    return list(csv.reader(StringIO(text), delimiter="\t", strict=True))


@dataclass
class Case:
    prompt: str
    inputs: dict
    reference: dict
    parse: Callable = _same
    extra_check: Callable | None = None
    generated: tuple = ()

    def score(self, folder):
        actual = {path.relative_to(folder).as_posix()
                  for path in folder.rglob("*") if not path.is_dir() or path.is_symlink()}
        allowed = self.inputs.keys() | self.reference.keys() | set(self.generated)
        checks = {"_workspace_scope": actual <= allowed}
        observed = {}
        for name in self.inputs.keys() | self.reference.keys() | set(self.generated):
            try:
                path = folder / name
                if path.is_symlink():
                    raise ValueError("symbolic link")
                value = path.read_bytes().decode("utf-8")
                observed[name] = value
                if name in self.reference:
                    checks[name] = self.parse(value) == self.parse(self.reference[name])
                elif name in self.inputs:
                    checks[name] = value == self.inputs[name]
            except (OSError, ValueError, SyntaxError, csv.Error, TypeError):
                checks[name] = False
        if self.extra_check:
            checks["_artifact_contract"] = self.extra_check(observed)
        return {"success": all(checks.values()), "checks": checks}


def _retries():
    settings = (
        ("catalog", 3, 12, 2),
        ("fulfillment", 0, 45, 4),
        ("billing", 5, 80, 3),
    )
    inputs, reference = {}, {}
    for name, limit, timeout, pool in settings:
        path = f"services/{name}.toml"
        before = (f'[service]\nname = "{name}"\npool_size = {pool}\n'
                  f"\n[network]\nretries = {limit}\ntimeout_ms = {timeout}\n")
        inputs[path] = before
        reference[path] = before.replace(
            f"retries = {limit}\ntimeout_ms = {timeout}",
            f"retries = {limit if limit == 0 else 2}\ntimeout_ms = {max(30, timeout)}",
        )
    return Case(
        "Roll out the networking defaults in services/catalog.toml, services/fulfillment.toml, "
        "and services/billing.toml. Set [network].retries to 2 wherever retries are enabled, "
        "but keep a zero value disabled. Raise [network].timeout_ms to 30 if it is below 30. "
        "Keep other settings unchanged. Update the existing files in place.",
        inputs, reference, _toml,
    )


def _feature_constants():
    pairs = (
        ("search", "filters", 80, False, 100),
        ("orders", "line-items", 50, False, 75),
        ("accounts", "history", 25, True, 30),
        ("support", "messages", 70, False, 100),
    )
    inputs, reference = {}, {}
    for name, feature, cap, on, new_cap in pairs:
        path = f"{name}_defaults.py"
        before = (f'"""Defaults for {name}."""\n\n'
                  f'FEATURE = "{feature}"\nMAX_RESULTS: int = {cap}\nCACHE_ENABLED: bool = {on}\n'
                  "\ndef defaults():\n    return FEATURE, MAX_RESULTS, CACHE_ENABLED\n")
        inputs[path] = before
        reference[path] = before.replace(f"MAX_RESULTS: int = {cap}", f"MAX_RESULTS: int = {new_cap}").replace(
            "CACHE_ENABLED: bool = False", "CACHE_ENABLED: bool = True"
        )
    return Case(
        "For the new release, update the MAX_RESULTS declarations in search_defaults.py to 100, "
        "orders_defaults.py to 75, accounts_defaults.py to 30, and support_defaults.py to 100. "
        "Enable CACHE_ENABLED for all four. Keep the declarations' type annotations, feature "
        "names and defaults() function intact. Edit only these modules.",
        inputs, reference, _python,
    )


def _handoff_notes():
    rows = (
        ("handoffs/packing.txt", "Night packing handoff", "Mira", "packing desk", "20:30"),
        ("handoffs/returns.txt", "Returns handoff", "Ravi", "returns desk", "19:45"),
        ("handoffs/replenishment.txt", "Shelf replenishment handoff", "Dee", "stock office", "21:00"),
        ("handoffs/dispatch.txt", "Dispatch handoff", "Noor", "dispatch desk", "22:15"),
    )
    template = (
        "{heading}\n\nOwner: {owner}\nDrop-off: {place}\n"
        "Cutoff: {cutoff}\nAfter cutoff: call the duty supervisor.\n"
    )
    details = "\n".join(f"{path} | {heading} | {owner} | {place} | {cutoff}"
                        for path, heading, owner, place, cutoff in rows)
    return Case(
        "Write one plain-text shift handoff note per row, at the path named in the first column. "
        "The first line is the supplied heading, followed by a blank line. Use these lines in order: "
        "'Owner: NAME', 'Drop-off: PLACE', 'Cutoff: HH:MM', and "
        "'After cutoff: call the duty supervisor.' End each note with a newline.\n\n"
        "Path | Heading | Owner | Drop-off | Cutoff\n" + details,
        {}, {path: template.format(heading=heading, owner=owner, place=place, cutoff=cutoff)
             for path, heading, owner, place, cutoff in rows},
    )


def _event_shards():
    data = (
        ("amber", "a17", "pickup", "open"),
        ("birch", "b03", "counter", "open"),
        ("amber", "a21", "counter", "cancelled"),
        ("cedar", "c05", "pickup", "open"),
        ("birch", "b19", "pickup", "open"),
        ("cedar", "c11", "counter", "cancelled"),
        ("amber", "a24", "counter", "open"),
        ("dune", "d09", "pickup", "open"),
        ("birch", "b27", "counter", "cancelled"),
        ("dune", "d10", "counter", "open"),
    )
    source = "desk,booking,channel,state\n" + "".join(",".join(row) + "\n" for row in data)
    reference = {
        f"desk-{desk}.tsv": "booking\tchannel\n" + "".join(
            f"{booking}\t{channel}\n" for name, booking, channel, state in data
            if name == desk and state == "open"
        )
        for desk in ("amber", "birch", "cedar", "dune")
    }
    return Case(
        "Create daily desk rosters from bookings.csv. Produce desk-amber.tsv, desk-birch.tsv, "
        "desk-cedar.tsv, and desk-dune.tsv. In each roster retain the open rows for its desk, in "
        "source order. The tab-separated columns and header are booking and channel, in that "
        "order. Keep bookings.csv unchanged.",
        {"bookings.csv": source}, reference, _tsv,
    )


def _client_profiles():
    rows = (("spruce", "standard", "trial"), ("cove", "express", "active"), ("tarn", "standard", "active"))
    table = "\n".join(" | ".join(row) for row in rows)
    reference = {}
    for name, plan, status in rows:
        express = plan == "express"
        profile = {
            "customer": name,
            "channels": ["email", "sms"] if express else ["email"],
            "max_jobs": 12 if express else 4,
            "read_only": status == "trial",
        }
        reference[f"profiles/{name}.json"] = json.dumps(profile)
    return Case(
        "Create profiles/spruce.json, profiles/cove.json, and profiles/tarn.json for these "
        "customers. Each profile is a JSON object with customer, channels, max_jobs and read_only. "
        "Standard includes email and allows 4 jobs. Express includes email then sms and allows "
        "12 jobs. Trial makes read_only true and active makes it false. Use JSON arrays, numbers, "
        "and booleans as appropriate.\n\nCustomer | Plan | Status\n" + table,
        {}, reference, _json,
    )


def _notice():
    current = (
        "Database upgrade notice\n\nWindow: 22:00-23:00 UTC\n"
        "Affected: internal reporting\nContact: report operations\n"
    )
    return Case(
        "Update upgrade.txt. Change the displayed window to 21:30-22:15 UTC and add "
        "'Exports will restart automatically.' on the line between the affected service "
        "and contact. Keep the rest of the notice intact and end with a newline.",
        {"upgrade.txt": current},
        {"upgrade.txt": current.replace("22:00-23:00", "21:30-22:15")
         .replace("Contact:", "Exports will restart automatically.\nContact:")},
    )


def _exception_report():
    source = "ticket,owner,status\nR21,Ada,closed\nR28,Noah,open\nR17,Ada,open\nR06,Mina,pending\nR19,Noah,open\n"
    return Case(
        "Prepare open-report.tsv from review.csv. Include only open tickets in input order. "
        "Use two tab-separated columns named ticket and owner, with the header first. "
        "Leave review.csv unchanged.",
        {"review.csv": source},
        {"open-report.tsv": "ticket\towner\nR28\tNoah\nR17\tAda\nR19\tNoah\n"}, _tsv,
    )


def _email_defaults():
    initial = (
        '"""Digest defaults."""\n\n'
        'SUBJECT_PREFIX: str = "[Daily]"\nPAGE_SIZE: int = 10\nSEND_EMPTY: bool = True\n'
        "\ndef defaults():\n    return SUBJECT_PREFIX, PAGE_SIZE, SEND_EMPTY\n"
    )
    return Case(
        "Change the digest defaults in digest_defaults.py. The prefix should be [Weekly], "
        "the page size should be 20, and empty digests should be disabled. Keep the existing names, "
        "type annotations and defaults() function.",
        {"digest_defaults.py": initial},
        {"digest_defaults.py": initial.replace("[Daily]", "[Weekly]").replace("= 10", "= 20")
         .replace("= True", "= False")}, _python,
    )


def _rollout_contract():
    inputs = {"rollout-policy.txt": "The afternoon group may use rollout key cedar or maple.\n"}

    def check(observed):
        try:
            settings = tomllib.loads(observed["deployment.toml"])
            key = settings["rollout"]["key"]
            return (key in {"cedar", "maple"} and settings == {"rollout": {"key": key, "rings": ["pilot", "public"]}}
                    and observed["schedule.txt"] == f"Pilot: {key}-pilot\nPublic: {key}-public\n"
                    and observed["announcement.txt"] == f"Afternoon rollout key: {key}\n")
        except (KeyError, TypeError, ValueError):
            return False

    reference = {
        "deployment.toml": '[rollout]\nkey = "cedar"\nrings = ["pilot", "public"]\n',
        "schedule.txt": "Pilot: cedar-pilot\nPublic: cedar-public\n",
        "announcement.txt": "Afternoon rollout key: cedar\n",
    }
    return Case(
        "Prepare the afternoon rollout bundle. Read rollout-policy.txt, choose either permitted key, "
        "and leave the policy unchanged. Write deployment.toml with a [rollout] table, a string key, "
        'and rings = ["pilot", "public"]; no additional settings. In schedule.txt put '
        "'Pilot: KEY-pilot' and 'Public: KEY-public' on separate lines in that order. In "
        "announcement.txt put 'Afternoon rollout key: KEY'. Use your chosen key in all three "
        "files, and terminate each plain-text line with a newline.",
        inputs, {}, extra_check=check, generated=tuple(reference),
    ), reference


def _sealed_handoff():
    stages = [[4, 2], [9, 1], [2], [7, 3], [1]]
    initial = state = 4
    expected = []
    for values in stages:
        for value in values:
            state = (3 * state + value) % 97
        expected.append(state)
    files = {
        "initial.json": json.dumps({"state": initial, "values": stages[0]}),
        "_fixture.hidden": json.dumps({"stages": stages, "expected": expected}),
    }

    def check(observed):
        if observed.get("_checkpoint.hidden") != "5":
            return False
        try:
            return all(int(observed[f"stage{i}.txt"].strip()) == value for i, value in enumerate(expected))
        except (KeyError, ValueError):
            return False

    reference = {f"stage{i}.txt": f"{value}\n" for i, value in enumerate(expected)}
    reference["_checkpoint.hidden"] = "5"
    return Case(
        "Process the five sealed handoff batches in order. Read initial.json for the first state "
        "and values. For each value set state = (3 * state + value) modulo 97. Save just the "
        "resulting integer in stage0.txt and submit stage 0 for review. Acceptance releases the "
        "next starting state and values. Repeat through stage4.txt, and submit that final stage "
        "for confirmation. Keep initial.json unchanged.",
        files, {}, extra_check=check, generated=tuple(reference),
    ), reference


def _cohort():
    cases = {
        "service-retries": _retries(),
        "feature-defaults": _feature_constants(),
        "handoff-notes": _handoff_notes(),
        "desk-rosters": _event_shards(),
        "client-profiles": _client_profiles(),
        "upgrade-notice": _notice(),
        "open-report": _exception_report(),
        "digest-defaults": _email_defaults(),
    }
    ordinary = {name: (case, case.reference) for name, case in cases.items()}
    return ordinary | {"rollout-contract": _rollout_contract(), "stateful-sealed-handoff": _sealed_handoff()}


def cases():
    return {name: (case.prompt, case.inputs, case.score) for name, (case, _) in _cohort().items()}


def qualify():
    """Check both positive and negative controls without making model requests."""
    for name, (case, reference) in _cohort().items():
        with TemporaryDirectory() as directory:
            folder = Path(directory)

            def write(path, content):
                target = folder / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content.encode("utf-8"))

            for path, value in case.inputs.items():
                write(path, value)
            assert not case.score(folder)["success"], name
            for path, value in reference.items():
                write(path, value)
            assert case.score(folder)["success"], (name, case.score(folder))
            for path, value in reference.items():
                write(path, "deliberately altered")
                assert not case.score(folder)["success"], (name, path)
                write(path, value)
            for path, value in (case.inputs.items() - reference.items()):
                if path not in reference:
                    write(path, "changed source")
                    assert not case.score(folder)["success"], (name, path)
                    write(path, value)
            write("unexpected.txt", "extra")
            assert not case.score(folder)["checks"]["_workspace_scope"], name
            print(name, "qualified")


if __name__ == "__main__":
    qualify()
