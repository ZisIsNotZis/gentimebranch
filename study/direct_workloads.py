"""Development fixtures shared by the mode configurations."""
import argparse
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import random
import re
from subprocess import run as subprocess_run
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench import validate
from direct_agent import SYSTEM, run
from dsml_probe import load_encoder
from swe_agent import operation
from tasks import TASKS


def artifact_fixture(name):
    task = TASKS[name]
    files = {key: key if key.endswith(".py") else key + ".txt" for key in task.targets}
    prompt = task.prompt
    if not task.tests:
        prompt += "\nSave the deliverables with these exact filenames: " + ", ".join(files.values())

    def score(folder):
        submitted = {key: (folder / file).read_text() for key, file in files.items()
                     if (folder / file).is_file()}
        if not task.tests:
            result, _ = validate(task, submitted)
            return result
        if any(x == "edits" for x in task.targets.values()):
            result, _ = validate(task, {}, prior_files=submitted)
        else:
            result, _ = validate(task, submitted)
        return result

    return prompt, task.fixtures, score


def analytics(seed, coupled):
    rng = random.Random(seed)
    names = ("amber", "bay", "cedar", "dune", "elm", "fen", "glen", "harbor")
    rows, expected = {}, {}
    carry = 41
    for name in names:
        rows[name] = [[rng.randint(-160, 300), rng.choice(("ok", "hold", "void"))] for _ in range(38)]
        kept = [value for value, status in rows[name] if status != "void"]
        sorted_values = sorted(kept)
        mid = len(kept) // 2
        twice_median = 2 * sorted_values[mid] if len(kept) % 2 else sum(sorted_values[mid-1:mid+1])
        high = sum(2 * v > twice_median for v in kept)
        values = dict(two_median=twice_median, sum=sum(kept), high=high, held=sum(s == "hold" for _, s in rows[name]))
        if coupled:
            carry = (7 * carry + values["sum"] + 3 * high) % 197
            values["carry"] = carry
        expected[name] = values
    instructions = (
        "Audit the district transactions. Each district's file data/NAME.json contains [integer, status] pairs. "
        "Ignore void rows. For each district write NAME.json, a bare JSON object with integer fields: "
        "two_median (exactly twice the arithmetic median), sum (total of retained integers), "
        "high (retained count strictly above the median), held (count with hold status). Include every district. "
        "District order is " + ", ".join(names) + "."
    )
    if coupled:
        instructions += (" Each output must also include carry. Start carry at 41, and for each district in that order "
                         "set carry to (7 * prior carry + sum + 3 * high) modulo 197.")
    files = {f"data/{k}.json": json.dumps(v) for k, v in rows.items()}

    def score(folder):
        checks = {}
        for name, truth in expected.items():
            try:
                candidate = json.loads((folder / f"{name}.json").read_text())
            except (OSError, ValueError):
                candidate = None
            checks[name] = candidate == truth
        return dict(checks=checks, success=all(checks.values()))

    return instructions, files, score


def transforms(seed):
    rng = random.Random(seed)
    names = ("calendar_view", "customer_view", "status_view", "region_view",
             "carrier_view", "invoice_view", "agent_view", "audit_view")
    labels = ["month", "customer", "status", "region", "carrier", "invoice", "agent", "reason"]
    features = list(zip(names, labels, rng.sample(range(7, 36), len(names)), strict=True))
    prompt = (
        "Implement a shipment reporting package using only the Python standard library. Data is a list of dictionaries. "
        "Each module below owns an independent view. In every module implement report(rows) -> list[dict]. "
        "Keep rows whose flag is exactly 'active' and whose units is an integer strictly above the view threshold. "
        "Bool is invalid as units. Group retained rows by the named key after stripping and casefolding string keys. "
        "Ignore missing, non-string or empty group keys. For each group emit {'key': normalized group key, "
        "'count': number of rows, 'units': sum, 'min': smallest units, 'max': largest units, "
        "'members': sorted list of distinct valid IDs}. An ID is a nonempty string stripped of whitespace and "
        "kept in its original case. Ignore invalid IDs but still count the row. Sort records by units descending, "
        "then key ascending. Each module must also provide merge(left, right), which merges two existing reports "
        "by key using the same sort order, sums counts and units, combines min/max and deduplicates members. "
        "Provide example usage in docstrings. Do not mutate the input rows or reports. "
        "Module name, field, threshold: "
        + ", ".join(f"{n}.py: {k}, {t}" for n, k, t in features)
        + ". You may factor shared logic into an additional module."
    )
    test = """import copy, importlib, random, unittest
class Views(unittest.TestCase):
    def test_views(self):
        for name, key, threshold in FEATURES:
            with self.subTest(module=name):
                m = importlib.import_module(name)
                data = [dict(flag='active', units=threshold + i, id=' ' + str(i) + ' ', **{key: group})
                        for group in (' A ', 'a', 'b') for i in (-1,0,1,2,3)]
                data += [{key:'bad', 'flag':'active', 'units':True},
                         {key:'bad', 'flag':'hold', 'units':1000}]
                before = copy.deepcopy(data)
                def row(k, n):
                    return dict(key=k,count=3*n,units=(3*threshold+6)*n,
                                min=threshold+1,max=threshold+3,members=['1','2','3'])
                expected = [row('a',2),row('b',1)]
                self.assertEqual(m.report(data), expected)
                left = m.report(data[:5])
                right = m.report(data[5:])
                batches = copy.deepcopy((left,right))
                self.assertEqual(m.merge(left,right),expected)
                self.assertEqual((left,right),batches)
                self.assertEqual(data,before)
if __name__ == '__main__': unittest.main(verbosity=2)
"""
    def score(folder):
        from tasks import Task
        targets = {name + ".py": "write" for name in names}
        files = {p.name:p.read_text() for p in folder.glob("*.py")}
        task = Task("", targets, tests="FEATURES = " + repr(features) + "\n" + test)
        grade, _ = validate(task, {}, prior_files=files)
        return grade

    return prompt, {}, score



def briefings(domain, seed):
    rng = random.Random(seed)
    districts = ("ridge", "quay", "market", "field", "bridge", "orchard", "mill", "heath")
    problems = (("delayed replacement", "missing inventory", "label mismatch", "route closure"),
                ("supplier delay", "unavailable vehicle", "damaged carton", "duplicate pickup"))
    problems = problems[seed % 2]
    facts = {name: {"code": f"OPS-{rng.randint(100, 990)}", "window": rng.randint(12, 48),
                    "capacity": rng.randint(40, 160), "risk": rng.choice(problems)}
             for name in districts}
    prompt = (f"Write a practical response handbook for a fictional {domain}. Deliver eight independent "
              "district chapters as NAME.md, one for each district below. Each chapter must have 280–420 words "
              "and these four Markdown headings in order: 'Intake', 'Normal workflow', 'Exception', 'Handoff'. "
              "Make the normal workflow concrete, give an actionable response to the district risk, and specify "
              "what records the next shift should receive. Use the given district risk phrase verbatim once. Include the exact operations code, capacity and time "
              "window in hours. Close each chapter with a one-sentence escalation instruction explicitly mentioning "
              "the duty lead. Do not add a generic introduction or depend on another chapter being present. "
              "Use these exact lowercase paths: " + ", ".join(f"{name}.md" for name in districts) + ".\n"
              "District facts:\n" + "\n".join(f"{k}: {v['code']}, {v['capacity']} units, {v['window']} hours, {v['risk']}"
                                                for k,v in facts.items()))

    def score(folder):
        import re
        checks = {}
        for name, fact in facts.items():
            file = folder / f"{name}.md"
            text = file.read_text() if file.is_file() else ""
            headings = re.findall(r"^#+\s+(.+)$", text, flags=re.M)
            names = ("intake", "normal workflow", "exception", "handoff")
            relevant = [h.strip().casefold() for h in headings if h.strip().casefold() in names]
            words = re.findall(r"\b[\w’-]+\b", text)
            checks[name] = bool(280 <= len(words) <= 420 and relevant == list(names)
                                and all(str(v).casefold() in text.casefold() for v in fact.values())
                                and "duty lead" in text.rstrip().splitlines()[-1].casefold())
        return dict(success=all(checks.values()), checks=checks)

    return prompt, {}, score




def public_chapter_errors(prompt, file, content):
    import re
    if not isinstance(content, str):
        return ["emit a text content value"]
    header = next((line for line in prompt.splitlines() if line.startswith(Path(file).stem + ": ")), "")
    if not header:
        return ["choose an exact filename from the prompt"]
    code, capacity, window, risk = header.partition(": ")[2].split(", ")
    names = ["intake", "normal workflow", "exception", "handoff"]
    headings = [h.strip().casefold() for h in re.findall(r"^#+\s+(.+)$", content, flags=re.M)]
    errors = []
    words = len(re.findall(r"\b[\w’-]+\b", content))
    if not 280 <= words <= 420:
        errors.append(f"the chapter has {words} words, aim for 320")
    if [h for h in headings if h in names] != names:
        errors.append("use Intake, Normal workflow, Exception and Handoff in that order")
    for require in (code, capacity.split()[0], window.split()[0], risk):
        if require.casefold() not in content.casefold():
            errors.append(f"include the supplied value {require!r}")
    if not content.strip() or "duty lead" not in content.rstrip().splitlines()[-1].casefold():
        errors.append("finish with an escalation sentence that mentions the duty lead")
    return errors


def visible_briefing(seed):
    prompt, inputs, _ = briefings("regional ferry service", seed)
    prompt = prompt.replace("Deliver eight independent district chapters as NAME.md, one for each district below.",
                            "Put the eight independent chapters in your final reply. Start each with a level-one "
                            "Markdown heading containing only its district name. Use level-two headings within "
                            "the chapters.").replace("Use these exact lowercase paths: ridge.md, quay.md, market.md, "
                            "field.md, bridge.md, orchard.md, mill.md, heath.md.", "")
    districts = [line.partition(":")[0] for line in prompt.split("District facts:\n", 1)[1].splitlines()]

    def score(reply):
        import re
        parts = re.split(r"(?m)^# ([A-Za-z]+)[ \t]*$", reply)
        chapters = dict(zip((name.casefold() for name in parts[1::2]), parts[2::2]))
        checks = {name: not public_chapter_errors(prompt, f"{name}.md", chapters.get(name, ""))
                  for name in districts}
        order = [name.casefold() for name in parts[1::2]] == districts
        checks["chapter_order"] = order
        return dict(success=all(checks.values()), checks=checks)

    return prompt, inputs, score


def scope_brief(history, file):
    """Project the explicitly indexed facts of a ready prose work item."""
    system, task = history[:2]
    overview, marker, facts = task["content"].partition("\nDistrict facts:\n")
    name = Path(file).stem
    selected = [line for line in facts.splitlines() if line.startswith(name + ":")]
    if not marker or len(selected) != 1:
        return history
    return [system, dict(task, content=overview + marker + selected[0])]


def stateful(seed):
    rng = random.Random(seed)
    stages = [[rng.randint(1, 40) for _ in range(10)] for _ in range(5)]
    state = 13
    expected = []
    for stage in stages:
        for value in stage:
            state = (3 * state + value) % 97
        expected.append(state)
    files = {"initial.json": json.dumps({"state": 13, "values": stages[0]}),
             "_fixture.hidden": json.dumps(dict(stages=stages, expected=expected))}
    prompt = (
        "Process five sealed submissions in sequence. Read initial.json for the first initial state and ten values. "
        "For each value update state = (3 * state + value) modulo 97. Write the resulting integer to stage0.txt. "
        "Submit each stage for review. A correct submission unlocks the next ten values and confirms its starting state. "
        "Repeat through stage4.txt and obtain confirmation for the final stage. Each stage depends on the previous result."
    )

    def score(folder):
        passed = (folder / "_checkpoint.hidden").read_text() if (folder / "_checkpoint.hidden").exists() else "0"
        return dict(success=passed == "5", passed=int(passed))

    return prompt, files, score


def sequential_toolbox(env):
    from inference import function
    schema, execute = toolbox(env)
    hidden = json.loads((env.workspace / "_fixture.hidden").read_text())
    checkpoint = 0

    def advance(name, args):
        nonlocal checkpoint
        if name == "list_files":
            return "\n".join(line for line in execute(name, args).splitlines() if not line.endswith(".hidden"))
        if name != "advance":
            if name in ("read", "write", "edits") and Path(args["file"]).name.endswith(".hidden"):
                raise ValueError("hidden resource")
            return execute(name, args)
        stage = args["stage"]
        if stage != checkpoint or not 0 <= stage < 5:
            raise ValueError(f"expected stage {checkpoint}")
        content = (env.workspace / f"stage{stage}.txt").read_text()
        expected = hidden["expected"][stage]
        if int(content.strip()) != expected:
            return "Submission rejected. Recompute from the released stage values."
        checkpoint += 1
        (env.workspace / "_checkpoint.hidden").write_text(str(checkpoint))
        if checkpoint == 5:
            return "All five stages accepted."
        return json.dumps(dict(state=expected, values=hidden["stages"][checkpoint]))

    return [*schema, function("advance", "Submit a completed stage file for review and receive the next stage data, or final confirmation.",
                              {"stage": {"type": "integer"}})], advance


def toolbox(env):
    from direct_agent import FILE_TOOLS
    from inference import function
    string = {"type": "string"}
    tools = [function("read", "Read a named source file.", {"file": string}),
             function("list_files", "List all current resource names.", {}, []), *FILE_TOOLS]

    def execute(name, args):
        if name == "list_files":
            return "\n".join(str(f.relative_to(env.workspace)) for f in sorted(env.workspace.rglob("*")) if f.is_file())
        if name == "read":
            path = (env.workspace / args["file"]).resolve()
            if not path.is_relative_to(env.workspace):
                raise ValueError("invalid file")
            return path.read_text()
        return operation(env, name, args)[0]

    return tools, execute



BBH_REVISION = "9ee07bd481feebf959a6b59d61ea57bdcf30964d"
BBH_CATEGORIES = (
    "dyck_languages", "formal_fallacies", "logical_deduction_seven_objects",
    "multistep_arithmetic_two", "object_counting", "temporal_sequences",
    "tracking_shuffled_objects_seven_objects", "web_of_lies",
)


def bbh_examples(category, cache):
    from urllib.request import urlopen
    cache.mkdir(parents=True, exist_ok=True)
    local = cache / f"{category}.json"
    if not local.exists():
        uri = f"https://raw.githubusercontent.com/suzgunmirac/BIG-Bench-Hard/{BBH_REVISION}/bbh/{category}.json"
        with urlopen(uri, timeout=30) as response:
            local.write_bytes(response.read())
    return json.loads(local.read_text())["examples"]


def bbh_fixtures(cache):
    rng = random.Random(51049)
    cases = {}
    for category in BBH_CATEGORIES:
        data = bbh_examples(category, cache)
        indices = sorted(rng.sample(range(len(data)), 6))
        names = [f"answer-{index}.txt" for index in indices]
        prompt = ("Solve each of the following questions independently. In each named answer file put only the "
                  "answer matching the question's requested format. For lettered options, write the option letter in parentheses. "
                  "For literal labels such as valid or invalid, write the bare label. "
                  "Do not include explanation in an answer file.\n\n"
                  + "\n\n".join(f"{path}\n{data[idx]['input']}" for path, idx in zip(names, indices)))
        expected = {file:data[idx]["target"].strip() for file, idx in zip(names, indices)}

        def grade(folder, expected=expected):
            checks = {file:(folder / file).is_file() and (folder / file).read_text().strip() == answer
                      for file, answer in expected.items()}
            return dict(success=all(checks.values()), checks=checks)

        cases["bbh-" + category] = prompt, {}, grade
    return cases


def bbh_reply_fixtures(cache, *, synthesis=False, sealed=False, replication=False):
    groups = {
        "brief-reasoning": ("temporal_sequences", "object_counting", "web_of_lies", "multistep_arithmetic_two"),
        "constraint-reasoning": ("tracking_shuffled_objects_seven_objects", "logical_deduction_seven_objects",
                                 "dyck_languages", "formal_fallacies"),
    }
    if synthesis:
        group = ("temporal_sequences", "tracking_shuffled_objects_seven_objects",
                 "logical_deduction_seven_objects", "temporal_sequences")
        groups = {f"joint-decision-{i}": group for i in range(1, 5)}
    rng = random.Random(120448 if replication else 89261 if sealed else 27621 if synthesis else 38629)
    fixtures = {}
    title = re.compile(r"^\s*(?:#+\s+|\*{1,2})?Case\s+(\d+)\b", re.I)
    answer = re.compile(r"^\s*(?:[-*]\s+)?(?:\*{1,2})?Answer\s*:\s*(.*?)\s*$", re.I)

    def normalized(value, *, option=False):
        text = " ".join(value.replace("−", "-").strip(" *`").split()).casefold()
        if option and re.match(r"^\([a-z]\)(?: |$)", text) and len(re.findall(r"\([a-z]\)", text)) == 1:
            return text[:3]
        return text

    for name, categories in groups.items():
        examples = [rng.choice(bbh_examples(category, cache)) for category in categories]
        prompt = (
            "Give a short answer and a brief explanation for each case below. "
            "Use the case number as its heading and put the final answer on its own line as Answer: value. "
            "For multiple-choice questions give the option letter in parentheses on that line.\n\n"
            + "\n\n".join(f"Case {index}\n{example['input']}" for index, example in enumerate(examples, 1))
        )
        expected = [normalized(example["target"]) for example in examples]
        if synthesis:
            prompt += ("\n\nAfter all four answers, put the number of cases whose answer is (B) or (D) "
                       "on a separate line labeled Selected count: followed by a decimal integer.")

        def score(reply, expected=expected):
            current, actual, seen = None, {}, set()
            duplicate = False
            selected = []
            for line in reply.splitlines():
                aggregate = re.fullmatch(r"\s*(?:\*\*)?Selected count:(?:\*\*)?\s*(\d+)\s*", line, re.I)
                if aggregate:
                    selected.append(int(aggregate[1]))
                match = title.match(line)
                if match:
                    case = int(match[1])
                    duplicate |= case in seen
                    current = case if case not in seen else None
                    seen.add(case)
                    continue
                match = answer.fullmatch(line)
                if current is not None and match:
                    value = normalized(match[1], option=synthesis and 1 <= current <= len(expected)
                                       and re.fullmatch(r"\([a-z]\)", expected[current - 1]))
                    actual[current] = value if current not in actual or actual[current] == value else None
            checks = {str(index): actual.get(index) == value for index, value in enumerate(expected, 1)}
            checks["_accounted_cases"] = not duplicate and seen == set(range(1, len(expected) + 1))
            if synthesis:
                checks["_dependent_count"] = selected == [sum(value in {"(b)", "(d)"} for value in expected)]
            return dict(success=all(checks.values()), checks=checks)

        fixtures[name] = prompt, {}, score
    return fixtures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--encoder", type=Path)
    parser.add_argument("--provider", choices=("deepseek", "qwen-local"), default="deepseek")
    parser.add_argument("--file-continuation", action="store_true")
    parser.add_argument("--bundle-leaf", choices=("raw", "chat"), default="raw")
    parser.add_argument("--file-bundles-only", action="store_true",
                        help="Disable virtual Think/Speak for the local file-bundle experiment")
    parser.add_argument("--context", type=int, default=16384)
    parser.add_argument("--turns", type=int, default=22)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--token-budget", type=int, default=24000)
    parser.add_argument("--split", choices=("dev", "holdout", "bbh", "ready", "ready-holdout",
                                            "ready-checked", "unified", "short-dev", "short-holdout",
                                            "short-confirm", "short-replies", "short-wave15", "short-wave22", "short-wave24",
                                            "visible-dev", "visible-holdout", "bbh-replies", "reasoning-wave26", "bbh-ready-synthesis", "bbh-sealed-synthesis", "bbh-tail-synthesis"), default="dev")
    parser.add_argument("--modes", nargs="+", default=["normal", "branch-native", "branch-tool", "branch-hybrid"])
    parser.add_argument("--guided", action="store_true")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--bbh-cache", type=Path)
    parser.add_argument("--prompt-from", type=Path, help="Use the user message from an archived single-case trial")
    args = parser.parse_args()
    if args.provider == "deepseek" and args.encoder is None:
        parser.error("--encoder is required for DeepSeek")
    if args.provider != "qwen-local" and (args.file_continuation or args.file_bundles_only or
                                           any(mode.endswith(("+prefix", "+bundle", "+rolling", "+sections", "+continuation", "+route", "+codec", "+codec-serial", "+ready-think", "+ready-compose"))
                                               for mode in args.modes)):
        parser.error("selected continuation profile requires qwen-local")
    if min(args.context, args.turns, args.workers, args.token_budget, args.repeats) < 1:
        parser.error("trial limits must be positive")
    args.out.mkdir(parents=True)
    encoder = load_encoder(args.encoder) if args.encoder else None
    provider = None
    if args.provider == "qwen-local":
        from qwen_provider import LocalQwen
        provider = LocalQwen
    cases = ({**{name: artifact_fixture(name) for name in TASKS},
              "analytics-separate": analytics(17, False),
              "analytics-carry": analytics(71, True),
              "views": transforms(91), "stateful": stateful(193), "long-briefings": briefings("regional warehouse network", 71)} if args.split == "dev" else {
                  "analytics-separate-2": analytics(102, False),
                  "analytics-carry-2": analytics(103, True),
                  "views-2": transforms(104),
                  "views-3": transforms(999), "stateful-2": stateful(277), "long-briefings-2": briefings("regional lending network", 108)})
    if args.split == "unified":
        cases = {"visible-handbook": visible_briefing(1189),
                 "long-briefings": briefings("municipal ferry warehouse", 1193),
                 "views": transforms(1277), "analytics-carry": analytics(1249, True),
                 "stateful": stateful(1301), "targeted-edits": artifact_fixture("edits")}
    ready_scopes = {}
    ready_tail = ""
    visible_reply = args.split in ("short-replies", "visible-dev", "visible-holdout", "bbh-replies", "reasoning-wave26", "bbh-ready-synthesis", "bbh-sealed-synthesis", "bbh-tail-synthesis")
    if args.split == "short-confirm":
        from short_branch_confirm import cases as confirm_cases
        cases = confirm_cases()
    elif args.split == "short-wave24":
        from short_branch_wave24 import cases as wave24_cases
        cases = wave24_cases()
    elif args.split == "short-wave22":
        from short_branch_wave22 import cases as wave22_cases
        cases = wave22_cases()
    elif args.split == "short-wave15":
        from short_branch_wave15 import cases as wave15_cases
        cases = wave15_cases()
    elif args.split == "short-replies":
        from short_reply_dataset import cases as reply_cases
        cases = {name: (prompt, {}, grade) for name, (prompt, grade) in reply_cases().items()}
    elif args.split == "reasoning-wave26":
        from reasoning_wave26 import cases as reasoning_cases, ready_scopes as declared_scopes
        cases = {name: (prompt, {}, grade) for name, (prompt, grade) in reasoning_cases().items()}
        ready_scopes = declared_scopes()
    elif args.split in ("bbh-replies", "bbh-ready-synthesis", "bbh-sealed-synthesis", "bbh-tail-synthesis"):
        synthesis = args.split != "bbh-replies"
        cases = bbh_reply_fixtures(args.bbh_cache or args.out / "data", synthesis=synthesis,
                                   sealed=args.split == "bbh-sealed-synthesis",
                                   replication=args.split == "bbh-tail-synthesis")
        if synthesis:
            ready_scopes = {case: tuple(f"Case {i}" for i in range(1, 5)) for case in cases}
            ready_tail = "Selected count"
    elif visible_reply:
        from visible_sections_wave16 import cases as reply_cases
        cases = {name: (prompt, {}, grade)
                 for name, (prompt, grade) in reply_cases(args.split.removeprefix("visible-")).items()}
    elif args.split.startswith("short-"):
        from short_branch_dataset import cases as short_cases
        cases = short_cases(args.split.removeprefix("short-"))
    if args.split == "bbh":
        cases = bbh_fixtures(args.bbh_cache or args.out / "data")
    if args.split == "ready":
        cases = {f"ready-{seed}": briefings(domain, seed) for domain, seed in (
            ("neighborhood library consortium", 451), ("airport supply department", 525),
            ("regional a/v equipment service", 701))}
    if args.split == "ready-holdout":
        cases = {f"ready-{seed}": briefings(domain, seed) for domain, seed in (
            ("municipal equipment exchange", 703), ("regional museum logistics operation", 807),
            ("public archive supply network", 871))}
    if args.split == "ready-checked":
        cases = {f"ready-{seed}": briefings(domain, seed) for domain, seed in (
            ("county repair supply network", 913), ("regional performance equipment network", 1007),
            ("municipal transit field office", 1109))}
    if any(mode.startswith("tool-fast") for mode in args.modes) and args.split not in ("ready", "ready-holdout", "ready-checked"):
        parser.error("tool-fast is only defined for the ready prose cohorts")
    if args.cases:
        cases = {case: cases[case] for case in args.cases}
    if args.prompt_from:
        with gzip.open(args.prompt_from, "rt", encoding="utf-8") as stream:
            archived = json.load(stream)
        case = archived["task"]
        if set(cases) != {case}:
            parser.error("--prompt-from requires exactly the matching --cases entry")
        user = next(message for message in archived["agent"]["messages"] if message["role"] == "user")
        _, inputs, score = cases[case]
        cases[case] = user["content"], inputs, score
    rng = random.Random(8117)
    schedule = []
    for repeat in range(args.repeats):
        case_order = list(cases)
        rng.shuffle(case_order)
        for case in case_order:
            modes = args.modes.copy()
            rng.shuffle(modes)
            schedule.extend((repeat, case, mode) for mode in modes)
    config = vars(args) | dict(schedule=schedule, seed=8117)
    if ready_scopes:
        config["ready_scopes"] = ready_scopes
        if ready_tail:
            config["ready_tail"] = ready_tail
    if args.split in ("bbh-replies", "bbh-ready-synthesis", "bbh-sealed-synthesis", "bbh-tail-synthesis"):
        cache = args.bbh_cache or args.out / "data"
        config["benchmark_revision"] = BBH_REVISION
        config["benchmark_sha256"] = {name: sha256((cache / f"{name}.json").read_bytes()).hexdigest()
                                      for name in BBH_CATEGORIES}
    revision = subprocess_run(["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[1],
                              capture_output=True, text=True)
    config["revision"] = revision.stdout.strip() if revision.returncode == 0 else None
    if provider:
        from qwen_provider import MODEL, qwen_origins
        config.update(model=MODEL, reasoning_effort="low", logical_tokens_per_second=200,
                      endpoint=provider.origin + "/v1", endpoints=[origin + "/v1" for origin in qwen_origins()])
    from direct_agent import TURN_CAP
    config["turn_max_tokens"] = TURN_CAP
    config["tasks_sha256"] = {name: sha256(json.dumps((prompt, inputs), sort_keys=True).encode()).hexdigest()
                              for name, (prompt, inputs, _) in cases.items()}
    files = [Path(__file__), Path(__file__).with_name("run_progress.py"), Path(__file__).with_name("direct_agent.py"), Path(__file__).with_name("dsml_runtime.py"),
             Path(__file__).with_name("unified_branch.py"), args.encoder]
    files += [Path(__file__).with_name(name) for name in ("qwen_provider.py", "qwen_turn_fork.py", "qwen_file_codec.py")]
    files += [Path(__file__).with_name(name) for name in ("swe_agent.py", "tool_arguments.py")]
    files += [Path(__file__).resolve().parents[1] / "inference.py"]
    if args.split == "short-confirm":
        files.append(Path(__file__).with_name("short_branch_confirm.py"))
    elif args.split == "short-wave24":
        files.append(Path(__file__).with_name("short_branch_wave24.py"))
    elif args.split == "short-wave22":
        files.append(Path(__file__).with_name("short_branch_wave22.py"))
    elif args.split == "short-wave15":
        files.append(Path(__file__).with_name("short_branch_wave15.py"))
    elif args.split == "short-replies":
        files.append(Path(__file__).with_name("short_reply_dataset.py"))
    elif args.split == "reasoning-wave26":
        files.append(Path(__file__).with_name("reasoning_wave26.py"))
    elif args.split in ("visible-dev", "visible-holdout"):
        files.append(Path(__file__).with_name("visible_sections_wave16.py"))
    elif args.split.startswith("short-"):
        files.append(Path(__file__).with_name("short_branch_dataset.py"))
    config["sha256"] = {p.name:sha256(p.read_bytes()).hexdigest() for p in files if p is not None}
    (args.out / "config.json").write_text(json.dumps(config, indent=2, default=str))
    def evaluate(job):
        repeat, case, mode = job
        prompt, inputs, score = cases[case]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for file, content in inputs.items():
                path = root / file
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text(content)
            environment = SimpleNamespace(workspace=root, cwd="/app")
            fixture_tools = sequential_toolbox if case.startswith("stateful") else toolbox
            if visible_reply:
                fixture_tools = lambda _: ([], None)
            certified = mode in ("branch-tool+ready-think", "branch-tool+ready-compose")
            scopes = ready_scopes.get(case, ()) if certified else ()
            engine = mode.partition("+")[0] if mode.startswith(("branch-", "normal+")) else mode.partition("-")[0]
            if certified and (not scopes or (mode.endswith("+ready-compose") and not ready_tail)):
                engine = "normal"
            adapter = (lambda trace: provider(trace, context=args.context,
                       file_continuation=args.file_continuation or mode.endswith("+prefix"),
                       file_bundle=mode.endswith("+bundle"),
                       virtual_branches=not args.file_bundles_only, bundle_leaf=args.bundle_leaf,
                       native_rolling=mode in ("branch-native+rolling", "branch-native+codec", "branch-native+codec-serial"),
                       encoded_writes=mode.endswith(("+codec", "+codec-serial", "+ready-think", "+ready-compose")),
                       serial_leaves=mode.endswith("+codec-serial"), reply_bundle=mode.endswith("+sections"),
                       serial_completion=mode in ("normal+continuation", "normal+codec"),
                       reply_router=mode == "branch-tool+route", ready_thoughts=scopes,
                       ready_reply_tail=ready_tail if mode.endswith("+ready-compose") else "")) if provider else None
            result = run(prompt, environment, engine, encoder, turns=args.turns, seconds=260,
                         provider=adapter, token_budget=args.token_budget,
                         system_prompt="Answer the task." if visible_reply else SYSTEM,
                         guided=args.guided or (engine != mode and "+" not in mode), lean=mode.endswith("-lean"),
                         fast=mode.startswith("tool-fast"),
                         branch_scope=scope_brief if mode.endswith(("-scoped", "-checked")) else None,
                         branch_validator=(lambda file, value: public_chapter_errors(prompt, file, value))
                         if mode.endswith("-checked") else None, toolbox=fixture_tools)
            final = next((entry["content"] for entry in reversed(result["messages"])
                          if entry["role"] == "assistant" and not entry.get("tool_calls")), "") or ""
            grade = score(final) if case == "visible-handbook" or visible_reply else score(root)
            outputs, binary_outputs = {}, {}
            for path in root.rglob("*"):
                if path.is_file() and not path.name.endswith(".hidden"):
                    name = path.relative_to(root).as_posix()
                    data = path.read_bytes()
                    try:
                        content = data.decode("utf-8")
                    except UnicodeDecodeError:
                        binary_outputs[name] = b64encode(data).decode("ascii")
                        continue
                    if content != inputs.get(name):
                        outputs[name] = content
        counts = Counter(e["event"] for e in result["events"])
        name = f"{case}.{repeat}.{mode}.json.gz"
        row = dict(task=case, repeat=repeat, mode=mode, success=grade["success"],
                   agent_seconds=result["seconds"], forks=counts["fork"], joins=counts["join"],
                   protocol_errors=counts["protocol_error"], end=result["end"], trace=name)
        if provider:
            row["logical_seconds"] = result["logical_seconds"]
        with gzip.open(args.out / name, "wt", encoding="utf-8") as stream:
            json.dump(row | dict(agent=result, grade=grade, outputs=outputs, binary_outputs=binary_outputs),
                      stream, ensure_ascii=False)
        return row

    from run_progress import RunProgress
    endpoint_snapshot = dict
    if provider:
        from qwen_provider import POOL
        origins = qwen_origins()

        def endpoint_snapshot():
            return POOL.snapshot(origins)

    progress = RunProgress(args.out / "live.json", schedule, endpoint_snapshot)
    with (args.out / "trials.jsonl").open("x") as records, progress.monitor(), \
            ThreadPoolExecutor(max_workers=args.workers) as pool:
        for future in as_completed([pool.submit(progress.evaluate, evaluate, job) for job in schedule]):
            row = future.result()
            records.write(json.dumps(row) + "\n")
            records.flush()
            print(row, flush=True)


if __name__ == "__main__":
    main()
