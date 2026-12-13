"""Short deterministic answer sections with raw-answer objective scoring."""
import re


VERSION = "short-replies-v1"
HEADING = re.compile(r"^[ \t]*##[ \t]+(.+?)\s*$")
FIELD = re.compile(r"^\s*(?:[-*+][ \t]+)?([^:]+):\s*(.*?)\s*$")


def _sections(reply):
    names, fields = [], {}
    current = None
    for line in reply.splitlines():
        title = HEADING.fullmatch(line)
        if title:
            current = title[1].strip()
            if current in fields:
                return [], {}
            names.append(current)
            fields[current] = {}
        elif current and line.strip():
            field = FIELD.fullmatch(line.replace("**", ""))
            if field is None:
                fields[current][""] = ""
                continue
            name, value = (part.strip() for part in field.groups())
            if name in fields[current]:
                fields[current][""] = ""
            fields[current][name] = value
        elif line.strip():
            return [], {}
    return names, fields


def _fixture(instruction, expected):
    names = list(expected)
    layout = (
        "Use the following level-two Markdown headings in this order: "
        + ", ".join(f"`## {name}`" for name in names)
        + ". Start with the first heading. Under each heading provide only the requested "
        "fields as `Label: value` lines. Use the field labels exactly as given."
    )
    prompt = instruction + "\n\n" + layout

    def grade(reply):
        order, actual = _sections(reply)
        checks = {name: _matches(actual.get(name, {}), fields) for name, fields in expected.items()}
        checks["_section_order"] = order == names
        return {"success": all(checks.values()), "checks": checks}

    return prompt, grade


def _matches(actual, expected):
    if actual.keys() != expected.keys():
        return False
    for field, value in expected.items():
        item = actual[field]
        if isinstance(value, int):
            if not re.fullmatch(r"[0-9]+", item) or (item.lstrip("0") or "0") != str(value):
                return False
        elif item != value:
            return False
    return True


def _handover():
    rows = (
        ("Cedar", "loading gate", "R7", "yellow clipboard"),
        ("Elm", "front desk", "L2", "blue tray"),
        ("Maple", "side entrance", "M4", "green pouch"),
        ("Pine", "courtyard", "K8", "white folder"),
    )
    source = "\n".join(" | ".join(row) for row in rows)
    expected = {
        site: {"Meet at": place, "Channel": channel, "Bring": item}
        for site, place, channel, item in rows
    }
    return _fixture(
        "Prepare a short handover note from these records. For each site copy the meeting place, "
        "channel and item exactly, under fields Meet at, Channel and Bring.\n"
        "Site | meeting place | channel | item\n" + source,
        expected,
    )


def _crates():
    rows = (
        ("Aster", 31, 7), ("Clover", 20, 5), ("Iris", 3, 8),
        ("Lupine", 43, 9), ("Poppy", 0, 6), ("Tulip", 58, 12),
    )
    source = "\n".join(f"{shop} | {items} | {capacity}" for shop, items, capacity in rows)
    expected = {
        shop: {"Full crates": items // capacity, "Loose items": items % capacity}
        for shop, items, capacity in rows
    }
    return _fixture(
        "Give a packing tally for each shop. Report the count of full crates and the items left "
        "over after packing only full crates. Label the two fields Full crates and Loose items. "
        "Write each count as a decimal integer.\n"
        "Shop | items | crate capacity\n" + source,
        expected,
    )


def _checkpoint_chain():
    rows = (("North", 7), ("East", 13), ("South", 5), ("West", 11))
    start = 19
    expected = {}
    current = start
    for site, adjustment in rows:
        following = (current * 3 + adjustment) % 41
        expected[site] = {"Incoming": current, "Outgoing": following}
        current = following
    source = "\n".join(f"{site} | {adjustment}" for site, adjustment in rows)
    return _fixture(
        f"Trace a checkpoint code through the sites in the given order. The first incoming code is {start}. "
        "At each site the outgoing code is the remainder after dividing "
        "(3 × incoming code + the site adjustment) by 41. The next site receives this outgoing code. "
        "Report each site's input and output as decimal integers under Incoming and Outgoing.\n"
        "Site | adjustment\n" + source,
        expected,
    )


def cases():
    return {"handover-4": _handover(), "packing-6": _crates(), "checkpoint-chain-4": _checkpoint_chain()}
