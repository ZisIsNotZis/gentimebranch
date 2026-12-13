"""Encode exact text inside a native Qwen write parameter."""
from copy import deepcopy
import json

from inference import InferenceError
from tool_arguments import reject_constant, unique_object


WRITE_OPEN = '{"text":"'


def encoded_write_tools(tools):
    wire_tools = deepcopy(tools)
    write = next(tool["function"] for tool in wire_tools if tool["function"]["name"] == "write")
    write["parameters"]["properties"]["content"] = {
        "type": "object", "properties": {"text": {"type": "string"}},
        "required": ["text"], "additionalProperties": False,
    }
    write["description"] += (" Put exact file text in content.text as a JSON string. "
                             "Encode all file line breaks as JSON escapes, including a final newline when required. "
                             r"Escape literal less-than signs as \u003c.")
    return wire_tools


def write_text(payload):
    if not isinstance(payload, dict) or payload.keys() != {"text"} or not isinstance(payload["text"], str):
        raise InferenceError("write payload must contain exactly one text string")
    content = payload["text"]
    content.encode("utf-8")
    return content


def decode_write_payload(value):
    return write_text(json.loads(value, object_pairs_hook=unique_object, parse_constant=reject_constant))


def encode_write_payload(value):
    return json.dumps({"text": decode_write_payload(value)}).replace("<", r"\u003c")
