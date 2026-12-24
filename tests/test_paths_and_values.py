import pytest

from aiqg import checks


def grounded(value, source):
    return checks.check_grounding({"fields": ["v"]}, {"v": value}, source) == []


@pytest.mark.parametrize("value, source", [
    (5868.5, "Total: 5,868.50 EUR"),
    (100.0, "Total: 100 EUR"),
    (1250, "Total: $1,250.00"),
    (5868.5, "Gesamt: 5.868,50 EUR"),
    (1250000, "Budget 1.250.000 EUR"),
    (12.5, "Rabatt 12,5 %"),
    (5868.5, "Razem: 5 868,50 zł"),
    (5868.5, "Razem: 5\u00a0868,50 zł"),
    (1234567, "Rs 12,34,567"),
    (-50, "Balance: -$50"),
    (-50, "Balance: \u221250"),
    (-50, "Balance: (50)"),
    ("5868.50", "Total: 5 868.50"),
    ("5868.50", "Gesamt: 5.868,50 EUR"),
    ("$1,250", "Total 1250 USD"),
    ("-50", "Balance: -$50"),
    ("Acme Corp", "Invoice from ACME  Corp."),
    ("O'Neil", "Signed by O\u2019Neil"),
    ("refund", "Refunds take 14 days"),
    ("東京", "私は東京都に住んでいます"),
])
def test_grounding_accepts_values_from_the_source(value, source):
    assert grounded(value, source)


@pytest.mark.parametrize("value, source", [
    (5868.4, "Total: 5,868.50 EUR"),
    (1.25, "Total: 1,250 EUR"),       # off by a factor of 1000
    (12, "Rooms 1, 2 and 3"),
    (10, "Total: 100 EUR"),
    (187, "Invoice INV-2024-0187"),
    ("187", "Invoice INV-2024-0187"),
    (-50, "Balance: 50 EUR"),
    ("-50", "Balance: $50"),
    ("art", "The party is on"),
    ("кіт", "Новий скіт"),
    ("", "anything"),
])
def test_grounding_rejects_values_not_in_the_source(value, source):
    assert not grounded(value, source)


def test_paths_reach_into_lists():
    data = {"items": [{"name": "a", "total": 1}, {"name": "", "total": 2}]}
    assert checks.select(data, "items.1.total") == [("items.1.total", 2)]
    assert checks.select(data, "items.*.total") == [("items.0.total", 1), ("items.1.total", 2)]
    assert checks.check_required_fields({"fields": ["items.*.name"]}, data, "") == [
        "required field missing or empty: items.1.name"]


@pytest.mark.parametrize("data", [{}, {"items": []}, {"items": None}, {"items": "x"}, []])
def test_wildcard_over_nothing_is_a_failure_not_a_pass(data):
    assert checks.check_required_fields({"fields": ["items.*.name"]}, data, "")
    assert checks.check_grounding({"fields": ["items.*.name"]}, data, "x")
    assert checks.check_grounding({"numbers_in": ["items.*.name"]}, data, "x")
    assert checks.check_regex({"fields": {"items.*.name": "x"}}, data, "")


def test_quoted_citations_can_be_grounded():
    source = "Refunds are processed within 14 days."
    conf = {"fields": ["citations.*.quote"]}
    good = {"citations": [{"quote": "processed within 14 days"}]}
    bad = {"citations": [{"quote": "processed within 14 days"}, {"quote": "processed instantly"}]}
    assert checks.check_grounding(conf, good, source) == []
    assert checks.check_grounding(conf, bad, source) == [
        "grounding: citations.1.quote='processed instantly' not found in source"]


@pytest.mark.parametrize("value", ["  ", {}, [], "", None])
def test_required_field_rejects_empty_values(value):
    assert checks.check_required_fields({"fields": ["a"]}, {"a": value}, "")


@pytest.mark.parametrize("value", [0, False, "x", [0]])
def test_required_field_accepts_falsy_but_present(value):
    assert checks.check_required_fields({"fields": ["a"]}, {"a": value}, "") == []


@pytest.mark.parametrize("text", [
    "Sorry, I don\u2019t have enough information.",
    "I'm sorry, but I can\u2019t help with that.",
    "I do not have\nenough information",
    "<think>the user wants</think> 42",
])
def test_forbidden_phrases_catch_real_world_spelling(text):
    assert checks.check_forbidden_phrases({}, {"a": text}, "")


def names(*tools):
    return {"tool_calls": [{"name": t} for t in tools]}


def test_tool_calls_rules():
    conf = {"required": ["lookup"], "forbidden": ["refund"], "allowed": ["lookup", "reply"]}
    assert checks.check_tool_calls(conf, names("lookup", "reply"), "") == []
    assert checks.check_tool_calls(conf, names("reply"), "") == ["tool_calls: 'lookup' was not called"]
    assert checks.check_tool_calls(conf, names("lookup", "refund", "refund", "made_up"), "") == [
        "tool_calls: forbidden tool 'refund' was called", "tool_calls: 'made_up' is not an allowed tool"]


@pytest.mark.parametrize("calls", [
    ["lookup"],
    [{"name": "lookup", "arguments": {}}],
    [{"id": "1", "type": "function", "function": {"name": "lookup", "arguments": "{}"}}],
    [{"type": "text", "text": "Checking."}, {"type": "tool_use", "name": "lookup", "input": {}}],
])
def test_tool_calls_understand_common_shapes(calls):
    assert checks.check_tool_calls({"required": ["lookup"]}, {"tool_calls": calls}, "") == []
    assert checks.check_tool_calls({"forbidden": ["lookup"]}, {"tool_calls": calls}, "")


def test_tool_calls_do_not_pass_on_unreadable_records():
    conf = {"forbidden": ["refund"]}
    assert checks.check_tool_calls(conf, {"tool_calls": []}, "") == []
    assert checks.check_tool_calls(conf, {"tool_calls": None}, "") == []
    for bad in ({}, {"tool_calls": "refund"}, {"tool_calls": [{"tool": "refund"}]}, {"tool_calls": [None]},
                {"tool_calls": [{"name": ["refund"]}]}):
        assert checks.check_tool_calls(conf, bad, "")
