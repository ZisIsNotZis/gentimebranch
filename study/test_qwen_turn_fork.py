import json
import unittest
from unittest.mock import patch

from direct_agent import FILE_TOOLS
from inference import InferenceError
from qwen_provider import LocalQwen
from qwen_file_codec import encode_write_payload
from qwen_turn_fork import CLOSE, CONTENT, native_tool_turn
from tool_arguments import arguments


def opening(path, name="write"):
    return f"<tool_call>\n<function={name}>\n<parameter=file>\n{path}\n</parameter>\n"


class NativeToolTurnTest(unittest.TestCase):
    def test_encoded_write_roundtrips_exact_text(self):
        for value in ("last line", "last line\n", "last line\n\n", "é\r\n\t</parameter>"):
            with self.subTest(value=value):
                encoded = encode_write_payload(json.dumps({"text": value}))
                self.assertNotIn("</parameter>", encoded)
                self.assertEqual(json.loads(encoded)["text"].encode(), value.encode())
        with self.assertRaises(ValueError):
            encode_write_payload('{"text":"first","text":"second"}')

    def run_fork(self, *, last_stop=CLOSE, tail="", noop=False, serial=False):
        api = LocalQwen([], serial_leaves=serial)
        choices = {
            "native-parent:0": (40, "</think>" + opening("a.txt", "edits" if noop else "write"), CONTENT),
            "native-parent:1": (15, "Parent decision: use UTC.\n" + opening("b.txt"), CONTENT),
            "native-parent:2": (5, tail, "<|im_end|>"),
            "content-slot:0": (20, "[]\n" if noop else "alpha\n\n", CLOSE),
            "content-slot:1": (30, "beta", last_stop),
        }
        def generate(label, path, body, prefix):
            if label.startswith("content-slot"):
                self.assertNotIn("<fork/>", prefix)
                if label == "content-slot:1":
                    self.assertIn("Parent decision: use UTC.", prefix)
                    self.assertNotIn("a.txt", prefix)
            tokens, text, stop = choices[label]
            api.ticks += tokens
            return dict(choices=[dict(finish_reason="stop", text=text, stop_reason=stop)])
        events = []
        with patch.object(api, "render", return_value="prefix"), patch.object(api, "generate", side_effect=generate):
            if last_stop != CLOSE:
                with self.assertRaises(InferenceError):
                    native_tool_turn(api, [], FILE_TOOLS, cap=100, fork=True, events=events)
            else:
                result = native_tool_turn(api, [], FILE_TOOLS, cap=100, fork=True, events=events)
                expected = [{"file": "b.txt", "content": "beta"}]
                if not noop:
                    expected.insert(0, {"file": "a.txt", "content": "alpha\n"})
                self.assertEqual([arguments(call) for call in result["tool_calls"]], expected)
        self.assertEqual(api.ticks, 110 if serial else 85)
        self.assertEqual([event["logical_release"] for event in events if event["event"] == "fork"],
                         [0.2, 0.275])
        return events

    def test_native_forks_reconstruct_and_overlap(self):
        self.run_fork()

    def test_serial_projection_charges_all_emitted_tokens(self):
        self.run_fork(serial=True)

    def test_failed_leaf_still_spends_logical_tokens(self):
        self.run_fork(last_stop="<|im_end|>")

    def test_completed_slots_survive_an_invalid_later_tool(self):
        result = self.run_fork(tail="<tool_call>\n<function=join/>\n</function>\n</tool_call>")
        self.assertEqual(result[-2]["event"], "native_discarded_tail")
        self.assertEqual(result[-1]["outputs"], 2)

    def test_empty_native_edit_resolves_without_executing_a_write(self):
        result = self.run_fork(noop=True)
        self.assertIn({"event": "native_noop_edit", "file": "a.txt"}, result)
        self.assertEqual(result[-1]["outputs"], 1)
