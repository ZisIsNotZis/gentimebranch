import json
from time import perf_counter
import unittest
from unittest.mock import patch

from direct_agent import FILE_TOOLS, SYSTEM
from inference import InferenceError, message
from swe_agent import tool_message
from unified_branch import Depth, PENDING, UnifiedTurn, controls, tool_views


class UnifiedBranch(unittest.TestCase):
    def test_scoped_reply_keeps_only_the_unambiguous_declared_body(self):
        from unified_branch import scoped_reply_body

        headings = ["East", "West", "North"]
        text = "East: an unrelated answer\n\n**West body:**\nCorrect local text.\n\n## North\nExtra."
        self.assertEqual(scoped_reply_body(text, "West", headings), "Correct local text.")
        self.assertEqual(scoped_reply_body("Unheaded text.", "West", headings), "Unheaded text.")
        with_tail = "West is ready.\n\nSummary: stale local synthesis"
        self.assertEqual(scoped_reply_body(with_tail, "West", headings, "Summary"), "West is ready.")
        self.assertEqual(scoped_reply_body("## West\n" + with_tail, "West", headings, "Summary"), "West is ready.")
        literal = "Description:\n```\nSummary: literal text\n```"
        self.assertEqual(scoped_reply_body(literal, "West", headings, "Summary"), literal)
        with self.assertRaises(InferenceError):
            scoped_reply_body(text, "Other", headings)
        with self.assertRaises(InferenceError):
            scoped_reply_body("West: 1\nWest: 2", "West", headings)


    def test_certified_reply_synthesis_only_appends_the_remaining_part(self):
        from qwen_provider import LocalQwen

        history = [message("system", "Answer."), message("user", "Explain A and B, then choose.")]
        turn = UnifiedTurn(LocalQwen([], ready_thoughts=("A", "B"), ready_reply_tail="Decision"),
                           None, history, [], "branch-tool", [], 0, perf_counter() + 10, "/app")
        draft = "## A\nA is ready.\n\n## B\nB is ready."
        with patch.object(turn, "reply_batch", return_value=draft), \
                patch("unified_branch.response", return_value=message("assistant", "Decision: both.")) as tail:
            result = turn.run()
        self.assertEqual(result["content"], draft + "\n\nDecision: both.")
        self.assertEqual(tail.call_args.args[2][:-1], history)
        self.assertIn(draft, tail.call_args.args[2][-1]["content"])
        self.assertEqual(tail.call_args.args[3], [])

    def test_certified_checks_join_inside_native_reasoning_in_declaration_order(self):
        from qwen_provider import LocalQwen

        history = [message("system", "Answer."), message("user", "Check A and B, then decide.")]
        scopes = ("Check A", "Check B")
        events = []
        turn = UnifiedTurn(LocalQwen([], ready_thoughts=scopes), None, history, [], "branch-tool",
                           events, 0, perf_counter() + 10, "/app")
        with patch.object(turn, "section_text", side_effect=lambda scope, *_: scope[-1] + " passes."), \
                patch.object(turn, "complete_prefix", return_value="Both pass.</think>Approved.") as join:
            result = turn.run()
        prefix = join.call_args.args[3]
        self.assertLess(prefix.index("A passes."), prefix.index("B passes."))
        self.assertEqual(join.call_args.args[1], history)
        self.assertEqual(result["content"], "Approved.")
        self.assertEqual(events[-1]["kind"], "ready-think")
        self.assertEqual(events[-1]["count"], 2)

    def test_logical_generation_uses_the_nested_critical_path(self):
        from qwen_provider import LocalQwen

        turn = self.make_turn()
        turn.api = LocalQwen([])
        turn.api.ticks = 120

        def generate(tokens):
            turn.api.ticks += tokens
            return tokens

        self.assertEqual(turn.wave([10, 50, 20], generate, "content"), [10, 50, 20])
        self.assertEqual(turn.api.ticks, 170)

        def nested(tokens):
            turn.wave([tokens, 10], generate, "nested")
            return generate(20)

        turn.wave([40, 20], nested, "content")
        self.assertEqual(turn.api.ticks, 230)

    def test_qwen_prefix_decodes_native_tool_arguments(self):
        from qwen_provider import LocalQwen

        text = ("Plan.</think><tool_call>\n<function=write>\n"
                "<parameter=file>\na.txt\n</parameter>\n"
                "<parameter=content>\n42\n</parameter>\n</function>\n</tool_call>")
        reply, boundary = LocalQwen([]).decode_prefix(text, FILE_TOOLS)
        self.assertEqual(boundary, "explicit")
        self.assertEqual(reply["reasoning_content"], "Plan.")
        self.assertEqual(json.loads(reply["tool_calls"][0]["function"]["arguments"]),
                         {"file": "a.txt", "content": "42"})

    def test_qwen_file_continuation_requires_the_parameter_stop(self):
        from qwen_provider import LocalQwen

        api = LocalQwen([])
        response = {"choices": [{"text": "42\n", "stop_reason": "</parameter>"}]}
        with patch.object(api, "render", return_value="template"), \
                patch.object(api, "generate", return_value=response) as generate:
            result = api.file_content("test", [], [FILE_TOOLS[0]], "write", "a.txt")
            self.assertEqual(result, {"file": "a.txt", "content": "42"})
            self.assertTrue(generate.call_args.args[-1].endswith("<parameter=content>\n"))
            api.continue_file("leaf", [], [FILE_TOOLS[0]], "write", "a.txt", "Keep UTC.", "Proceed.")
            prefix = generate.call_args.args[-1]
            self.assertIn("templateKeep UTC.</think>Proceed.<tool_call>", prefix)
            self.assertEqual(prefix.count("<tool_call>"), 1)
            response["choices"][0]["stop_reason"] = "<|im_end|>"
            with self.assertRaises(InferenceError):
                api.file_content("test", [], [FILE_TOOLS[0]], "write", "a.txt")

    def test_file_bundle_uses_declared_shared_facts_and_keeps_direct_edits(self):
        from qwen_provider import LocalQwen

        turn = self.make_turn()
        turn.api = LocalQwen([], file_bundle=True)
        bundle = tool_message("complete_files", {"write_paths": ["a.txt", "b.txt"], "shared": "Use LF."})
        local = tool_message("write", {"file": "local.txt", "content": "direct"})
        initial = message("assistant", "", reasoning_content="Tentative scratch", tool_calls=[bundle, local])
        with patch("unified_branch.response", return_value=initial) as response, \
                patch.object(turn.api, "continue_file", side_effect=lambda label, history, schema, name, file, *_: {"file": file, "content": "filled"}) as leaf:
            result = turn.run()
        self.assertEqual([item["function"]["name"] for item in result["tool_calls"]], ["write"] * 3)
        self.assertEqual(json.loads(result["tool_calls"][-1]["function"]["arguments"])["content"], "direct")
        self.assertEqual(leaf.call_count, 2)
        self.assertTrue(all("Tentative scratch\n\nUse LF." == call.args[5]
                            for call in leaf.call_args_list))
        self.assertIn("complete_files", [tool["function"]["name"] for tool in response.call_args.args[3]])
        with self.assertRaises(InferenceError):
            turn.bundle_calls([bundle, tool_message("write", {"file": "/app/a.txt", "content": "overlap"})])

    def test_file_only_profile_keeps_full_tools_and_hides_virtual_tools(self):
        from qwen_provider import LocalQwen

        turn = UnifiedTurn(LocalQwen([], file_bundle=True, virtual_branches=False), None,
                           [message("system", SYSTEM)], FILE_TOOLS, "branch-tool",
                           [], 0, perf_counter() + 10, "/app")
        with patch("unified_branch.response", return_value=message("assistant", "Done")) as response:
            self.assertEqual(turn.run()["content"], "Done")
        visible = {tool["function"]["name"]: tool for tool in response.call_args.args[3]}
        self.assertEqual(set(visible), {"write", "edits", "complete_files"})
        self.assertIn("content", visible["write"]["function"]["parameters"]["required"])

    def test_focused_local_leaf_keeps_low_effort_tool_transport(self):
        from qwen_provider import LocalQwen

        api = LocalQwen([], file_bundle=True, bundle_leaf="chat")
        call = tool_message("write", {"file": "a.txt", "content": "42"})
        reply = message("assistant", "", tool_calls=[call])
        with patch.object(api, "chat", return_value={"choices": [
            {"finish_reason": "tool_calls", "message": reply}
        ]}) as chat:
            self.assertEqual(api.focused_file_call("leaf", [], [FILE_TOOLS[0]], "write", 300), reply)
        self.assertFalse(api.file_continuation)
        self.assertEqual(chat.call_args.kwargs["tool_choice"]["function"]["name"], "write")
        self.assertNotIn("enum", chat.call_args.kwargs["tools"][0]["function"]["parameters"]["properties"]["file"])

    def test_reply_bundle_preserves_order_without_sibling_markers(self):
        from qwen_provider import LocalQwen

        turn = UnifiedTurn(LocalQwen([], reply_bundle=True), None,
                           [message("system", "Answer the task.")], [], "branch-tool",
                           [], 0, perf_counter() + 10, "/app")
        call = tool_message("complete_sections", {"headings": ["A", "B"]})
        with patch("unified_branch.response", return_value=message("assistant", "", tool_calls=[call])), \
                patch.object(turn, "section_text", side_effect=lambda task, *_: task.split("'")[1]) as fill:
            reply = turn.run()
        self.assertEqual(reply["content"], "## A\nA\n\n## B\nB")
        self.assertTrue(all("<fork" not in call.args[0] for call in fill.call_args_list))

    def test_reply_router_keeps_selector_instructions_out_of_the_direct_reply(self):
        from qwen_provider import LocalQwen

        history = [message("system", "Answer."), message("user", "A short question.")]
        turn = UnifiedTurn(LocalQwen([], reply_router=True), None, history, [], "branch-tool",
                           [], 0, perf_counter() + 10, "/app")
        call = tool_message("answer_directly", {})
        choice = dict(finish_reason="tool_calls", message=message("assistant", "", tool_calls=[call]))
        with patch.object(turn.api, "chat", return_value={"choices": [choice]}) as select, \
                patch("unified_branch.response", return_value=message("assistant", "One answer.")) as direct:
            self.assertEqual(turn.run()["content"], "One answer.")
        self.assertEqual(select.call_args.kwargs["tool_choice"], "required")
        self.assertEqual(direct.call_args.args[2], history)
        self.assertEqual(turn.events[-1]["decision"], "direct")

    def test_router_passes_its_actual_reasoning_to_every_leaf(self):
        from qwen_provider import LocalQwen

        history = [message("system", "Answer."), message("user", "Report both stages.")]
        turn = UnifiedTurn(LocalQwen([], reply_router=True), None, history, [], "branch-tool",
                           [], 0, perf_counter() + 10, "/app")
        reasoning = "Choose Blue. Intake ends at 54."
        call = tool_message("complete_sections", {"headings": ["Intake", "Sorting"]})
        choice = dict(finish_reason="tool_calls", message=message(
            "assistant", "", reasoning_content=reasoning, tool_calls=[call]))
        with patch.object(turn.api, "chat", return_value={"choices": [choice]}), \
                patch("unified_branch.response", return_value=message("assistant", "Body.")) as leaf:
            result = turn.run()
        self.assertEqual(result["reasoning_content"], reasoning)
        self.assertEqual(result["content"], "## Intake\nBody.\n\n## Sorting\nBody.")
        for sent in leaf.call_args_list:
            self.assertEqual(sent.args[2][:-1], history)
            self.assertIn(reasoning, sent.args[2][-1]["content"])
            self.assertEqual(sent.args[3], [])

    def make_turn(self, mode="branch-tool"):
        branch = UnifiedTurn(None, None, [message("system", SYSTEM), message("user", "Make the files.")],
                             FILE_TOOLS, mode, [], 0, perf_counter()+10, "/app")
        branch.limits = Depth(2, 1)
        return branch

    def test_depth_caps_are_regional_and_restore_full_schema(self):
        turn = self.make_turn()
        self.assertTrue(turn.limits.allows("think", 1))
        self.assertFalse(turn.limits.allows("speak", 1))
        deferred = tool_views(FILE_TOOLS, defer=True, virtual=["think"])
        self.assertEqual(list(deferred[0]["function"]["parameters"]["properties"]), ["file"])
        self.assertIn("only the path", deferred[0]["function"]["description"])
        self.assertEqual(tool_views(FILE_TOOLS, defer=False, virtual=[]), FILE_TOOLS)

    def test_fenced_marker_is_literal(self):
        text = "```xml\n<fork/>\n```\nUse `<fork/>` as an example.\n<fork/>\n"
        self.assertEqual([marker for _, marker in controls(text)], ["<fork/>"])

    def test_middle_requires_a_close_but_terminal_fork_does_not(self):
        turn = self.make_turn("branch-native")
        requests = {}
        def continuation(region, depth, label, prefix, note, middle):
            requests[label] = (prefix, note, middle)
            return "middle value" if middle else "tail value"
        with patch.object(turn, "complete_segment", side_effect=continuation):
            result, changed, joined = turn.expand("Middle:\n<fork/>\nTail:\n<fork/>\n<join/>\nstale",
                                                  "speak", 0, "test")
        self.assertEqual(result, "Middle:\nmiddle value\nTail:\ntail value\n")
        self.assertTrue(changed and joined)
        first, second = requests["inline:test:0"], requests["inline:test:1"]
        self.assertTrue(first[0].endswith("<fork>\n"))
        self.assertNotIn(PENDING, first[1])
        self.assertFalse(second[2])
        self.assertIn(PENDING, second[1])
        self.assertNotIn("</fork>", second[1])

    def test_terminal_leaf_at_cap_has_normal_prompt(self):
        turn = self.make_turn("branch-native")
        with patch.object(turn, "complete_segment", return_value="tail") as child:
            turn.expand("Finish:\n<fork/>\n", "speak", 0, "test")
        self.assertEqual(child.call_args.args[-2:], ("", False))
        with self.assertRaises(InferenceError):
            turn.expand("<fork/>\n", "speak", 1, "test")

    def test_fragment_stops_before_a_known_sibling_heading(self):
        turn = self.make_turn("branch-native")
        def fragment(region, depth, label, prefix, note, middle):
            return "4\n\n# Second\n<fork>\n9" if middle else "9"
        with patch.object(turn, "complete_segment", side_effect=fragment):
            value, changed, _ = turn.expand("# First\n<fork/>\n# Second\n<fork/>\n",
                                            "speak", 0, "test")
        self.assertTrue(changed)
        self.assertEqual(value, "# First\n4\n# Second\n9\n")

    def test_reasoning_join_discards_original_tool_tail(self):
        turn = self.make_turn("branch-native")
        stale = tool_message("write", {"file": "stale.txt"})
        first = message("assistant", "", reasoning_content="Check:\n<fork/>\n", tool_calls=[stale])
        with patch("unified_branch.response", return_value=first), \
                patch.object(turn, "complete_segment", return_value="new evidence"), \
                patch.object(turn, "complete_prefix", return_value="</think>Finished.") as resume:
            result = turn.run()
        self.assertEqual(result["tool_calls"], [])
        self.assertEqual(result["content"], "Finished.")
        self.assertIn("new evidence", resume.call_args.args[-1])

    def test_missing_reasoning_boundary_never_publishes_merged_reasoning(self):
        turn = self.make_turn("branch-native")
        initial = message("assistant", "uncommitted", reasoning_content="private plan\n<fork/>\n")
        with patch("unified_branch.response", side_effect=[initial, message("assistant", "final answer")]) as chat, \
                patch.object(turn, "complete_segment", return_value="resolved point"), \
                patch.object(turn, "complete_prefix", return_value="Tentative reply\n<fork/>\n"):
            result = turn.run()
        self.assertEqual(result["content"], "final answer")
        self.assertIn("resolved point", chat.call_args.args[2][-1]["content"])
        self.assertEqual(turn.events[-1]["event"], "reasoning_boundary_recovery")

    def test_think_discards_speech_and_writes_before_they_can_run(self):
        turn = self.make_turn()
        thought = tool_message("think", {"section": "check assumptions"})
        speech = tool_message("speak", {"section": "old result"})
        write = tool_message("write", {"file": "old.txt"})
        first = message("assistant", "stale draft", reasoning_content="Plan.", tool_calls=[thought, speech, write])
        with patch("unified_branch.response", side_effect=[first, message("assistant", "revised")]) as response, \
                patch.object(turn, "section_text", return_value="checked") as child:
            result = turn.run()
        self.assertEqual(result["content"], "revised")
        self.assertEqual(result["tool_calls"], [])
        self.assertEqual(child.call_count, 1)
        self.assertIn("checked", response.call_args.args[2][-1]["content"])
        self.assertNotIn("stale draft", str(response.call_args.args[2]))

    def test_compatibility_waves_keep_previously_reconstructed_reasoning(self):
        turn = self.make_turn()
        requests = [
            message("assistant", "", reasoning_content=stage,
                    tool_calls=[tool_message("think", {"section": stage})])
            for stage in ("first question", "second question")
        ]
        requests.append(message("assistant", "answer", reasoning_content="final check"))
        with patch("unified_branch.response", side_effect=requests) as chat, \
                patch.object(turn, "section_text", side_effect=["first result", "second result"]):
            result = turn.run()
        self.assertIn("first result", chat.call_args.args[2][-1]["content"])
        self.assertIn("second result", result["reasoning_content"])
        self.assertIn("final check", result["reasoning_content"])

    def test_virtual_tool_does_not_forward_inline_controls(self):
        turn = self.make_turn("branch-hybrid")
        with self.assertRaisesRegex(InferenceError, "controls belong"):
            turn.section(tool_message("speak", {"section": "Answer\n<fork/>\n"}), "", "speak", 0, "root")

        with patch("unified_branch.response", return_value=message("assistant", "Title\n<fork/>\n")):
            with self.assertRaisesRegex(InferenceError, "returned a branch control"):
                turn.section(tool_message("speak", {"section": "Answer"}), "", "speak", 0, "root")

    def test_reasoning_without_a_reply_is_not_a_finished_turn(self):
        turn = self.make_turn("branch-hybrid")
        with patch("unified_branch.response", return_value=message("assistant", "", reasoning_content="work")):
            with self.assertRaisesRegex(InferenceError, "no visible reply"):
                turn.run()

    def test_materialization_is_isolated_and_ordered(self):
        turn = self.make_turn()
        names = ["first", "second"]
        def complete(api, label, history, tools):
            index = int(label[-1])
            name = names[index]
            request = json.dumps(history)
            self.assertIn(name, request)
            self.assertNotIn(names[1-index], request)
            self.assertEqual(history[0]["content"], SYSTEM)
            self.assertEqual(tools, [FILE_TOOLS[0]])
            return message("assistant", "", tool_calls=[tool_message("write", {"file": name, "content": name})])
        calls = [tool_message("write", {"file": name}) for name in names]
        with patch("unified_branch.response", side_effect=complete):
            result = turn.files(calls, "shared plan", True)
        self.assertEqual([json.loads(call["function"]["arguments"])["content"] for call in result], names)
        self.assertEqual([call["id"] for call in calls], [call["id"] for call in result])


    def test_empty_speech_does_not_publish_reasoning(self):
        turn = self.make_turn()
        private = message("assistant", "", reasoning_content="scratch work")
        with patch("unified_branch.response", return_value=private):
            with self.assertRaises(InferenceError):
                turn.section_text("finish", "", "speak", 1, "test")

    def test_file_retry_stays_bound_to_the_failed_target(self):
        turn = self.make_turn()
        wrong = message("assistant", "", tool_calls=[
            tool_message("write", {"file": "other", "content": "other"})])
        right = message("assistant", "", tool_calls=[
            tool_message("write", {"file": "target", "content": "intended"})])
        declaration = tool_message("write", {"file": "target"})
        with patch("unified_branch.response", side_effect=[wrong, right]) as completion:
            filled = turn.files([declaration], "shared plan", True)
        self.assertEqual(json.loads(filled[0]["function"]["arguments"]), {"file": "target", "content": "intended"})
        self.assertEqual(completion.call_count, 2)
        self.assertEqual(completion.call_args.args[3], [FILE_TOOLS[0]])
        self.assertNotIn("strict", completion.call_args.kwargs)
        self.assertIn("file_retry", [event["event"] for event in turn.events])

    def test_write_reuse_and_edits_regeneration_are_distinct(self):
        turn = self.make_turn()
        turn.read_source = lambda file: "original source"
        write = tool_message("write", {"file": "new", "content": "  useful\n"})
        edits = tool_message("edits", {"file": "existing", "content": "ignore this draft"})
        patch_call = tool_message("edits", {"file": "/app/existing",
            "content": [{"from": "original", "to": "revised"}]})
        with patch("unified_branch.response", return_value=message("assistant", "", tool_calls=[patch_call])) as completion:
            result = turn.files([write, edits], "", True)
        self.assertEqual(completion.call_count, 1)
        self.assertIn("original source", completion.call_args.args[2][-1]["content"])
        self.assertNotIn("ignore this draft", str(completion.call_args))
        self.assertEqual(json.loads(result[0]["function"]["arguments"])["content"], "  useful\n")
        self.assertEqual(json.loads(result[1]["function"]["arguments"])["file"], "existing")

    def test_empty_write_is_regenerated(self):
        turn = self.make_turn()
        draft = tool_message("write", {"file": "e.txt", "content": " \n"})
        filled = tool_message("write", {"file": "e.txt", "content": "useful"})
        with patch("unified_branch.response", return_value=message("assistant", "", tool_calls=[filled])) as branch:
            turn.files([draft], "", True)
        branch.assert_called_once()

    def test_caller_system_prompt_is_preserved(self):
        turn = self.make_turn()
        turn.history[0]["content"] = "Application system instructions"
        self.assertEqual(turn.context()[0]["content"], "Application system instructions")
        self.assertEqual(turn.context("branch constraints")[0]["content"],
                         "Application system instructions branch constraints")

    def test_middle_speech_fim_uses_only_a_closing_suffix(self):
        turn = self.make_turn("branch-native")
        with patch.object(turn, "complete_prefix", return_value="A single note.") as raw:
            result = turn.complete_segment("speak", 1, "first", "First\n<fork>\n",
                                      "Complete the segment.", True)
        self.assertEqual(result, "A single note.")
        self.assertEqual(raw.call_args.kwargs["suffix"], "</fork>")

    def test_fim_that_starts_the_next_section_is_recovered(self):
        turn = self.make_turn("branch-native")
        draft = "# First\n<fork/>\n# Second\n<fork/>\n"
        def continuation(region, depth, label, prefix, note, middle):
            return "# Second" if middle else "Second paragraph."
        with patch.object(turn, "complete_segment", side_effect=continuation), \
                patch.object(turn, "recover_segment", return_value="First paragraph.") as recovery:
            result, _, _ = turn.expand(draft, "speak", 0, "test")
        self.assertEqual(result, "# First\nFirst paragraph.\n# Second\nSecond paragraph.\n")
        recovery.assert_called_once()

    def test_failed_native_fragment_recovers_without_control_markers(self):
        turn = self.make_turn("branch-native")
        draft = "First\n<fork/>\nSecond\n<fork/>\n"
        with patch.object(turn, "complete_segment", side_effect=InferenceError("raw stop")), \
                patch("unified_branch.response", return_value=message("assistant", "recovered")) as chat:
            result, _, _ = turn.expand(draft, "speak", 0, "test")
        self.assertEqual(result.count("recovered"), 2)
        for request in chat.call_args_list:
            self.assertNotIn("<fork", request.args[2][-1]["content"])
        self.assertEqual(sum(event["event"] == "inline_fallback" for event in turn.events), 2)


if __name__ == "__main__":
    unittest.main()
