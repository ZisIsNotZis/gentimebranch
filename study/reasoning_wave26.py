"""Objective reasoning-and-reply benchmark for ordinary bounded data tasks."""
import re

VERSION = "reasoning-wave26-v2"

_HEADING = re.compile(r"^\s*##\s+(.+?)\s*$")
_FIELD = re.compile(r"^\s*(?:[-*+]\s+)?(?:\*\*)?([^:]+?)(?:\*\*)?:\s*(.*?)\s*$")


def _sections(text):
    sections, order, current = {}, [], None
    for line in text.splitlines():
        heading = _HEADING.fullmatch(line)
        if heading:
            current = heading.group(1).strip()
            if current in sections:
                return [], {}
            sections[current] = {}
            order.append(current)
        elif current is None:
            if line.strip():
                return [], {}
        elif line.strip():
            match = _FIELD.fullmatch(line)
            if not match:
                return [], {}
            key, value = (part.strip().replace("**", "") for part in match.groups())
            if key in sections[current]:
                return [], {}
            sections[current][key] = value
    return order, sections


def _make(prompt, expected):
    names = list(expected)
    layout = "\n\nUse this output layout in order. Replace each VALUE with just the result.\n"
    layout += "\n\n".join(
        "\n".join([f"## {name}", *(f"{label}: VALUE" for label in fields)])
        for name, fields in expected.items()
    )
    if "Eligibility" in names:
        layout += "\n\nFor Eligibility entries use eligible or ineligible."
    if "Suitability" in names:
        layout += "\n\nFor Suitability entries use suitable or not suitable."
    full_prompt = prompt + layout

    def grade(reply):
        order, actual = _sections(reply)
        checks = {name: actual.get(name, {}) == fields for name, fields in expected.items()}
        checks["_section_order"] = order == names
        return {"success": all(checks.values()), "checks": checks}
    return full_prompt, grade


def _independent_cases():
    # supplier, requested units, transit days, unit cost, maximum transit
    data = (("Alder", 42, 3, 5, 4), ("Birch", 36, 2, 4, 3), ("Cypress", 51, 4, 7, 5), ("Dogwood", 28, 1, 3, 0))
    eligible = [r for r in data if r[2] <= r[4]]
    winner = min(eligible, key=lambda r: r[3])
    prompt = ("A supply team can choose a supplier only if its transit time is within the policy limit. "
              "For each supplier, independently answer question 1 by comparing transit days to its listed limit. "
              "Then answer question 2: among eligible suppliers, select the one with the lowest unit cost. "
              "Report the supplier decision and its cost.\n\n"
              "Supplier | units requested | transit days | unit cost | transit limit\n"
              + "\n".join(" | ".join(map(str, r)) for r in data)
              + "\n\n1. Is Alder eligible?\n2. Is Birch eligible?\n3. Is Cypress eligible?\n"
                "4. Is Dogwood eligible?\n5. Which eligible supplier has the lowest unit cost, and what is that cost?")
    expected = {"Eligibility": {r[0]: ("eligible" if r[2] <= r[4] else "ineligible") for r in data},
                "Decision": {"Supplier": winner[0], "Unit cost": str(winner[3])}}
    return prompt, expected, ("1. Is Alder eligible? Is Birch eligible? Is Cypress eligible? Is Dogwood eligible?",)


def _independent_staff():
    data = (("East", 8, 6), ("Harbor", 9, 8), ("Market", 7, 4), ("West", 9, 7))
    # required and assigned; compute missing, then choose most short-staffed
    missing = {site: required - assigned for site, required, assigned in data}
    site = max(missing, key=missing.get)
    prompt = ("A venue manager is checking desk coverage. For each desk, calculate missing staff as "
              "required minus assigned; a negative result means zero missing. Independently calculate all four. "
              "Then identify the desk with the most missing staff and report that count.\n\n"
              "Desk | required | assigned\n" + "\n".join(" | ".join(map(str, r)) for r in data)
              + "\n\n1. How many staff are missing at East?\n2. How many staff are missing at Harbor?\n"
                "3. How many staff are missing at Market?\n4. How many staff are missing at West?\n"
                "5. Which desk has the greatest shortage, and how many staff are missing there?")
    expected = {"Coverage": {k: str(max(0, v)) for k, v in missing.items()},
                "Decision": {"Desk": site, "Missing staff": str(missing[site])}}
    return prompt, expected, ("1. How many staff are missing at East, Harbor, Market, and West?",)


def _independent_routes():
    data = (("Juniper", 8, 120, "dry"), ("Moraine", 5, 80, "wet"), ("Orchard", 6, 95, "dry"), ("Quarry", 4, 60, "dry"))
    # accessible if dry and grade <= 6; then highest viewpoint count
    eligible = [r for r in data if r[1] <= 6 and r[3] == "dry"]
    best = max(eligible, key=lambda r: r[2])
    prompt = ("A parks crew needs an accessible trail for a dry-day volunteer event. Independently assess "
              "each trail: it is suitable only when grade is at most 6 and surface is dry. After those checks, "
              "choose the suitable trail with the greatest viewpoint count.\n\n"
              "Trail | grade | viewpoints | surface\n" + "\n".join(" | ".join(map(str, r)) for r in data)
              + "\n\n1. Is Juniper suitable?\n2. Is Moraine suitable?\n3. Is Orchard suitable?\n"
                "4. Is Quarry suitable?\n5. Which suitable trail has the most viewpoints, and how many?")
    expected = {"Suitability": {r[0]: ("suitable" if r in eligible else "not suitable") for r in data},
                "Choice": {"Trail": best[0], "Viewpoints": str(best[2])}}
    return prompt, expected, ("1. Is Juniper, Moraine, Orchard, and Quarry suitable?",)


def _independent_grants():
    data = (("Beacon", 48000, 10, 72), ("Canopy", 52000, 8, 91), ("Drift", 39000, 12, 84), ("Estuary", 45000, 9, 79))
    # eligible <= 50k and <= 10 months, choose highest impact
    good = [r for r in data if r[1] <= 50000 and r[2] <= 10]
    best = max(good, key=lambda r: r[3])
    prompt = ("A community fund can support projects costing no more than $50,000 and lasting no more "
              "than 10 months. Independently classify each project against both limits. Then choose the "
              "eligible project with the highest impact score.\n\n"
              "Project | budget dollars | months | impact score\n" + "\n".join(" | ".join(map(str, r)) for r in data)
              + "\n\n1. Is Beacon eligible?\n2. Is Canopy eligible?\n3. Is Drift eligible?\n"
                "4. Is Estuary eligible?\n5. Which eligible project has the highest impact score, and what is that score?")
    expected = {"Eligibility": {r[0]: ("eligible" if r in good else "ineligible") for r in data},
                "Award": {"Project": best[0], "Impact score": str(best[3])}}
    return prompt, expected, ("1. Is Beacon, Canopy, Drift, and Estuary eligible?",)


def _chain():
    adjustments = (("Intake", 6), ("Sort", 9), ("Route", 4), ("Release", 12))
    current, expected = 17, {}
    for stage, amount in adjustments:
        following = (current * 2 + amount) % 31
        expected[stage] = {"Incoming": str(current), "Adjustment": str(amount), "Outgoing": str(following)}
        current = following
    prompt = ("Trace the parcel seal through these stations in order. The initial seal at Intake is 17. "
              "At each station, outgoing = (2 × incoming + adjustment) modulo 31. The next station's incoming "
              "seal is the previous station's outgoing seal. Report incoming, adjustment, and outgoing at "
              "every station.\n\nStation | adjustment\n" + "\n".join(f"{a} | {b}" for a, b in adjustments))
    return _make(prompt, expected)


def _singleton():
    prompt = ("A storage shelf has 47 labeled folders. The team removes 13 and then adds 8. "
              "Report the final folder count as a decimal integer.")
    return _make(prompt, {"Result": {"Final count": "42"}})


def _source_replies():
    prompt = ("Write two separate short replies, one to Noor and one to Felix, using only the facts "
              "assigned to each person below. Each reply should state the confirmed date and venue, then "
              "include its source reference exactly as printed. Do not mix the records.\n\n"
              "Record N-204 — Noor — date: 14 May — venue: Hall B\n"
              "Record F-118 — Felix — date: 16 May — venue: Studio 3")
    expected = {"Reply to Noor": {"Date": "14 May", "Venue": "Hall B", "Source": "N-204"},
                "Reply to Felix": {"Date": "16 May", "Venue": "Studio 3", "Source": "F-118"}}
    return _make(prompt, expected)


def _records():
    prompt = ("Prepare two separate update replies from the service log. Each must include the exact "
              "ticket reference and current state for its named person. Preserve the reference spelling.\n\n"
              "Log entry: Edda — ticket CR-071 — awaiting pickup\n"
              "Log entry: Tomas — ticket CR-108 — resolved")
    expected = {"Reply to Edda": {"Ticket": "CR-071", "State": "awaiting pickup"},
                "Reply to Tomas": {"Ticket": "CR-108", "State": "resolved"}}
    return _make(prompt, expected)


def _cohort():
    out = {}
    for case_id, create in (("supplier-screen", _independent_cases),
                            ("desk-coverage", _independent_staff),
                            ("trail-choice", _independent_routes),
                            ("grant-selection", _independent_grants)):
        prompt, expected, selectors = create()
        out[case_id] = _make(prompt, expected)
    out["seal-chain"] = _chain()
    out["folder-count"] = _singleton()
    out["source-replies"] = _source_replies()
    out["ticket-replies"] = _records()
    return out


def cases():
    return _cohort()


def ready_scopes():
    selectors = {
        "supplier-screen": ("1. Is Alder eligible?", "2. Is Birch eligible?", "3. Is Cypress eligible?", "4. Is Dogwood eligible?"),
        "desk-coverage": ("1. How many staff are missing at East?", "2. How many staff are missing at Harbor?", "3. How many staff are missing at Market?", "4. How many staff are missing at West?"),
        "trail-choice": ("1. Is Juniper suitable?", "2. Is Moraine suitable?", "3. Is Orchard suitable?", "4. Is Quarry suitable?"),
        "grant-selection": ("1. Is Beacon eligible?", "2. Is Canopy eligible?", "3. Is Drift eligible?", "4. Is Estuary eligible?"),
    }
    return selectors


def qualify():
    """Qualify canonical and alternate formatting positives, then meaningful mutations."""
    suite = _cohort()
    for case_id, selectors in ready_scopes().items():
        assert 3 <= len(selectors) <= 4 and all(selector in suite[case_id][0] for selector in selectors), case_id
    for case_id, (prompt, grade) in suite.items():
        names, fields = _expected(case_id)
        canonical = _render(names, fields, bullets=False)
        assert all(f"{field}: VALUE" in prompt for section in names for field in fields[section]), case_id
        assert grade(canonical)["success"], (case_id, grade(canonical))
        alternate = _render(names, fields, bullets=True)
        assert grade(alternate)["success"], (case_id, "alternate formatting", grade(alternate))
        for section in names:
            for field, value in fields[section].items():
                changed = {k: dict(v) for k, v in fields.items()}
                changed[section][field] = _mutate(value)
                bad = grade(_render(names, changed, bullets=False))
                assert not bad["success"], (case_id, section, field, bad)
        assert not grade(canonical + "\nUnexpected: extra")["success"], (case_id, "extra content")
        print(case_id, "qualified")


def _expected(case_id):
    prompt, grade = _cohort()[case_id]
    # Expected answer fixtures are deliberately maintained separately from the grader closure.
    fixtures = {
        "supplier-screen": {"Eligibility": {"Alder": "eligible", "Birch": "eligible", "Cypress": "eligible", "Dogwood": "ineligible"}, "Decision": {"Supplier": "Birch", "Unit cost": "4"}},
        "desk-coverage": {"Coverage": {"East": "2", "Harbor": "1", "Market": "3", "West": "2"}, "Decision": {"Desk": "Market", "Missing staff": "3"}},
        "trail-choice": {"Suitability": {"Juniper": "not suitable", "Moraine": "not suitable", "Orchard": "suitable", "Quarry": "suitable"}, "Choice": {"Trail": "Orchard", "Viewpoints": "95"}},
        "grant-selection": {"Eligibility": {"Beacon": "eligible", "Canopy": "ineligible", "Drift": "ineligible", "Estuary": "eligible"}, "Award": {"Project": "Estuary", "Impact score": "79"}},
        "seal-chain": {"Intake": {"Incoming": "17", "Adjustment": "6", "Outgoing": "9"}, "Sort": {"Incoming": "9", "Adjustment": "9", "Outgoing": "27"}, "Route": {"Incoming": "27", "Adjustment": "4", "Outgoing": "27"}, "Release": {"Incoming": "27", "Adjustment": "12", "Outgoing": "4"}},
        "folder-count": {"Result": {"Final count": "42"}},
        "source-replies": {"Reply to Noor": {"Date": "14 May", "Venue": "Hall B", "Source": "N-204"}, "Reply to Felix": {"Date": "16 May", "Venue": "Studio 3", "Source": "F-118"}},
        "ticket-replies": {"Reply to Edda": {"Ticket": "CR-071", "State": "awaiting pickup"}, "Reply to Tomas": {"Ticket": "CR-108", "State": "resolved"}},
    }
    return list(fixtures[case_id]), fixtures[case_id]


def _render(names, fields, bullets=False):
    lines = []
    for name in names:
        lines.append(f"## {name}  " if bullets else f"## {name}")
        for label, value in fields[name].items():
            lines.append(f"- **{label}**: {value}" if bullets else f"{label}: {value}")
        lines.append("")
    return "\n".join(lines)


def _mutate(value):
    if value.isdigit():
        return str(int(value) + 1)
    if value in {"eligible", "suitable", "resolved"}:
        return {"eligible": "ineligible", "suitable": "not suitable", "resolved": "pending"}[value]
    if value in {"ineligible", "not suitable"}:
        return "eligible"
    return value + " altered"


if __name__ == "__main__":
    qualify()
