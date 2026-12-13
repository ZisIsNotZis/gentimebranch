from http.client import IncompleteRead
import unittest
from unittest.mock import patch

from dsml_runtime import OPEN, candidate, generate_slots, parse_calls
from inference import DeepSeek, InferenceError
from swe_agent import resource_id

WRITE = ('<｜DSML｜ invoke name="write">\n'
         '<｜DSML｜ parameter name="file" string="true">a.txt</｜DSML｜ parameter>\n'
         '<｜DSML｜ parameter name="content" string="true">')
EDITS = ('<｜DSML｜ invoke name="edits">\n'
         '<｜DSML｜ parameter name="file" string="true">b.txt</｜DSML｜ parameter>\n'
         '<｜DSML｜ parameter name="content" string="false">')
CLOSE = '</｜DSML｜ parameter>\n</｜DSML｜ invoke>\n'
END = '</｜DSML｜ calls>'


class DSMLTests(unittest.TestCase):
    def test_scoped_opener(self):
        self.assertIsNone(candidate(WRITE))
        self.assertIsNone(candidate(OPEN + "\n" + WRITE[:-1]))
        self.assertEqual(candidate(OPEN + "\n" + WRITE + 'body')[1:], ("write", "a.txt"))

    def test_sibling_placeholder_and_json_shape(self):
        body = OPEN + "\n" + WRITE + "[pending]" + CLOSE + EDITS
        self.assertEqual(candidate(body)[1:], ("edits", "b.txt"))
        text = body + '[{"from":"a","to":"b"}]' + CLOSE + END
        _, calls = parse_calls(text.replace("｜DSML｜", "｜｜DSML｜｜"))
        self.assertEqual(calls, [
            ("write", {"file": "a.txt", "content": "[pending]"}),
            ("edits", {"file": "b.txt", "content": [{"from": "a", "to": "b"}]}),
        ])

    def test_fixed_slots_keep_other_payloads_out_of_leaf_prefix(self):
        observed = {}

        def complete(api, label, prompt, cap, **kw):
            observed[label] = prompt
            if label == "leaf:a.txt":
                return "new text" + CLOSE, "stop"
            return '[{"from":"a","to":"b"}]' + CLOSE, "stop"

        with patch("dsml_runtime.raw", side_effect=complete):
            _, calls, _ = generate_slots(None, "task specification", [("write", "a.txt"),
                                                                         ("edits", "b.txt")], [])
        self.assertEqual(len(calls), 2)
        self.assertNotIn("a.txt", observed["leaf:b.txt"])
        self.assertNotIn("new text", observed["leaf:b.txt"])
        self.assertNotIn("[pending]", observed["leaf:b.txt"])

    def test_absolute_and_relative_target_names(self):
        self.assertEqual(resource_id("/app/config/a"), resource_id("./config/a"))
        for file in ("/etc/passwd", "../x", ".git/index"):
            with self.assertRaises(ValueError):
                resource_id(file)

    def test_bad_typed_body(self):
        with self.assertRaises(InferenceError):
            parse_calls(OPEN + "\n" + EDITS + "[unfinished" + CLOSE + END)


class StreamTests(unittest.TestCase):
    def test_cut_has_observed_prefix_and_no_provider_usage(self):
        class Reply:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def __iter__(self):
                yield b'data: {"choices":[{"text":"prefix"}]}\n'
                raise AssertionError("client reads beyond requested cancellation")

        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "fixture"}), patch("inference.urlopen", return_value=Reply()):
            trace = []
            result = DeepSeek(trace).request("fixture", "/beta/completions", {"stream": True},
                                             on_delta=lambda delta: False)
        self.assertEqual(result["choices"][0]["message"]["content"], "prefix")
        self.assertEqual(result["choices"][0]["finish_reason"], "client_stop")
        self.assertNotIn("usage", result)
        self.assertFalse(trace[0]["stream_done"])

    def test_sent_prompt_snapshot_does_not_follow_later_history(self):
        class Reply:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def __iter__(self):
                yield b'data: {"choices":[{"text":"answer"}]}\n'
                yield b'data: [DONE]\n'

        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "fixture"}), patch("inference.urlopen", return_value=Reply()):
            trace = []
            history = [{"role": "user", "content": "before"}]
            DeepSeek(trace).request("fixture", "/beta/completions", {"stream": True, "messages": history})
            history.append({"role": "assistant", "content": "after"})
            self.assertEqual(trace[0]["request"]["messages"], [{"role": "user", "content": "before"}])

    def test_transport_interrupt_retains_partial_sse(self):
        class Reply:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def __iter__(self):
                yield b'data: {"choices":[{"text":"prefix"}]}\n'
                raise IncompleteRead(b"")

        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "fixture"}), patch("inference.urlopen", return_value=Reply()):
            trace = []
            with self.assertRaisesRegex(InferenceError, "IncompleteRead"):
                DeepSeek(trace).request("fixture", "/beta/completions", {"stream": True})
        self.assertEqual(len(trace[0]["chunks"]), 1)
