"""Validators.

Per-output checks take (config, output, source) and return a list of failure
strings; an empty list means the check passed. check_stability is the one
exception: it runs once per case across all recorded outputs.
"""

import json
import re
from decimal import Decimal
from functools import lru_cache

import jsonschema
from jsonschema_specifications import REGISTRY

DEFAULT_FORBIDDEN_PHRASES = [
    "as an ai language model",  # intentional target phrase for this validator
    "as a language model",
    "as an ai assistant",
    "as an ai model",
    "i don't have enough information",
    "i do not have enough information",
    "i cannot assist with",
    "i can't assist with",
    "i cannot help with that",
    "i can't help with that",
    "i'm unable to assist with",
    "i'm unable to help with that",
    "as of my last knowledge update",
    "<think>",  # reasoning that leaked into the answer
    "</think>",
]

MISSING = object()


def select(data, path):
    """All (concrete_path, value) pairs for a dotted path.

    Segments are object keys, list indexes (items.0.name) or * for every element
    (items.*.name). A hop that is not there yields MISSING, never an empty list,
    so a typo in a path cannot make a check pass.
    """
    nodes = [("", data)]
    for key in path.split("."):
        found = []
        for where, node in nodes:
            prefix = f"{where}." if where else ""
            if key == "*" and isinstance(node, (dict, list)) and node:
                items = node.items() if isinstance(node, dict) else enumerate(node)
                found += [(f"{prefix}{k}", v) for k, v in items]
            elif isinstance(node, dict) and key in node:
                found.append((f"{prefix}{key}", node[key]))
            elif isinstance(node, list) and key.isdecimal() and int(key) < len(node):
                found.append((f"{prefix}{key}", node[int(key)]))
            else:
                found.append((f"{prefix}{key}", MISSING))
        nodes = found
    return nodes


def _absent(value):
    return value is MISSING or value is None


_TYPOGRAPHIC = str.maketrans("\u2018\u2019\u201c\u201d\u2212", "''\"\"-")


def _norm(value):
    return re.sub(r"\s+", " ", str(value).translate(_TYPOGRAPHIC).lower()).strip()


def _canon(text):
    """Normalized text without thousands separators, currency signs and list commas."""
    text = re.sub(r"(?<=\d)[, '](?=\d{3}(?!\d))", "", text)
    text = re.sub(r"[$\u20ac\u00a3]|(?<!\d),|,(?!\d)", " ", text)
    return re.sub(r"\s+", " ", text).strip()


# A value that starts or ends with a digit may not continue a number in the source:
# "10" is not in "100", "250" is not in "1,250" or "0.250", "100" is not in "100.50".
# A zero decimal tail is allowed, so "1250" still matches "1,250.00".
_NUM_START = r"(?<!\d)(?<!\d[.,])"
_NUM_END = r"(?!\d)(?!,\d)(?!\.(?!0+(?!\d))\d)"
# A value that starts with a letter has to start a word: "art" is not in "party".
# Word ends stay open ("refund" is in "refunds"). Latin, Greek and Cyrillic only:
# other scripts do not put spaces between words.
_LETTER = "[a-z\u00df-\u024f\u0370-\u052f]"


def _contains(value, text):
    pattern = re.escape(value)
    if value[0].isdigit():
        pattern = _NUM_START + pattern
    elif re.match(_LETTER, value):
        pattern = f"(?<!{_LETTER})" + pattern
    if value[-1].isdigit():
        pattern += _NUM_END
    return re.search(pattern, text) is not None


_NUMBER = r"\d[\d,.]*\d|\d"
_SPACED_NUMBER = _NUM_START + r"\d{1,3}(?:[ ']\d{3})+(?:[.,]\d+)?(?!\d)"


def _read_number(token):
    """Decimal value of a written number, or None if it is not one.

    1,250 is read as thousands and 1.250 as a decimal; 1.250,00 and 1.250.000 are
    read the European way. A leading zero (0187) means an identifier, not a number.
    """
    token = re.sub("[ ']", "", token)
    if re.fullmatch(r"(0|[1-9]\d*)(\.\d+)?", token):
        return Decimal(token)
    if re.fullmatch(r"[1-9]\d{0,2}(,\d{2,3})*,\d{3}(\.\d+)?", token):
        return Decimal(token.replace(",", ""))
    if re.fullmatch(r"[1-9]\d{0,2}((\.\d{3})+,\d+|(\.\d{3}){2,})|(0|[1-9]\d*),\d+", token):
        return Decimal(token.replace(".", "").replace(",", "."))
    return None


@lru_cache(maxsize=8)
def _prepare(source):
    """(normalized text, canonical text, numbers) of a source, computed once per case."""
    text = _norm(source)
    numbers = set()
    for pattern in (_NUMBER, _SPACED_NUMBER):
        for match in re.finditer(pattern, text):
            value = _read_number(match.group())
            if value is None:
                continue
            numbers.add(value)
            # -50, -$50 and (50) may be negative; a dash may also be a hyphen, so keep both.
            before = text[max(0, match.start() - 4):match.start()]
            if re.search(r"[-(] ?[$\u20ac\u00a3]? ?$", before):
                numbers.add(-value)
    return text, _canon(text), numbers


def _in_source(value, source):
    # Containment with number and word boundaries. Catches copied-vs-invented
    # values, not paraphrase.
    text, canonical, numbers = _prepare(source)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return Decimal(repr(value)) in numbers
    value = _norm(value)
    if value and _contains(value, text):
        return True
    value = _canon(value)
    if value and _contains(value, canonical):
        return True
    number = _read_number(value.removeprefix("-").strip())
    return number is not None and (-number if value.startswith("-") else number) in numbers


def check_json_schema(config, output, source):
    # An explicit registry keeps $ref offline: the default one downloads remote schemas.
    validator = jsonschema.Draft202012Validator(config["schema"], registry=REGISTRY)
    return [f"schema: {e.json_path}: {e.message}" for e in validator.iter_errors(output)]


def check_required_fields(config, output, source):
    failures = []
    for field in config["fields"]:
        for path, value in select(output, field):
            blank = isinstance(value, str) and not value.strip()
            if _absent(value) or blank or value == [] or value == {}:
                failures.append(f"required field missing or empty: {path}")
    return failures


def check_regex(config, output, source):
    failures = []
    for field, pattern in config["fields"].items():
        for path, value in select(output, field):
            if _absent(value):
                failures.append(f"regex: field missing: {path}")
            elif not re.search(pattern, str(value)):
                failures.append(f"regex: {path}={value!r} does not match {pattern!r}")
    return failures


def check_grounding(config, output, source):
    failures = []
    for field in config.get("fields", []):
        for path, value in select(output, field):
            if _absent(value):
                failures.append(f"grounding: field missing: {path}")
            elif not _in_source(value, source):
                failures.append(f"grounding: {path}={value!r} not found in source")
    for field in config.get("numbers_in", []):
        for path, value in select(output, field):
            if value is MISSING:
                failures.append(f"grounding: field missing: {path}")
                continue
            for number in re.findall(_NUMBER, "" if value is None else str(value)):
                if not _in_source(number, source):
                    failures.append(f"grounding: number {number!r} in {path} not found in source")
    citation_field = config.get("require_citations")
    if citation_field:
        for path, citations in select(output, citation_field):
            if not isinstance(citations, list) or not citations:
                failures.append(f"grounding: no citations in {path}")
    return failures


def _tool_name(call):
    if isinstance(call, str):
        return call
    if isinstance(call, dict):
        function = call.get("function")
        name = (function if isinstance(function, dict) else call).get("name")
        return name if isinstance(name, str) else None
    return None


def check_tool_calls(config, output, source):
    field = config.get("field", "tool_calls")
    failures, called = [], []
    for path, calls in select(output, field):
        if calls is MISSING:
            failures.append(f"tool_calls: field missing: {path} (record [] when no tool was called)")
        elif calls is not None and not isinstance(calls, list):
            failures.append(f"tool_calls: {path} is not a list")
        else:
            for i, call in enumerate(calls or []):
                name = _tool_name(call)
                if name:
                    called.append(name)
                elif not (isinstance(call, dict) and "type" in call):
                    # Typed blocks without a name are text or thinking, not calls.
                    failures.append(f"tool_calls: no tool name in {path}.{i}")
    failures += [f"tool_calls: {name!r} was not called" for name in config.get("required", [])
                 if name not in called]
    for name in dict.fromkeys(called):
        if name in config.get("forbidden", []):
            failures.append(f"tool_calls: forbidden tool {name!r} was called")
        elif "allowed" in config and name not in config["allowed"]:
            failures.append(f"tool_calls: {name!r} is not an allowed tool")
    return failures


def _string_values(data):
    if isinstance(data, str):
        yield data
    elif isinstance(data, dict):
        for value in data.values():
            yield from _string_values(value)
    elif isinstance(data, list):
        for value in data:
            yield from _string_values(value)


def check_forbidden_phrases(config, output, source):
    phrases = config.get("phrases", DEFAULT_FORBIDDEN_PHRASES)
    failures = []
    for text in _string_values(output):
        low = _norm(text)
        failures += [f"forbidden phrase {p!r} in output" for p in phrases if _norm(p) in low]
    return failures


def _drop_keys(data, keys):
    if isinstance(data, dict):
        return {k: _drop_keys(v, keys) for k, v in data.items() if k not in keys}
    if isinstance(data, list):
        return [_drop_keys(v, keys) for v in data]
    return data


def _diff(expected, got, path=""):
    if isinstance(expected, dict) and isinstance(got, dict):
        lines = []
        for key in sorted(set(expected) | set(got)):
            sub = f"{path}.{key}" if path else key
            if key not in got:
                lines.append(f"{sub}: missing (expected {expected[key]!r})")
            elif key not in expected:
                lines.append(f"{sub}: unexpected value {got[key]!r}")
            else:
                lines.extend(_diff(expected[key], got[key], sub))
        return lines
    # Compare as JSON, like check_stability: == treats true as 1 and false as 0.
    if json.dumps(expected, sort_keys=True, default=str) != json.dumps(got, sort_keys=True, default=str):
        return [f"{path or 'value'}: expected {expected!r}, got {got!r}"]
    return []


def check_snapshot(config, output, source):
    ignore = set(config.get("ignore", []))
    diffs = _diff(_drop_keys(config["expected"], ignore), _drop_keys(output, ignore))
    return [f"snapshot: {d}" for d in diffs]


def check_stability(config, outputs):
    """outputs is a list of (path, parsed_json) for every recorded output of the case."""
    if len(outputs) < 2:
        return [f"stability: needs at least 2 readable outputs, got {len(outputs)}"]
    failures = []
    for field in config["fields"]:
        seen = []
        for path, data in outputs:
            values = [value for _, value in select(data, field)]
            if all(value is MISSING for value in values):
                seen.append((path.name, "missing"))
            else:
                values = [None if value is MISSING else value for value in values]
                shown = values if "*" in field.split(".") else values[0]
                seen.append((path.name, json.dumps(shown, sort_keys=True, ensure_ascii=False)))
        distinct = {value for _, value in seen}
        if distinct == {"missing"}:
            failures.append(f"stability: field missing in every output: {field}")
        elif len(distinct) > 1:
            detail = ", ".join(f"{name}={value}" for name, value in seen)
            failures.append(f"stability: {field} differs across outputs: {detail}")
    return failures
