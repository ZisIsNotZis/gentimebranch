"""Sealed confirmation split for short file generation and editing."""
import xml.etree.ElementTree as ET


VERSION = "short-branch-confirm-v1"


def _fixture(prompt, inputs, expected, parse=None, relation=None):
    def score(folder):
        actual = {path.relative_to(folder).as_posix()
                  for path in folder.rglob("*") if path.is_file()}
        checks = {"_workspace_scope": actual <= (inputs.keys() | expected.keys())}
        observed = {}
        for name, wanted in (inputs | expected).items():
            try:
                value = (folder / name).read_bytes().decode("utf-8")
                if name in expected and parse is not None:
                    value = parse(value)
            except (OSError, ValueError, ET.ParseError):
                checks[name] = False
                continue
            observed[name] = value
            checks[name] = value == wanted
        if relation is not None:
            checks["_cross_file_contract"] = relation(observed)
        return {"success": all(checks.values()), "checks": checks}

    return prompt, inputs, score


def _xml_card(text):
    root = ET.fromstring(text)
    if root.tag != "reading" or set(root.attrib) != {"id"} or (root.text or "").strip():
        raise ValueError("invalid reading element")
    children = list(root)
    if [child.tag for child in children] != ["channel", "level", "alarm"]:
        raise ValueError("unexpected child elements")
    if any(child.attrib or len(child) or (child.tail or "").strip() for child in children):
        raise ValueError("unexpected nested data")
    return root.attrib["id"], *(child.text or "" for child in children)


def _instrument_cards():
    readings = (
        ("west", "wind", 74, 74),
        ("east", "rain", 63, 70),
        ("roof", "wind", 91, 88),
        ("lobby", "draft", 5, 12),
    )
    table = "id channel measured limit\n" + "".join(
        f"{site} {channel} {value} {limit}\n" for site, channel, value, limit in readings
    )
    expected = {
        f"{site}.xml": (site, channel, str(value), "yes" if value >= limit else "no")
        for site, channel, value, limit in readings
    }
    prompt = (
        "Make XML reading cards from instruments.txt, one file named by reading id with "
        "the .xml extension. Preserve instruments.txt. Each XML file contains a <reading> "
        "root with only the id attribute, then exactly three text-only elements in this "
        "order: <channel>, <level>, <alarm>. Copy the channel, put the measured "
        "integer in level, and use yes in alarm when measured is at least the limit, no otherwise."
    )
    return _fixture(prompt, {"instruments.txt": table}, expected, _xml_card)


def _catalog():
    records = (("NOLAN", "N", "8"), ("REED", "E", "12"), ("RIVERA", "N", "3"))
    source = "".join(f"{item} {aisle} {shelf}\n" for item, aisle, shelf in records)
    routes = {item.lower(): f"{aisle.lower()}-{int(shelf):02d}" for item, aisle, shelf in records}
    expected = {f"{key}.route": f"item={key}\nroute={route}\n"
                for key, route in routes.items()}
    expected["index.list"] = "".join(f"{routes[key]}={key}.route\n" for key in routes)

    def relation(observed):
        index = observed.get("index.list", "").splitlines()
        if len(index) != len(routes):
            return False
        for entry in index:
            code, delimiter, path = entry.partition("=")
            lines = observed.get(path, "").splitlines()
            if not delimiter or lines != [f"item={path.removesuffix('.route')}", f"route={code}"]:
                return False
        return True

    prompt = (
        "Build the route catalog from shelves.txt, which has one item, aisle letter, and "
        "shelf number per row. Keep shelves.txt unchanged. Lowercase each item and aisle. "
        "Form the route as aisle, hyphen, two-digit zero-padded shelf number. For each "
        "item write a file named lowercase item plus .route, with exactly two lines: "
        "item=lowercase-item and route=route. Also create index.list in input row order, "
        "one route=filename line for each detail. The route in the index must match the "
        "route in the corresponding detail file. End all four files with a newline."
    )
    return _fixture(prompt, {"shelves.txt": source}, expected, relation=relation)


def _maintenance():
    inputs = {
        "a.rec": "TUBE|03|open|M1\nLAMP|07|done|Q2\nPUMP|09|open|L3\n",
        "b.rec": "CORD|06|done|H7\nRACK|10|open|N6\nLIDS|02|open|X9\n",
        "c.rec": "HOSE|05|open|P3\nBOLT|08|open|Z2\nLOCK|01|done|Y4\n",
        "d.rec": "TANK|11|done|V9\nRAIL|04|open|U1\nMATS|12|open|C7\n",
    }
    expected = {}
    for path, source in inputs.items():
        records = []
        for line in source.splitlines():
            part, quantity, state, location = line.split("|")
            if state == "open" and int(quantity) % 2 == 0:
                state = "hold"
            records.append(f"{part}|{quantity}|{state}|{location}\n")
        expected[path] = "".join(records)
    prompt = (
        "Apply the maintenance check to a.rec, b.rec, c.rec, and d.rec. Each pipe-separated "
        "line contains part, two-digit quantity, status, and location. Change status from open "
        "to hold when quantity is even. Leave all other characters and line order alone. "
        "Keep the final newline in each file and create no new files."
    )
    return _fixture(prompt, inputs, expected)


def _transport_bytes():
    expected = {
        "badge.txt": "Caf\u00e9\t07\n",
        "label.txt": "re\u0301sume\t09\n",
        "queue.txt": "\tA\u00a0B\t11  \n",
    }
    prompt = (
        "Write three one-line files for a legacy label printer. Use UTF-8, no byte-order mark, "
        "and one terminating LF per file. The character sequences below describe the bytes "
        "to produce, with tokens in brackets standing for single characters, not literal brackets.\n"
        "badge.txt: Caf[U+00E9][TAB]07\n"
        "label.txt: re[U+0301]sume[TAB]09\n"
        "queue.txt: [TAB]A[U+00A0]B[TAB]11[SPACE][SPACE]\n"
        "TAB is U+0009, SPACE is U+0020, and LF is U+000A. "
        "Preserve each specified code point, including combining marks and spaces."
    )
    return _fixture(prompt, {}, expected)


def cases():
    return {
        "instrument-cards": _instrument_cards(),
        "catalog-routing": _catalog(),
        "maintenance-records": _maintenance(),
        "transport-bytes": _transport_bytes(),
    }
