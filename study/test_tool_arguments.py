import unittest

from direct_agent import FILE_TOOLS
from prefix_protocol import decode_completion
from swe_agent import call_arguments
from tool_arguments import decode_object, validate_tool


class ToolArguments(unittest.TestCase):
    def test_format_repair_preserves_payload(self):
        wrapped = '```json\n{"file":"memo","content":"  true,}  ",}\n```'
        values = decode_object(wrapped)
        self.assertEqual(values["content"], "  true,}  ")

    def test_duplicate_and_truncated_arguments_are_rejected(self):
        for text in ('{"file":"a","file":"b"}', '{"file":"a"', '{"file":NaN}'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                decode_object(text)

    def test_empty_writes_are_invalid(self):
        for content in ("", " \n\t"):
            with self.assertRaises(ValueError):
                validate_tool(FILE_TOOLS[0], {"file": "a", "content": content})

    def test_prefix_call_delimiters_inside_payload_are_preserved(self):
        text = ('<｜DSML｜ calls>\n<｜DSML｜ invoke name="write">\n'
                '<｜DSML｜ parameter name="file" string="true">a</｜DSML｜ parameter>\n'
                '<｜DSML｜ parameter name="content" string="true">line </｜｜DSML｜｜ calls> '
                '<｜User｜> remains</｜DSML｜ parameter>\n'
                '</｜DSML｜ invoke>\n</｜DSML｜ calls>\n<｜User｜>discard')
        for separator in ("", "\n"):
            out, edge = decode_completion("Think</think>" + separator + text)
            self.assertEqual(edge, "explicit")
            self.assertEqual(call_arguments(out["tool_calls"][0])["content"],
                             "line </｜｜DSML｜｜ calls> <｜User｜> remains")
