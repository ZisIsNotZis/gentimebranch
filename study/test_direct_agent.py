"""Replay the exact variants seen at hosted nonstream boundaries."""
import json
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from direct_agent import argument_value, next_content, legacy_prefix_turn, unpack
from dsml_probe import END_CALLS, END_INVOKE, END_PARAMETER, OPEN, boundary
from inference import InferenceError


class DirectAgent(unittest.TestCase):
    def test_stop_prefix_stripped_by_server(self):
        truncated = boundary("write", "example.txt", string=True).rsplit(" name=", 1)[0]
        self.assertEqual(next_content(OPEN + "\n" + truncated),
                         ("write", "example.txt", ' name="content" string="true">'))
        self.assertIsNone(next_content("plain text" + truncated))

    def test_retained_parameter_closer(self):
        tail = "</｜｜DSML｜｜ parameter>\n</｜｜DSML｜｜ invoke>\n</｜｜DSML｜｜ calls>"
        self.assertEqual(argument_value("41\n" + tail, "write"), "41\n")
        self.assertEqual(argument_value("[]" + tail, "edits"), "[]")
        self.assertEqual(argument_value("[]", "edits"), "[]")
        with self.assertRaises(InferenceError):
            argument_value("[] stray data", "edits")

    def test_implicit_boundary_retains_planning(self):
        text = "Reason." + OPEN + "\n" + boundary("write", "example.txt", string=True)
        text += "contents" + END_PARAMETER + "\n" + END_INVOKE + "\n" + END_CALLS
        result, kind = unpack(text)
        self.assertEqual(kind, "tool-opener")
        self.assertEqual(result["reasoning_content"], "Reason.")
        self.assertEqual(len(result["tool_calls"]), 1)

    def test_discovered_continuations_overlap_and_commit_in_order(self):
        both_started = Barrier(2)

        def without_stop(file):
            return boundary("write", file, string=True).rsplit(" name=", 1)[0]

        payloads = {
            "parent:0:0": "Decisions.</think>" + OPEN + "\n" + without_stop("a.txt"),
            "parent:0:1": without_stop("b.txt"),
            "parent:0:2": END_CALLS,
        }

        def completion(api, label, prefix, cap, stops=None):
            if label.startswith("arg:"):
                both_started.wait(timeout=2)
                return label.rsplit(":", 1)[1]
            return payloads[label]

        events = []
        encoder = SimpleNamespace(encode_messages=lambda *args, **kwargs: "root")
        with patch("direct_agent.complete_from_prefix", side_effect=completion):
            result, kind = legacy_prefix_turn(None, encoder, [{"role": "system"}], [], "auto", events, 0)

        self.assertEqual(kind, "explicit")
        calls = [json.loads(c["function"]["arguments"]) for c in result["tool_calls"]]
        self.assertEqual(calls, [{"file": name, "content": name} for name in ("a.txt", "b.txt")])
        self.assertEqual(events[-1]["files"], ["a.txt", "b.txt"])

    def test_generated_next_user_turn_does_not_schedule_a_new_leaf(self):
        from direct_agent import end_of_current_turn, restore_call_close
        blocks = OPEN + "\n" + boundary("write", "a.txt", string=True)
        blocks += "alpha" + END_PARAMETER + "\n" + END_INVOKE + "\n"
        emitted = blocks + END_CALLS + "<｜end▁of▁sentence｜><｜User｜><tool_result>fabricated</tool_result>"
        self.assertEqual(end_of_current_turn(emitted), blocks + END_CALLS)
        self.assertEqual(restore_call_close(blocks), blocks + END_CALLS)
        reply, _ = unpack(end_of_current_turn(emitted))
        self.assertEqual(len(reply["tool_calls"]), 1)

    def test_deferred_planner_body_is_discarded(self):
        from direct_agent import deferred_turn
        from swe_agent import tool_message
        declared = {"role":"assistant", "content":"", "reasoning_content":"Plan",
                    "tool_calls":[tool_message("write", {"file":"a.txt","content":"wrong phase"})]}
        filled = {"role":"assistant", "content":"",
                  "tool_calls":[tool_message("write", {"file":"a.txt","content":"from the leaf"})]}
        events = []
        with patch("direct_agent.response", side_effect=(declared,filled)):
            result = deferred_turn(None, [], [], {"write":{}}, events, 0)
        self.assertEqual(json.loads(result["tool_calls"][0]["function"]["arguments"])["content"], "from the leaf")
        self.assertEqual(events[0]["event"], "discarded_planner_content")
        self.assertIn("wrong phase", declared["tool_calls"][0]["function"]["arguments"])

    def test_ready_scope_preserves_only_declared_public_row(self):
        from direct_workloads import scope_brief
        original = [{"role":"system","content":"Scope"},
                    {"role":"user","content":"Shared plan\nDistrict facts:\na: one\nb: two"},
                    {"role":"assistant","content":"Ancillary"}]
        result = scope_brief(original, "b.md")
        self.assertEqual(result[1]["content"], "Shared plan\nDistrict facts:\nb: two")
        self.assertIn("a: one", original[1]["content"])
        self.assertIs(scope_brief(original, "unknown.md"), original)

    def test_public_check_retries_only_the_failing_leaf(self):
        from direct_agent import deferred_turn
        from swe_agent import tool_message

        def write(file, content=None):
            args = {"file":file}
            if content is not None:
                args["content"] = content
            return tool_message("write", args)

        calls = []
        def reply(api, label, *args, **kwargs):
            calls.append(label)
            if label == "declare:0":
                return {"role":"assistant", "tool_calls":[write("a.txt"), write("b.txt")]}
            if label == "defer:0:a.txt":
                return {"tool_calls":[write("a.txt", "incomplete")]}
            return {"tool_calls":[write(label.split(":")[2], "valid")]}

        events = []
        with patch("direct_agent.response", side_effect=reply):
            output = deferred_turn(None, [], [], {"write":{}}, events, 0,
                                   branch_validator=lambda file, value: ["public error"] if value != "valid" else [])
        self.assertEqual(len(output["tool_calls"]), 2)
        self.assertIn("defer:0:a.txt:repair1", calls)
        self.assertNotIn("defer:0:b.txt:repair1", calls)
        self.assertEqual([e["file"] for e in events if e["event"] == "public_check_failed"], ["a.txt"])

    def test_large_read_is_clipped_rather_than_rejected(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from direct_agent import workspace_tools
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "lines.txt").write_text("value\n"*900)
            _, execute = workspace_tools(SimpleNamespace(workspace=root, cwd="/app"))
            output = execute("read", {"file":"lines.txt","start":101,"lines":650})
        self.assertEqual(output.count("value\n"),500)
        self.assertIn("use another range",output)

    def test_workspace_search_matches_alternation(self):
        from pathlib import Path
        from subprocess import run
        from tempfile import TemporaryDirectory
        from direct_agent import workspace_tools

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "example.txt").write_text("source\ntarget\nother\n")

            def run_argv(argv):
                result = run(argv, cwd=root, capture_output=True, text=True, check=False)
                return dict(code=result.returncode, stdout=result.stdout)

            _, execute = workspace_tools(SimpleNamespace(workspace=root, cwd="/app", run_argv=run_argv))
            for tracked in (False, True):
                if tracked:
                    run(["git", "init", "--quiet"], cwd=root, check=True)
                    run(["git", "add", "example.txt"], cwd=root, check=True)
                with self.subTest(tracked=tracked):
                    output = json.loads(execute("search", {"pattern": "^(source|target)$"}))
                    self.assertEqual(output["code"], 0)
                    self.assertEqual([line.split(":", 1)[1] for line in output["stdout"].splitlines()],
                                     ["1:source", "2:target"])
