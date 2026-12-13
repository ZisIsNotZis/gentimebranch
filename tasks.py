"""Fixed benchmark tasks and executable acceptance fixtures."""
from dataclasses import dataclass, field
from functools import reduce


@dataclass(frozen=True)
class Task:
    prompt: str
    targets: dict
    fixtures: dict = field(default_factory=dict)
    tests: str = ""
    criteria: dict = field(default_factory=dict)


REPORT = Task(
    """Write a six-section operator handbook for a fictional community seed library.
Present separate sections in this order: intake, storage, lending, returns,
inventory, outreach. Each section must be 90–130 words, include at least three
actionable steps, and cover its exact operational anchors:
intake (lot ID, quarantine, date); storage (humidity, dark, rotation);
lending (ledger, limit, label); returns (inspection, contamination, separate);
inventory (count, discrepancy, reconcile); outreach (workshop, partners, feedback).
Avoid cross-section repetition. Address volunteers directly. The sections are
independent and share the same organization and audience.""",
    dict.fromkeys(("intake", "storage", "lending", "returns", "inventory", "outreach"), "speak"),
    criteria=dict(intake=("lot ID", "quarantine", "date"),
                  storage=("humidity", "dark", "rotation"),
                  lending=("ledger", "limit", "label"),
                  returns=("inspection", "contamination", "separate"),
                  inventory=("count", "discrepancy", "reconcile"),
                  outreach=("workshop", "partners", "feedback")),
)

INDEPENDENT = Task(
    """Three independent queries on the records below. Present one section for each
region east, west, south. Each section must start with the exact result as an integer
on its own line, then give a short explanation. For each region take its median
(the average of the middle two when even), multiply by 2, then add the count of
values strictly greater than its median. East: 5, 19, 3, 11, 3, 2.
West: 12, 4, 16, 6, 7. South: 6, 22, 1, 10, 15, 1, 8.""",
    dict.fromkeys(("east", "west", "south"), "speak"),
    criteria=dict(east=11, west=16, south=19),
)

DEPENDENT = Task(
    """Audit a sequential checksum and report the first, second and third results separately.
Each section must start with the exact output integer on its own line and then
explain how it was obtained. Initial state is 17. For each input, replace state
by (3 * state + input) modulo 101. The first group is 8, 12, 4, 18.
The second group is 6, 81, 2, 99. The third group is 24, 17, 3, 16.
Report the state after each group. The groups are contiguous and carry state.""",
    dict.fromkeys(("first", "second", "third"), "speak"),
    criteria=dict(zip(("first", "second", "third"), (
        reduce(lambda state, value: (3 * state + value) % 101, values, 17)
        for values in ([8, 12, 4, 18], [8, 12, 4, 18, 6, 81, 2, 99],
                       [8, 12, 4, 18, 6, 81, 2, 99, 24, 17, 3, 16])))),
)

SIMPLE = Task(
    'Start with the exact integer result on its own line. What is 23 + 18?',
    {"answer": "speak"}, criteria={"answer": 41},
)

SOFTWARE = Task(
    """Create a Python 3 standard-library package for an event attendance ledger.
Write exactly the six flat files below and preserve every public interface.
- normalize.py: normalize_email(value) strips outer whitespace and lowercases,
  raises ValueError unless there is exactly one @, both sides nonempty, and no
  whitespace remaining. normalize_event(value) collapses whitespace, preserves
  case, and raises ValueError for empty values.
- ingest.py: parse_rows(text) parses CSV with a header containing email,event,
  and action (in any order). A dict for each data row has normalized email and
  event, and stripped lowercase action ('in' or 'out'); an invalid row or any
  other header raises ValueError. Blank lines can be ignored. Keep row order.
- ledger.py: build_ledger(rows) returns dict event -> set of present emails.
  Last position wins for each email/event. Keep empty events when all are out.
- stats.py: summarize(ledger) returns list of (event, count) tuples, descending
  count, then ascending event (ordinary case-sensitive lexical order).
- render.py: render_summary(summary) returns header 'event,count' and the rows
  as CSV with correct quoting, LF endings, and a final newline.
- main.py: run(text) composes the four main stages and returns the CSV string.
  As a script, reads stdin and writes the CSV to stdout, exits 2 with an error to
  stderr on ValueError. Import must have no CLI side effects.
Files must work together. Add helpful docstrings and handle the stated edges.""",
    dict.fromkeys(("normalize.py", "ingest.py", "ledger.py", "stats.py", "render.py", "main.py"), "write"),
    tests=r'''import subprocess, sys, unittest
from normalize import normalize_email, normalize_event
from ingest import parse_rows
from ledger import build_ledger
from stats import summarize
from render import render_summary
from main import run

class Attendance(unittest.TestCase):
    def test_normalization(self):
        self.assertEqual(normalize_email(' A@B  '), 'a@b')
        self.assertEqual(normalize_event(' A   b '), 'A b')
        for bad in ('a@@b', '@x', 'x@', 'a @b'):
            with self.assertRaises(ValueError): normalize_email(bad)
        with self.assertRaises(ValueError): normalize_event('   ')

    def test_parse(self):
        self.assertEqual(parse_rows('action,email,event\n IN , A@b , A  Day \n\n'),
                         [dict(action='in', email='a@b', event='A Day')])
        for bad in ('event,action\nA,in\n', 'email,event,action\na@b,A,x\n',
                    'email,event,action\na@b,A\n', 'email,event,action\na@b,A,in,extra\n'):
            with self.assertRaises(ValueError): parse_rows(bad)

    def test_ledger(self):
        rows = parse_rows('email,event,action\na@b,Z,in\na@b,Z,out\na@b,Y,in\na@b,Y,in\n')
        self.assertEqual(build_ledger(rows), {'Z': set(), 'Y': {'a@b'}})

    def test_stats(self):
        self.assertEqual(summarize({'B': {'x'}, 'C': {'a','b'}, 'A': {'x'}, 'Z': set()}),
                         [('C', 2), ('A', 1), ('B', 1), ('Z', 0)])

    def test_render(self):
        self.assertEqual(render_summary([('a,b', 1), ('"x', 0)]),
                         'event,count\n"a,b",1\n"""x",0\n')

    def test_integration(self):
        self.assertEqual(run('email,event,action\na@b,A,in\na@b,D,out\n'),
                         'event,count\nA,1\nD,0\n')
        self.assertEqual(run('email,event,action\n'), 'event,count\n')

    def test_cli(self):
        for source, status, stdout in [('bad', 2, ''), ('email,event,action\n', 0, 'event,count\n')]:
            p = subprocess.run([sys.executable, 'main.py'], input=source, capture_output=True, text=True)
            self.assertEqual((p.returncode, p.stdout), (status, stdout))
            if status: self.assertTrue(p.stderr)

if __name__ == '__main__': unittest.main(verbosity=2)
''',
)

EDITS = Task(
    """Apply exact-match edits to these three Python modules. Group multiple
replacements for one file in one edits call. Make the smallest changes preserving
existing public functions. units.py must divide minutes by 60 and convert Kelvin
to Celsius by subtracting 273.15. totals.py must return dollars by dividing cents
by 100 and round the fee to two digits (fee rate stays 7%). labels.py must
uppercase the stripped label and join labels with ' / '.""",
    dict.fromkeys(("units.py", "totals.py", "labels.py"), "edits"),
    fixtures={
        "units.py": "def hours(minutes):\n    return minutes * 60\n\ndef celsius(kelvin):\n    return kelvin + 273.15\n",
        "totals.py": "def dollars(cents):\n    return cents * 100\n\ndef fee(amount):\n    return amount * 0.07\n",
        "labels.py": "def clean(value):\n    return value.strip().lower()\n\ndef join(values):\n    return ', '.join(values)\n",
    },
    tests=r"""import unittest
import units, totals, labels

class Corrections(unittest.TestCase):
    def test_units(self):
        self.assertEqual(units.hours(90), 1.5)
        self.assertAlmostEqual(units.celsius(300), 26.85)

    def test_totals(self):
        self.assertEqual(totals.dollars(229), 2.29)
        self.assertEqual(totals.fee(2.29), 0.16)

    def test_labels(self):
        self.assertEqual(labels.clean(' abc '), 'ABC')
        self.assertEqual(labels.join(['A', 'B']), 'A / B')

if __name__ == '__main__': unittest.main(verbosity=2)
""",
)

TASKS = dict(report=REPORT, independent=INDEPENDENT, dependent=DEPENDENT, simple=SIMPLE,
             software=SOFTWARE, edits=EDITS)
