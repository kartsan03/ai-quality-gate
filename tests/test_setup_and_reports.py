"""Exit codes for broken setups, file reading, and the GitHub / JUnit output."""

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from aiqg import cli, runner
from aiqg.cli import main

EXAMPLES = Path(__file__).parents[1] / "examples"


def make_case(root, checks, outputs, *, name="tiny", source="Total due: 100 EUR", glob="outputs/*"):
    (root / "outputs").mkdir(parents=True)
    (root / "source.txt").write_text(source, encoding="utf-8")
    for filename, content in outputs.items():
        data = content if isinstance(content, bytes) else json.dumps(content).encode()
        (root / "outputs" / filename).write_bytes(data)
    case = {"name": name, "source_file": "source.txt", "outputs_glob": glob, "checks": checks}
    (root / "case.yml").write_text(json.dumps(case), encoding="utf-8")  # JSON is valid YAML
    return str(root)


@pytest.mark.parametrize("checks, message", [
    ({"regex": {"fields": {"a": "["}}}, "regex for a"),
    ({"json_schema": {"schema": {"type": "strnig"}}}, "invalid JSON Schema"),
    ({"json_schema": {"schema": {"$ref": "https://example.com/s.json"}}}, "cannot resolve $ref"),
    ({"json_schema": {"schema": {}, "strict": True}}, "strict"),
    ({"snapshot": {"expected": {}, "ignroe": ["b"]}}, "ignroe"),
    ({"grounding": {}}, "grounding"),
    ({"grounding": {"fields": []}}, "grounding"),
    ({"forbidden_phrases": {"phrases": []}}, "phrases"),
    ({"tool_calls": {}}, "tool_calls"),
    ({"stability": {"fields": ["a"]}}, "at least 2"),
])
def test_broken_rules_exit_2(tmp_path, capsys, checks, message):
    assert main(["run", make_case(tmp_path / "c", checks, {"0.json": {"a": "1"}})]) == 2
    err = capsys.readouterr().err
    assert message in err and "Traceback" not in err


def test_unexpected_exception_exits_2_not_1(monkeypatch, capsys):
    def boom(target):
        raise RuntimeError("boom")
    monkeypatch.setattr(cli, "find_cases", boom)
    assert main(["run", "x"]) == 2
    assert "internal error" in capsys.readouterr().err


@pytest.mark.parametrize("content", [b'{"a": NaN}', b'{"a": Infinity}', b'{"a": "\xff"}', b""])
def test_unreadable_output_is_a_gate_failure(tmp_path, capsys, content):
    case = make_case(tmp_path / "c", {"required_fields": {"fields": ["a"]}}, {"0.json": content})
    assert main(["run", case]) == 1
    assert "invalid JSON" in capsys.readouterr().out


def test_bom_text_outputs_and_yaml_suffix(tmp_path):
    root = tmp_path / "c"
    make_case(root, {"grounding": {"numbers_in": ["text"]}}, {"0.md": "Pay **100** EUR".encode("utf-8-sig")})
    (root / "case.yml").rename(root / "case.yaml")
    assert main(["run", str(root)]) == 0
    (root / "outputs" / "1.txt").write_text("Pay 900 EUR", encoding="utf-8")
    assert main(["run", str(root)]) == 1


def test_stability_field_that_never_exists_fails(tmp_path, capsys):
    outputs = {"0.json": {"a": None}, "1.json": {"a": None}}
    assert main(["run", make_case(tmp_path / "ok", {"stability": {"fields": ["a"]}}, outputs)]) == 0
    assert main(["run", make_case(tmp_path / "typo", {"stability": {"fields": ["b"]}}, outputs)]) == 1
    assert "missing in every output: b" in capsys.readouterr().out


def test_stability_with_one_readable_output_fails(tmp_path, capsys):
    outputs = {"0.json": {"a": 1}, "1.json": b"{"}
    assert main(["run", make_case(tmp_path / "c", {"stability": {"fields": ["a"]}}, outputs)]) == 1
    assert "needs at least 2 readable outputs, got 1" in capsys.readouterr().out


def test_ingest_keeps_unicode_line_separators_and_real_line_numbers(tmp_path, capsys):
    src = tmp_path / "log.jsonl"
    src.write_bytes('{"a": "x\u2028y"}\r\n\r\n{"a": 2}\r\n'.encode())
    assert main(["ingest", str(src), "--out", str(tmp_path / "o")]) == 0
    assert json.loads((tmp_path / "o" / "0000.json").read_text(encoding="utf-8")) == {"a": "x\u2028y"}
    src.write_text('{"a": 1}\n\n\nnope\n', encoding="utf-8")
    assert main(["ingest", str(src), "--out", str(tmp_path / "p")]) == 2
    assert "line 4" in capsys.readouterr().err
    assert not (tmp_path / "p").exists()


def test_ingest_warns_about_older_files(tmp_path, capsys):
    src = tmp_path / "log.jsonl"
    src.write_text('{"a": 1}\n{"a": 2}\n', encoding="utf-8")
    main(["ingest", str(src), "--out", str(tmp_path / "o")])
    src.write_text('{"a": 3}\n', encoding="utf-8")
    capsys.readouterr()
    assert main(["ingest", str(src), "--out", str(tmp_path / "o")]) == 0
    assert "0001.json" in capsys.readouterr().err
    assert (tmp_path / "o" / "0001.json").exists()


def test_same_case_name_in_two_directories_stays_apart(tmp_path, capsys):
    rule = {"required_fields": {"fields": ["a"]}}
    make_case(tmp_path / "one", rule, {"0.json": {"a": 1}})
    make_case(tmp_path / "two", rule, {"0.json": {}})
    report = tmp_path / "junit.xml"
    assert main(["run", str(tmp_path), "--junit", str(report)]) == 1
    assert "2 cases" in capsys.readouterr().out
    assert [s.get("failures") for s in ET.parse(report).getroot()] == ["0", "1"]


def test_junit_survives_control_characters(tmp_path):
    result = runner.CheckResult("c\x1b[31m", "snapshot", "a.json", ["bad \x00 key"])
    cli.write_junit([result], tmp_path / "j.xml")
    assert ET.parse(tmp_path / "j.xml").getroot().find(".//failure").text == "bad \ufffd key"


def test_github_output(tmp_path, capsys, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    case = make_case(tmp_path / "c", {"required_fields": {"fields": ["a|b"]}}, {"0.json": {}}, name="x: y, z")
    assert main(["run", case]) == 1
    assert "::error" not in capsys.readouterr().out and not summary.exists()
    assert main(["run", case, "--github"]) == 1
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("::error"))
    assert "title=x%3A y%2C z%3A required_fields::required field missing" in line
    assert "a&#124;b" in summary.read_text(encoding="utf-8")


def test_recorded_text_cannot_inject_workflow_commands(tmp_path, capsys):
    key = "a\n::error::injected"
    case = make_case(tmp_path / "c", {"snapshot": {"expected": {}}}, {"0.json": {key: 1}})
    assert main(["run", case, "--github"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert not [x for x in lines if x.strip().startswith("::error::injected")]
    assert len([x for x in lines if x.startswith("::error ")]) == 1


def test_init_template_offers_every_check(tmp_path):
    main(["init", str(tmp_path / "f")])
    text = (tmp_path / "f" / "case.yml").read_text(encoding="utf-8")
    assert [c for c in [*runner.PER_OUTPUT, "stability"] if f"{c}:" not in text] == []
