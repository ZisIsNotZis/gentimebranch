"""Visible short-section workloads with content-based checks and independent holdout."""
from dataclasses import dataclass
import re
from typing import Callable


VERSION = "visible-sections-wave16-v4"
WORD_RANGE = (40, 85)
WORDS = re.compile(r"\b\w+(?:[-’:'.]\w+)*\b")
TITLE = re.compile(r"^\s*(?:#{1,6}\s+(.+?)\s*#*|\*\*(.+?)\*\*|__(.+?)__)\s*$")
EMPHASIS = re.compile(r"(\*\*|__|\*|_)(?=\S)(.+?)(?<=\S)\1")


def _normalize(text):
    return " ".join(text.casefold().replace("–", "-").replace("—", "-").split())


def _title_words(text):
    return set(re.findall(r"\w+", _normalize(text)))


def _split(reply, names):
    sections = {}
    current = None
    for line in reply.splitlines():
        title = TITLE.fullmatch(line)
        text = (next(group for group in title.groups() if group is not None) if title else line).rstrip(":#").strip()
        text = re.sub(r"^\d+[.)]\s+", "", text)
        matches = [n for n in names
                   if _title_words(n) <= _title_words(text)
                   and (title is not None or _title_words(n) == _title_words(text))]
        if len(matches) == 1:
            current = matches[0]
            if current in sections:
                return None
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return {name: "\n".join(lines) for name, lines in sections.items()}


def _facts(*phrases):
    patterns = [re.compile(r"(?<!\w)" + re.escape(_normalize(phrase)) + r"(?!\w)")
                for phrase in phrases]

    def check(body):
        return all(pattern.search(_normalize(body)) for pattern in patterns)

    return check


def _action(pattern):
    positive = re.compile(rf"\b(?:{pattern})\b")
    negated = re.compile(rf"\b(?:do not|don't|must not|never|cannot)\s+(?:{pattern})\b")

    def check(body):
        text = _normalize(EMPHASIS.sub(r"\2", body))
        return positive.search(text) is not None and negated.search(text) is None

    return check


def _all(*checks):
    return lambda body: all(check(body) for check in checks)


def _number(body, label):
    """The briefs use labeled counts. Accept bullets, prose, emphasis and paired labels."""
    clean = _normalize(body.replace("*", "").replace("_", "").replace("`", ""))
    labels = re.escape(label.casefold()).replace(r"\ ", r"\s+")
    count_end = r"(?!\d|[.,]\d|\s*[+−×÷=]\s*\d|\s+-\s+\d)"
    forward = re.findall(rf"(?<!\w){labels}\s*(?:[:=]\s*|-\s+|(?:is|at|of)\s+)?(-?\d+){count_end}", clean)
    reverse = re.findall(rf"(?<![\w-])(-?\d+)\s+{labels}(?!\w)", clean)
    values = {int(value) for value in (forward or reverse)}
    return next(iter(values)) if len(values) == 1 else None


def _metrics(**expected):
    return lambda body: all(_number(body, label.replace("_", " ")) == value
                            for label, value in expected.items())


def _covered_claims(expected):
    def check(body):
        explicit = re.findall(r"\b(\d+) (?:bookings|reservations) covered\b", _normalize(body))
        return all(int(claim) == expected for claim in explicit)

    return check


@dataclass
class Work:
    prompt: str
    checks: dict[str, Callable]
    exemplar: dict[str, str]
    mutations: tuple[tuple[str, str, str], ...]
    cross: Callable | None = None

    def grade(self, reply):
        sections = _split(reply, self.checks)
        if len(self.checks) == 1 and sections == {}:
            sections = {next(iter(self.checks)): reply}
        sections = sections or {}
        low, high = WORD_RANGE
        result = {}
        for name, check in self.checks.items():
            body = sections.get(name, "")
            result[name] = low <= len(WORDS.findall(body)) <= high and check(body)
        result["_section_coverage"] = sections.keys() == self.checks.keys()
        if self.cross:
            result["_cross_section"] = self.cross(sections)
        return {"success": all(result.values()), "checks": result}


def _venue_notes():
    text = (
        "Turn this install sheet into handoff notes for the crew. Give each of Oak Hall, Clay Studio "
        "and River Room a clearly named section of 40–85 words. In each note, explain who starts "
        "and when, the entrance and equipment to use, and what to do if the listed problem happens. "
        "Use the sheet as the source of truth and keep the exact time, names, entrance labels, "
        "equipment names and contact channels.\n\n"
        "Oak Hall | Jules | 07:40 | east ramp | orange crate | no power → stop setup and call Dispatch on D4\n"
        "Clay Studio | Amara | 08:15 | north doors | padded cart | blocked access → wait outside and call Facilities on F6\n"
        "River Room | Imani | 09:05 | dock stairs | folding stand | water on floor → keep visitors out and call Duty Lead on R2"
    )
    exemplar = {
        "Oak Hall": "Jules starts at 07:40. The crew should take the orange crate in by the east ramp and keep that entrance clear as they bring the equipment to the setup area. If there is no power when they arrive, stop setup and call Dispatch on D4 before going further.",
        "Clay Studio": "Amara starts at 08:15. Bring the padded cart to the north doors and use those doors to get the equipment into the studio. If there is blocked access at the doors, wait outside with the cart and call Facilities on F6 for instructions before moving anything.",
        "River Room": "Imani starts at 09:05. The crew should bring the folding stand in by the dock stairs. On arrival, check whether there is water on floor surfaces before opening the room. If you find water, keep visitors out of the room and call Duty Lead on R2.",
    }
    checks = {
        "Oak Hall": _all(
            _facts("Jules", "07:40", "east ramp", "orange crate", "Dispatch", "D4"),
            _action(r"no (?:electrical )?power|power is (?:out|unavailable)|power outage"),
            _action(r"(?:stop|pause|halt) (?:the )?(?:setup|installation)"),
        ),
        "Clay Studio": _all(
            _facts("Amara", "08:15", "north doors", "padded cart", "Facilities", "F6"),
            _action(r"blocked access|access (?:is )?blocked|doors (?:are )?blocked"),
            _action(r"(?:wait|stay|remain) outside"),
        ),
        "River Room": _all(
            _facts("Imani", "09:05", "dock stairs", "folding stand", "water", "floor", "Duty Lead", "R2"),
            _action(r"keep (?:all )?visitors (?:out|away)|prevent visitors from entering|bar visitors from entering"),
        ),
    }
    return Work(text, checks, exemplar, (
        ("Oak Hall", "D4", "F6"),
        ("Clay Studio", "padded cart", "orange crate"),
        ("River Room", "keep visitors out", "let visitors in"),
    ))


def _meal_counts():
    rows = (
        ("Forge", 39, 9, 34, "Mira", "fruit trays"),
        ("Harbor", 52, 7, 40, "Teo", "box labels"),
        ("Quarry", 28, 8, 20, "Eli", "dietary slips"),
        ("Grove", 59, 11, 51, "Nia", "soup lids"),
    )
    table = "Location | prepared | reserved for tomorrow | bookings | contact | bring\n" + "\n".join(
        " | ".join(map(str, row)) for row in rows
    )
    text = (
        "Send the four meal desks a short update each, 40–85 words per named location. Tomorrow's reserve "
        "cannot be used today. Tell each desk the number of bookings covered, unfilled bookings, and "
        "available meals left after serving the bookings. Put the labels Served, Shortfall and Surplus "
        "beside the three counts. Use the table's contact and item, and ask the desk to report a shortfall "
        "or retain surplus for the standby list if applicable.\n\n" + table
    )
    checks, exemplar = {}, {}
    for site, prepared, reserved, bookings, person, item in rows:
        available = prepared - reserved
        served = min(available, bookings)
        shortfall = bookings - served
        surplus = available - served
        action = ("report the shortfall" if shortfall else "retain the surplus for the standby list"
                  if surplus else "record that capacity exactly meets bookings")
        expectation = ("report" if shortfall else "standby list" if surplus else "bookings")
        checks[site] = _all(_metrics(served=served, shortfall=shortfall, surplus=surplus), _covered_claims(served),
                            _facts(person, item, expectation))
        exemplar[site] = (
            f"Keep tomorrow's reserve separate when preparing the desk list. Served: {served}. "
            f"Shortfall: {shortfall}. Surplus: {surplus}. These counts cover the bookings against "
            f"what remains after subtracting the reserve. Bring the {item} and tell {person} the result. "
            f"At the close of service, {action}."
        )
    return Work(text, checks, exemplar, (
        ("Forge", "Shortfall: 4", "Shortfall: 0"),
        ("Harbor", "Surplus: 5", "Surplus: 12"),
        ("Quarry", "dietary slips", "box labels"),
        ("Grove", "Served: 48", "Served: 51"),
    ))


def _archive_disposition():
    text = (
        "Write the three archive disposition notes for the shift coordinator, 40–85 words each. "
        "Name the collection in each section and make its disposition, exact asset code, next "
        "handling step, next deadline, and recipient clear. All names, locations, dates and asset "
        "codes below are literal.\n\n"
        "Canal | asset LC-17 | scan legible, checksum pending | hold | put in staging bay 2 | Friday | Lena\n"
        "Market | asset MK-82 | scan legible, checksum verified | release | deliver to public desk | Monday | Arun\n"
        "Rail | asset RL-31 | torn fold, checksum pending | repair | put in conservation tray | Wednesday | Sol"
    )
    checks = {
        "Canal": _facts("LC-17", "legible", "checksum", "pending", "hold", "staging bay 2", "Friday", "Lena"),
        "Market": _facts("MK-82", "legible", "checksum", "verified", "release", "public desk", "Monday", "Arun"),
        "Rail": _facts("RL-31", "torn fold", "checksum", "pending", "repair", "conservation tray", "Wednesday", "Sol"),
    }
    exemplar = {
        "Canal": "Place asset LC-17 on hold. Its scan is legible, but the checksum is still pending, so keep the asset separate from the release queue. Put it in staging bay 2 and send the updated disposition to Lena by Friday so she knows where it is.",
        "Market": "Asset MK-82 is ready for release. The scan is legible and the checksum is verified. Deliver the asset to the public desk and tell Arun by Monday that it has moved there. The receiving desk can then distinguish it from assets that are still being checked.",
        "Rail": "Asset RL-31 needs repair because it has a torn fold. The checksum is pending, so keep the item out of the release queue. Put the asset in the conservation tray and send the disposition to Sol by Wednesday, including the asset code so conservation can identify the right item.",
    }
    return Work(text, checks, exemplar, (
        ("Canal", "pending", "verified"),
        ("Market", "public desk", "staging bay 2"),
        ("Rail", "torn fold", "legible scan"),
    ))


def _cart_transfer():
    names = ("Intake", "Sorting", "Dispatch")
    steps = (("Intake", 14, 6, "seal log", "Mina"),
             ("Sorting", 0, 11, "inspection rack", "Ivo"),
             ("Dispatch", 4, 9, "departure sheet", "Zuri"))
    table = "Desk | added | removed | record or location | recipient\n" + "\n".join(
        " | ".join(map(str, row)) for row in steps
    )
    text = (
        "Write a three-desk transfer brief, 40–85 words per desk, in Intake, Sorting and Dispatch order. "
        "Pick one cart and use it all the way through: Blue starts with 46 packs, Green starts with 50. "
        "At each desk, add its arrivals and subtract its removals. The next desk starts with exactly "
        "what the previous desk passes on. Name only the chosen cart in each section, and show four labeled "
        "counts: Incoming, Added, Removed, Outgoing. Explain which record or location and recipient are "
        "involved using the table; use each name exactly.\n\n" + table
    )
    checks, exemplar = {}, {}
    current = 46
    for name, added, removed, record, person in steps:
        outgoing = current + added - removed
        checks[name] = _all(_metrics(added=added, removed=removed), _facts(record, person))
        exemplar[name] = (
            f"Continue with the Blue cart. Incoming: {current}. Added: {added}. Removed: {removed}. "
            f"Outgoing: {outgoing}. Use the {record} and tell {person} the total that leaves this "
            "desk after the listed changes. The next handoff should use that outgoing total as "
            "its starting count."
        )
        current = outgoing

    def cross(sections):
        first = _normalize(sections.get(names[0], ""))
        choices = [label for label in ("blue", "green") if re.search(rf"\b{label}\b", first)]
        if len(choices) != 1 or tuple(sections) != names:
            return False
        cart = choices[0]
        current = 46 if cart == "blue" else 50
        for name, added, removed, _, _ in steps:
            body = sections[name]
            cart_found = set(re.findall(r"\b(?:blue|green)\b", _normalize(body)))
            outgoing = current + added - removed
            if cart_found != {cart} or _number(body, "incoming") != current or _number(body, "outgoing") != outgoing:
                return False
            current = outgoing
        return True

    return Work(text, checks, exemplar, (
        ("Intake", "Outgoing: 54", "Outgoing: 58"),
        ("Sorting", "Incoming: 54", "Incoming: 58"),
        ("Dispatch", "Blue", "Green"),
    ), cross)


def _locker_note():
    text = (
        "Write one 40–85 word reminder to the library desk about a key return. "
        "Rosa returns key L-29 by 17:20. Keep the sealed envelope in the steel drawer. "
        "If the envelope is torn, leave it unopened and call Miro on extension 614. "
        "Ask staff to enter the return in the evening log. Use the names, time, ID and extension as given."
    )
    exemplar = {
        "Key return": "Rosa is returning key L-29 by 17:20. Put the sealed envelope in the steel drawer and enter the return in the evening log. If you find that the envelope is torn, leave it unopened and call Miro on extension 614 before handling it any further.",
    }
    checks = {"Key return": _facts("Rosa", "L-29", "17:20", "sealed envelope", "steel drawer", "torn",
                                  "unopened", "Miro", "614", "evening log")}
    return Work(text, checks, exemplar, (("Key return", "614", "641"),))


def _trail_updates():
    text = (
        "Create visitor update notes of 40–85 words for three signed trail routes. Give each route its own "
        "named section. Explain the start point, scheduled closure, exact reopening time, and what "
        "visitors should do instead. Note the caution and named ranger contact in each row. Use times, "
        "places and contact names exactly as supplied.\n\n"
        "Fern Loop: start at gravel lot; closed Monday; reopen Tuesday at 08:30; take Pine Spur instead; "
        "wet bridge boards; Ranger Nessa.\n"
        "Lake Walk: start at east kiosk; closed Wednesday; reopen Thursday at 10:00; take Mill Path instead; "
        "loose gravel; Ranger Jalen.\n"
        "Mill Track: start at stone arch; closed Friday; reopen Saturday at 07:45; take Fox Lane instead; "
        "work vehicles; Ranger Lian."
    )
    exemplar = {
        "Fern Loop": "Fern Loop starts at gravel lot and is closed Monday. The scheduled reopening is Tuesday at 08:30. Take Pine Spur instead while the route is closed. Watch for wet bridge boards when the loop reopens, and direct questions about the change to Ranger Nessa rather than guessing about access.",
        "Lake Walk": "The start for Lake Walk is at east kiosk. It is closed Wednesday and scheduled to reopen Thursday at 10:00. Take Mill Path instead during the closure. Visitors should be alert for loose gravel after the route reopens and can contact Ranger Jalen with questions.",
        "Mill Track": "Mill Track begins at stone arch. It is closed Friday and will reopen Saturday at 07:45. Take Fox Lane instead until the reopening. Watch for work vehicles after the route is available again, and ask Ranger Lian if you have questions about the track or diversion.",
    }
    checks = {
        "Fern Loop": _all(_facts("gravel lot", "Monday", "Tuesday", "08:30", "Pine Spur", "Ranger Nessa"),
                          _action(r"wet bridge boards|bridge boards (?:are|may be) wet")),
        "Lake Walk": _facts("east kiosk", "Wednesday", "Thursday", "10:00", "Mill Path", "loose gravel", "Ranger Jalen"),
        "Mill Track": _facts("stone arch", "Friday", "Saturday", "07:45", "Fox Lane", "work vehicles", "Ranger Lian"),
    }
    return Work(text, checks, exemplar, (
        ("Fern Loop", "08:30", "10:00"),
        ("Lake Walk", "Mill Path", "Pine Spur"),
        ("Mill Track", "Ranger Lian", "Ranger Jalen"),
    ))


def _lodging_resolutions():
    text = (
        "Prepare three short desk updates, 40–85 words each, for the lodging bookings below. Use the booking "
        "name as a heading, explain the cause and current outcome, then tell the staff member what to do "
        "by the stated time. Policy: property closure with a spare room means rebook; property closure "
        "without a spare room means refund; guest cancellation after check-in means escalate. Use the "
        "booking ID, property name, contact and deadline as given.\n\n"
        "Wren | B-61 | Stone Court | property closure | spare room at Juniper Lodge | Clara | 13:30\n"
        "Cove | B-95 | Long Quay | property closure | no spare room | Dani | 17:00\n"
        "Orchard | B-26 | West Inn | guest cancellation after check-in | Rae | 18:40"
    )
    exemplar = {
        "Wren": "Booking B-61 is affected by a property closure at Stone Court. There is a spare room at Juniper Lodge, so rebook the guest there under the closure policy. Ask Clara to complete the switch by 13:30 and record the new property on the booking before closing the update.",
        "Cove": "Booking B-95 cannot go ahead at Long Quay because of a property closure. There is no spare room, so the policy calls for a refund. Ask Dani to process the refund by 17:00 and tell the guest the outcome once it has been recorded on the booking.",
        "Orchard": "Booking B-26 at West Inn involves a guest cancellation after check-in. The desk should escalate this case under the policy for that circumstance. Ask Rae to pass it on by 18:40, with the booking ID, property and check-in status so that the receiving team can see why it was escalated.",
    }
    checks = {
        "Wren": _all(_facts("B-61", "Stone Court", "Juniper Lodge", "Clara", "13:30"),
                     _action(r"property closure|(?:has )?closed"),
                     _action(r"rebook|re-book|move the (?:guest|booking)")),
        "Cove": _all(_facts("B-95", "Long Quay", "Dani", "17:00"),
                     _action(r"property closure|(?:has )?closed"),
                     _action(r"no spare room|no (?:replacement|alternative) room"),
                     _action(r"refund|reimburse")),
        "Orchard": _all(_facts("B-26", "West Inn", "Rae", "18:40"),
                        _action(r"cancellation after check-in|cancell?ed after check-in"),
                        _action(r"escalate|refer the (?:case|booking)")),
    }
    return Work(text, checks, exemplar, (
        ("Wren", "rebook", "refund"),
        ("Wren", "rebook", "do not rebook"),
        ("Cove", "refund", "rebook"),
        ("Orchard", "escalate", "refund"),
    ))


def _work(split):
    if split == "dev":
        return {
            "venue-installation-3": _venue_notes(),
            "meal-counts-4": _meal_counts(),
            "archive-disposition-3": _archive_disposition(),
            "cart-transfer-chain-3": _cart_transfer(),
            "locker-note-1": _locker_note(),
        }
    if split == "holdout":
        return {"trail-updates-3": _trail_updates(), "lodging-resolutions-3": _lodging_resolutions()}
    raise ValueError(f"unknown visible cohort split: {split}")


def cases(split="dev"):
    return {name: (item.prompt, item.grade) for name, item in _work(split).items()}


def _answer(notes, heading="## {}"):
    return "\n\n".join(f"{heading.format(name)}\n{body}" for name, body in notes.items())


def qualify():
    blocked = _action(r"access is blocked")
    wait = _action(r"wait outside")
    assert blocked("If access is **blocked**, wait outside.")
    assert wait("If blocked, **wait** outside.")
    assert not wait("Do not **wait** outside.")
    assert _number("Removed: 6. Six are removed: 46 + 14 − 6 = 54.", "Removed") == 6
    assert _number("Removed: 6. Removed: 8.", "Removed") is None
    assert not _covered_claims(30)("34 bookings covered today. Served 30.")
    locker = _locker_note()
    assert locker.grade("**Reminder for the library desk:** " + locker.exemplar["Key return"])["success"]
    trails = _trail_updates()
    alternate = trails.exemplar["Fern Loop"].replace("Watch for wet bridge boards", "The bridge boards are wet")
    assert trails.grade(_answer(trails.exemplar | {"Fern Loop": alternate}))["success"]
    for split in ("dev", "holdout"):
        for name, work in _work(split).items():
            reference = _answer(work.exemplar)
            assert not work.grade("")["success"], name
            assert work.grade(reference)["success"], (name, work.grade(reference))
            assert work.grade(_answer(work.exemplar, "**{} update**"))["success"], name
            first, body = next(iter(work.exemplar.items()))
            duplicate = f"{reference}\n\n### {first}\n{body}"
            assert not work.grade(duplicate)["success"], name
            for section, before, after in work.mutations:
                body = work.exemplar[section]
                assert before in body, (name, section, before)
                mutant = work.exemplar | {section: body.replace(before, after)}
                assert not work.grade(_answer(mutant))["success"], (name, section, before)
            print(name, "qualified")


if __name__ == "__main__":
    qualify()
