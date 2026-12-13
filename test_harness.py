import json
from unittest import TestCase

from bench import ProtocolError, decode, validate
from inference import collect_stream, message
from local_tool import DATA, identify
from native import NativeRun, Scanner
from reconstruct import render, unfold
from tasks import EDITS, SOFTWARE


class PrefixFixture:
    def __init__(self):
        self.seen = {}

    def chat(self, label, messages, **kwargs):
        prefix = messages[-1]["content"]
        self.seen[label] = prefix
        if not prefix:
            text = "A:<fork/> B:<fork/><join/> discarded root tail"
        elif prefix.endswith('A:<fork>'):
            text = "a.1:<fork/><join/> discarded child tail"
        elif prefix.endswith('a.1:<fork depth-limit="reached">'):
            text = "leaf</fork> discarded leaf tail"
        elif prefix.endswith("leaf\n<joined/>"):
            text = " a end</fork>"
        elif prefix.endswith("B:<fork>"):
            text = "bee</fork>"
        elif prefix.endswith("bee\n<joined/>"):
            text = " root end"
        else:
            raise AssertionError(prefix)
        for char in text:
            kwargs["on_delta"]({"content": char})
        return {"choices": [{"message": message("assistant", text), "finish_reason": "stop"}]}


class HarnessTests(TestCase):
    def test_incremental_scanner(self):
        events = []
        scanner = Scanner(lambda x: events.append(x) if x else None,
                          lambda x: (events.append(x), x != "<join/>")[1])
        for chunk in ("text <fo", "x <for", "k/>A<jo", "in/> unobserved"):
            scanner.feed(chunk)
        scanner.finish()
        self.assertEqual("".join(events), "text <fox <fork/>A<join/>")

    def test_recursion_isolation_and_join(self):
        for schedule in ("serial", "parallel"):
            api = PrefixFixture()
            run = NativeRun(api, [], [], channel="content", schedule=schedule, max_depth=2)
            reconstructed, _ = run.run()
            self.assertEqual(reconstructed, "A:a.1:leaf\n a end B:bee\n root end")
            self.assertIn("A:<fork/> B:<fork>", api.seen.values())
            self.assertIn("A:a.1:leaf\n a end B:bee\n<joined/>", api.seen.values())
            self.assertTrue(all("discarded" not in prefix for prefix in api.seen.values()))

    def test_depth_violation_leaves_no_output(self):
        api = PrefixFixture()
        original = api.chat

        def violate(label, messages, **kwargs):
            if messages[-1]["content"].endswith('depth-limit="reached">'):
                kwargs["on_delta"]({"content": "<fork/>"})
                return {"choices": [{"message": message("assistant", "<fork/>"), "finish_reason": "stop"}]}
            return original(label, messages, **kwargs)
        api.chat = violate
        run = NativeRun(api, [], [], channel="content", schedule="parallel")
        with self.assertRaisesRegex(ProtocolError, "fork limit violated"):
            run.run()

    def test_typed_edits_round_trip_and_bad_replacement(self):
        edits = [{"from": "minutes * 60", "to": "minutes / 60"}]
        outputs = {"units.py": edits}
        target, content = decode(EDITS, "edits", {"file": "units.py", "content": edits})
        self.assertEqual((target, content), ("units.py", edits))
        folded, stored = render(EDITS, outputs, fold=True)
        unfolded = unfold(EDITS, folded, stored)
        self.assertEqual(unfolded, render(EDITS, outputs))
        args = json.loads(unfolded["tool_calls"][0]["function"]["arguments"])
        self.assertEqual(args["content"], edits)
        bad = {"units.py": edits + [{"from": "missing", "to": "x"}]}
        score, files = validate(EDITS, bad)
        self.assertFalse(score["success"])
        self.assertIsNone(files)

    def test_local_stop_at_validated_tool_boundary(self):
        self.assertEqual(identify('write({"file":"note.txt"', DATA), ("write", "note.txt"))
        for value in ('arbitrary text with a content delimiter', 'write({"file":"sign.txt"',
                      'write({"file":"note.txt","other":"value"'):
            with self.assertRaises(ProtocolError):
                identify(value, DATA)

    def test_stream_tool_arguments(self):
        chunks = [
            (0.1, {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "id": "a", "function": {"name": "write", "arguments": '{"file":"'}}]}}]}),
            (0.2, {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "function": {"arguments": 'a.py","content":"x"}'}}]},
                "finish_reason": "tool_calls"}]}),
            (0.3, {"choices": [], "usage": {"completion_tokens": 13}}),
        ]
        result = collect_stream(chunks)
        args = result["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]
        self.assertEqual(json.loads(args), {"file": "a.py", "content": "x"})
        self.assertEqual(result["usage"], {"completion_tokens": 13})

    def test_acceptance_suites_compile(self):
        for task in (SOFTWARE, EDITS):
            compile(task.tests, "acceptance", "exec")
