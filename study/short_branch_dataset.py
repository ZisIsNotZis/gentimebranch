"""Short file deliverables, with disjoint fixture families in development and holdout."""
from configparser import ConfigParser, Error as ConfigError
import csv
from io import StringIO
import json


VERSION = "short-branches-v1"


def _fixture(prompt, inputs, expected, parse):
    def score(folder):
        checks = {}
        for path, target in expected.items():
            try:
                value = parse((folder / path).read_text(encoding="utf-8"))
            except (OSError, ValueError, ConfigError, csv.Error):
                checks[path] = False
            else:
                checks[path] = value == target
        unchanged = inputs.keys() - expected.keys()
        for path in sorted(unchanged):
            try:
                checks[path] = (folder / path).read_bytes() == inputs[path].encode()
            except OSError:
                checks[path] = False
        actual = {file.relative_to(folder).as_posix() for file in folder.rglob("*") if file.is_file()}
        checks["_workspace_scope"] = actual <= (inputs.keys() | expected.keys())
        return {"success": all(checks.values()), "checks": checks}

    return prompt, inputs, score


def _strict_json(text):
    def object_pairs(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate JSON key")
        return result

    return json.dumps(json.loads(text, object_pairs_hook=object_pairs), sort_keys=True)


def _dispatch(count):
    records = (
        ("alder", "A2", "Birch", 2, "priority"),
        ("beech", "B5", "Oak", 6, "normal"),
        ("cedar", "C7", "Fir", 3, "priority"),
        ("dogwood", "D8", "Elm", 4, "paused"),
        ("hemlock", "H9", "Ash", 1, "normal"),
        ("juniper", "J4", "Pine", 8, "paused"),
    )[:count]
    source = "site,code,depot,crates,state\n" + "".join(
        f"{site},{code},{depot},{crates},{state}\n" for site, code, depot, crates, state in records
    )
    expected = {}
    for site, code, depot, crates, state in records:
        data = {
            "site": site,
            "route": f"{depot.lower()}-{code.lower()}",
            "labels": crates * (2 if state == "priority" else 1),
            "dispatch": state != "paused",
        }
        expected[f"{site}.json"] = json.dumps(data, sort_keys=True)
    paths = ", ".join(expected)
    prompt = (
        "Prepare the warehouse dispatch cards from manifest.csv. "
        f"Create exactly these cards: {paths}. Keep the manifest unchanged. "
        "For each site the card is a JSON object with four fields: site (manifest site), "
        "route (depot and code joined with a hyphen and lowercased), "
        "labels (integer, two labels per crate for priority, one otherwise), "
        "and dispatch (boolean, false only for paused sites)."
    )
    return _fixture(prompt, {"manifest.csv": source}, expected, _strict_json)


def _service_settings():
    records = (("north", "blue", 8100, 3), ("south", "green", 8201, 2), ("west", "amber", 8704, 5))
    inputs = {}
    expected = {}
    for office, group, port, level in records:
        original = (
            f"# Office {office}\n[service]\ngroup = {group}\nport = {port}\n"
            f"tls = no\n[limits]\nretries = {level}\nbackoff = 2\n"
        )
        updated = original.replace("tls = no", "tls = yes").replace(f"retries = {level}", f"retries = {level + 1}")
        path = f"{office}.ini"
        inputs[path] = original
        expected[path] = _parse_ini(updated)
    prompt = (
        "Refresh the service settings in north.ini, south.ini, and west.ini. "
        "Enable TLS using the value yes and increase the current retries setting by one in each file. "
        "Keep every existing section, key, and other value. Do not add any files."
    )
    return _fixture(prompt, inputs, expected, _parse_ini)


def _parse_ini(text):
    parser = ConfigParser(interpolation=None)
    parser.read_string(text)
    return {"DEFAULT": dict(parser.defaults()), **{section: dict(parser[section]) for section in parser.sections()}}


def _memo():
    prompt = (
        "Update dock.txt for Wednesday operations. Replace the old dock name with Pier Nine, "
        "and change the closing time to 16:30. Keep the note title, opening time, "
        "and radio instructions exactly as written. Save the changes in dock.txt."
    )
    original = "Wednesday shift\nDock: Pier Six\nHours: 08:00–17:45\nRadio: monitor channel 4.\n"
    updated = original.replace("Pier Six", "Pier Nine").replace("17:45", "16:30")
    return _fixture(prompt, {"dock.txt": original}, {"dock.txt": updated.rstrip("\n")}, _plain_note)


def _plain_note(text):
    return text.rstrip("\n")


def _checklists():
    records = (
        ("lens", "soft cloth", "fingerprints", "L3"),
        ("tripod", "test locks", "loose feet", "T2"),
        ("meter", "fresh cell", "low charge", "M4"),
    )
    instructions = "Asset | first action | escalation trigger | shelf\n" + "\n".join(
        " | ".join(record) for record in records
    )
    expected = {
        f"{asset}.md": (
            f"# {asset.title()} inspection\n\n"
            f"- Begin: {action}\n- Escalate: {trigger}\n- Return: shelf {shelf}"
        )
        for asset, action, trigger, shelf in records
    }
    prompt = (
        "Produce three short inspection checklist cards as lens.md, tripod.md, and meter.md. "
        "Each card starts with a Markdown level-one heading in the form “Asset inspection” "
        "with the asset name capitalized. After a blank line use three bullets labeled "
        "“Begin:”, “Escalate:”, and “Return:”. Use the action and trigger as given in the "
        "table, and write the last value as “shelf CODE”. Keep the bullet order given.\n\n"
        + instructions
    )
    return _fixture(prompt, {}, expected, _plain_note)


def _allocation():
    records = (
        ("amber", "box", 5, 9),
        ("blue", "crate", 4, 4),
        ("copper", "pallet", 7, 12),
        ("gray", "crate", 0, 8),
        ("ivory", "box", 3, 0),
        ("violet", "pallet", 8, 13),
    )
    source = "team,container,available,requested\n" + "".join(
        f"{team},{container},{available},{requested}\n"
        for team, container, available, requested in records
    )
    expected = {}
    for team, container, available, requested in records:
        filled = min(available, requested)
        expected[f"{team}.csv"] = [
            ["container", "filled", "unfilled", "remaining"],
            [container, str(filled), str(requested - filled), str(available - filled)],
        ]
    prompt = (
        "Create one CSV allocation receipt for each team in requests.csv. Name each receipt "
        "after its team (amber.csv through violet.csv) and leave requests.csv unchanged. "
        "Each receipt has a header and exactly one data row with columns container, filled, "
        "unfilled, remaining in that order. Allocate as many requested containers as are available. "
        "Unfilled is the unmet request and remaining is the inventory after allocation. "
        "Use nonnegative integers for the three counts."
    )
    return _fixture(prompt, {"requests.csv": source}, expected, _parse_csv)


def _parse_csv(text):
    return list(csv.reader(StringIO(text), strict=True))


def cases(split):
    if split == "dev":
        return {
            "dispatch-1": _dispatch(1),
            "settings-3": _service_settings(),
            "dispatch-6": _dispatch(6),
        }
    if split == "holdout":
        return {"memo-1": _memo(), "checklists-3": _checklists(), "allocation-6": _allocation()}
    raise ValueError(f"unknown short-branch dataset split: {split}")
