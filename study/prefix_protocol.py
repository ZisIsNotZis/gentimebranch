"""Decode the model's continuation without rewriting file payloads."""
import json
import re

from dsml_probe import EOS
from inference import InferenceError, message
from swe_agent import tool_message
from tool_arguments import reject_constant, unique_object


TAG = r"｜{1,2}DSML｜{1,2} "
OPEN = re.compile(rf"[ \t]*<{TAG}calls>[ \t]*")
CALL = re.compile(rf'<{TAG}invoke name="([A-Za-z_][\w-]*)">')
FIELD = re.compile(rf'<{TAG}parameter name="([A-Za-z_][\w-]*)" string="(true|false)">')
END_FIELD = re.compile(rf"</{TAG}parameter>")
END_CALL = re.compile(rf"</{TAG}invoke>")
END_BLOCK = re.compile(rf"</(?:{TAG}calls|｜{{1,2}}DSML｜{{1,2}})>")
THINK_END = re.compile(r"</think>|<｜end▁of▁thinking｜>")
WHITESPACE = re.compile(r"\s*")
TURN_MARKERS = (EOS, "<｜User｜>", "<｜Assistant｜>")
JSON = json.JSONDecoder(object_pairs_hook=unique_object, parse_constant=reject_constant)


def block_after(text, start):
    position = start
    calls = []
    while True:
        position = WHITESPACE.match(text, position).end()
        if END_BLOCK.match(text, position) or position == len(text) or text.startswith(TURN_MARKERS, position):
            if calls:
                return calls
            raise InferenceError("empty tool call block")
        call = CALL.match(text, position)
        if not call:
            raise InferenceError("invalid invocation")
        position = call.end()
        args = {}
        while True:
            position = WHITESPACE.match(text, position).end()
            end = END_CALL.match(text, position)
            if end:
                position = end.end()
                break
            field = FIELD.match(text, position)
            if not field or field[1] in args:
                raise InferenceError("invalid or duplicate parameter")
            if field[2] == "true":
                for closing in END_FIELD.finditer(text, field.end()):
                    after = WHITESPACE.match(text, closing.end()).end()
                    if END_CALL.match(text, after) or FIELD.match(text, after):
                        break
                else:
                    raise InferenceError("missing string parameter delimiter")
                value = text[field.end():closing.start()]
            else:
                try:
                    value, end = JSON.raw_decode(text, WHITESPACE.match(text, field.end()).end())
                except ValueError as exc:
                    raise InferenceError("invalid typed parameter") from exc
                closing = END_FIELD.match(text, WHITESPACE.match(text, end).end())
                if not closing:
                    raise InferenceError("missing typed parameter delimiter")
            args[field[1]] = value
            position = closing.end()
        calls.append(tool_message(call[1], args))


def decode_completion(text):
    fence = None
    opener = None
    offset = 0
    for line in text.splitlines(keepends=True):
        clean = line.lstrip()
        match = re.match(r"```+|~~~+", clean)
        if match:
            marker = match[0]
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
        elif fence is None:
            positions = [0, *(boundary.end() for boundary in THINK_END.finditer(line))]
            opening = next((found for start in positions if (found := OPEN.match(line, start))), None)
            if opening:
                opener = offset + opening.start(), offset + opening.end()
                break
        offset += len(line)
    body = text[:opener[0]] if opener else text
    # Provider turn boundaries are interpreted outside the structured call
    # block. They may also appear verbatim inside a generated file.
    natural_end = min((pos for marker in TURN_MARKERS if (pos := body.find(marker)) >= 0),
                      default=len(body))
    body = body[:natural_end]
    calls = block_after(text, opener[1]) if opener and natural_end == opener[0] else []
    close = THINK_END.search(body)
    if close:
        reasoning, speech, boundary = body[:close.start()], body[close.end():], "explicit"
    elif calls:
        reasoning, speech, boundary = body, "", "tool-opener"
    else:
        reasoning, speech, boundary = "", body, "unknown"
    return message("assistant", speech, reasoning_content=reasoning, tool_calls=calls), boundary
