"""Decode tool arguments locally and validate them against the requested tool."""
import json
import re


FENCE = re.compile(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", re.S | re.I)
STRING_OR_TRAILING_COMMA = re.compile(r'"(?:[^"\\]|\\.)*"|,(?=\s*[}\]])', re.S)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate argument key: {key}")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


def decode_object(value):
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        raise ValueError("expected a JSON argument object")
    text = value.strip()
    wrapper = FENCE.fullmatch(text)
    if wrapper:
        text = wrapper[1]
    # A complete JSON object can tolerate trailing commas. A string token is
    # consumed as a whole so commas inside file contents stay untouched.
    text = STRING_OR_TRAILING_COMMA.sub(
        lambda match: "" if match[0] == "," else match[0], text)
    decoded = json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_constant)
    if not isinstance(decoded, dict):
        raise ValueError("expected a JSON argument object")
    return decoded


def arguments(call):
    return decode_object(call["function"]["arguments"])


def validate_value(value, schema, field):
    kind = schema.get("type")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"unexpected value for {field}")
    if kind == "object":
        if not isinstance(value, dict):
            raise ValueError(f"{field} must be an object")
        properties = schema.get("properties", {})
        missing = set(schema.get("required", ())) - value.keys()
        unexpected = value.keys() - properties.keys()
        if missing or (unexpected and schema.get("additionalProperties") is False):
            raise ValueError(f"{field}: missing {sorted(missing)}, unexpected {sorted(unexpected)}")
        for key in properties.keys() & value.keys():
            validate_value(value[key], properties[key], f"{field}.{key}")
    elif kind == "array":
        if not isinstance(value, list) or len(value) < schema.get("minItems", 0):
            raise ValueError(f"{field} must be an array of the required length")
        for index, item in enumerate(value):
            validate_value(item, schema.get("items", {}), f"{field}[{index}]")
    else:
        types = {"string": str, "integer": int, "boolean": bool}
        if kind in types and type(value) is not types[kind]:
            raise ValueError(f"{field} must be {kind}")
        if kind == "string" and len(value) < schema.get("minLength", 0):
            raise ValueError(f"{field} is too short")


def validate_tool(tool, values):
    entry = tool["function"]
    name = entry["name"]
    validate_value(values, entry["parameters"], name)
    if name == "write" and "content" in values and not values["content"].strip():
        raise ValueError("write content must contain non-whitespace text")
    if name == "edits" and "content" in values and any(not entry["from"] for entry in values["content"]):
        raise ValueError("an edit must match nonempty source text")
    return values
