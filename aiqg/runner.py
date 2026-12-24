import json
import os
import re
import sys
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import jsonschema
import yaml
from referencing.exceptions import Unresolvable

from . import checks


def _resolve_under(case_dir, rel, *, label):
    """Resolve rel under case_dir; reject absolute paths and .. escapes."""
    if rel is None or str(rel).strip() == "":
        raise ValueError(f"{label}: path must be a non-empty relative path")
    rel = str(rel)
    if Path(rel).anchor:  # is_absolute() is False for /x on Windows
        raise ValueError(f"{label}: path must be relative to the case directory, got {rel!r}")
    if ".." in Path(rel).parts:
        raise ValueError(f"{label}: path escapes case directory: {rel!r}")
    case_root = case_dir.resolve()
    resolved = (case_dir / rel).resolve()
    try:
        resolved.relative_to(case_root)
    except ValueError as e:
        raise ValueError(f"{label}: path escapes case directory: {rel!r}") from e
    return resolved


def _glob_under(case_dir, pattern):
    if pattern is None or str(pattern).strip() == "":
        raise ValueError("outputs_glob: path must be a non-empty relative path")
    pattern = str(pattern)
    if Path(pattern).anchor:
        raise ValueError(
            f"outputs_glob: path must be relative to the case directory, got {pattern!r}"
        )
    if ".." in Path(pattern).parts:
        raise ValueError(f"outputs_glob: path escapes case directory: {pattern!r}")
    case_root = case_dir.resolve()
    files = []
    for path in sorted(case_dir.glob(pattern)):
        resolved = path.resolve()
        try:
            resolved.relative_to(case_root)
        except ValueError as e:
            raise ValueError(
                f"outputs_glob: matched path escapes case directory: {path.as_posix()}"
            ) from e
        if path.is_file():
            files.append(path)
    return files


def _reject_constant(name):
    raise ValueError(f"{name} is not valid JSON")


def _read_json(path):
    # utf-8-sig: files written by Windows tools often start with a BOM.
    return json.loads(path.read_text(encoding="utf-8-sig"), parse_constant=_reject_constant)


def _read_output(path):
    """Parsed JSON; a .txt or .md file is free text and becomes {"text": ...}."""
    if path.suffix.lower() in {".txt", ".md"}:
        return {"text": path.read_text(encoding="utf-8-sig")}
    return _read_json(path)


_CI_TRUTHY = {"1", "true", "TRUE", "yes"}


def _env_truthy(name):
    return os.environ.get(name, "") in _CI_TRUTHY


PER_OUTPUT = {
    "json_schema": checks.check_json_schema,
    "required_fields": checks.check_required_fields,
    "regex": checks.check_regex,
    "grounding": checks.check_grounding,
    "forbidden_phrases": checks.check_forbidden_phrases,
    "snapshot": checks.check_snapshot,
    "tool_calls": checks.check_tool_calls,
}

_CASE_SCHEMA = json.loads(
    resources.files("aiqg").joinpath("case_schema.json").read_text(encoding="utf-8")
)


@dataclass
class CheckResult:
    case: str
    check: str
    output_file: str
    failures: list
    case_file: str = ""


def _validate_case_schema(case, case_path):
    validator = jsonschema.Draft202012Validator(_CASE_SCHEMA)
    errors = sorted(validator.iter_errors(case), key=lambda e: list(e.absolute_path))
    if not errors:
        return
    e = errors[0]
    path = ".".join(str(p) for p in e.absolute_path)
    where = f" ({path})" if path else ""
    raise ValueError(f"{case_path.as_posix()}: invalid case.yml{where}: {e.message}")


def _validate_patterns(conf, case_path):
    """Broken regexes and JSON Schemas are setup errors, found before any output is read."""
    for field, pattern in conf.get("regex", {}).get("fields", {}).items():
        try:
            re.compile(pattern)
        except re.error as e:
            raise ValueError(f"{case_path.as_posix()}: regex for {field}: {e}: {pattern!r}") from e
    if "json_schema" in conf:
        try:
            jsonschema.Draft202012Validator.check_schema(conf["json_schema"]["schema"])
        except jsonschema.SchemaError as e:
            raise ValueError(
                f"{case_path.as_posix()}: invalid JSON Schema at {e.json_path}: {e.message}"
            ) from e


def load_case(case_path, *, load_snapshot=True):
    case_dir = case_path.parent
    try:
        case = yaml.safe_load(case_path.read_text(encoding="utf-8-sig"))
    except yaml.YAMLError as e:
        raise ValueError(f"{case_path.as_posix()}: invalid YAML: {e}") from e
    if not isinstance(case, dict):
        raise ValueError(f"{case_path.as_posix()}: case file must be a YAML mapping")
    conf = case.get("checks") or {}
    if not isinstance(conf, dict):
        raise ValueError(f"{case_path.as_posix()}: checks must be a mapping")
    for check_name in list(conf):
        if conf[check_name] is None:
            conf[check_name] = {}
    case["checks"] = conf
    _validate_case_schema(case, case_path)
    if "schema_file" in conf.get("json_schema", {}):
        schema_path = _resolve_under(
            case_dir, conf["json_schema"]["schema_file"], label="schema_file"
        )
        conf["json_schema"]["schema"] = _read_json(schema_path)
    if load_snapshot and "file" in conf.get("snapshot", {}):
        snapshot_path = _resolve_under(
            case_dir, conf["snapshot"]["file"], label="snapshot.file"
        )
        conf["snapshot"]["expected"] = _read_json(snapshot_path)
    _validate_patterns(conf, case_path)
    source_path = _resolve_under(case_dir, case["source_file"], label="source_file")
    case["source"] = source_path.read_text(encoding="utf-8-sig")
    case["output_files"] = _glob_under(case_dir, case["outputs_glob"])
    case["_case_dir"] = case_dir
    return case


def run_case(case_path):
    case = load_case(case_path)
    name = case["name"]
    if not case["output_files"]:
        raise FileNotFoundError(f"{case_path}: no outputs match {case['outputs_glob']!r}")

    if "stability" in case["checks"] and len(case["output_files"]) < 2:
        raise ValueError(f"{case_path.as_posix()}: stability needs at least 2 recorded outputs, found 1")

    results = []

    def add(check, output_file, failures):
        results.append(CheckResult(name, check, output_file, failures, case_path.as_posix()))

    outputs = []
    for path in case["output_files"]:
        try:
            outputs.append((path, _read_output(path)))
        except ValueError as e:  # broken JSON, NaN/Infinity or not UTF-8
            add("json_parse", path.as_posix(), [f"invalid JSON: {e}"])

    for check_name, conf in case["checks"].items():
        if check_name == "stability":
            continue
        fn = PER_OUTPUT[check_name]
        for path, data in outputs:
            try:
                failures = fn(conf, data, case["source"])
            except Unresolvable as e:
                raise ValueError(
                    f"{case_path.as_posix()}: json_schema: cannot resolve $ref {e.ref!r} "
                    "(remote schemas are never downloaded)"
                ) from e
            add(check_name, path.as_posix(), failures)

    if "stability" in case["checks"]:
        add("stability", "(all outputs)", checks.check_stability(case["checks"]["stability"], outputs))
    return results


def find_cases(target):
    target = Path(target)
    if target.is_file():
        return [target]
    cases = sorted([*target.rglob("case.yml"), *target.rglob("case.yaml")])
    if not cases:
        raise FileNotFoundError(f"no case.yml files under {target}")
    return cases


def refuse_snapshot_update_in_ci():
    if _env_truthy("CI") or _env_truthy("GITHUB_ACTIONS"):
        raise ValueError(
            "refusing to update snapshots when CI or GITHUB_ACTIONS is set "
            "(truthy: 1, true, TRUE, yes)"
        )


def update_snapshots(target):
    """Rewrite snapshot expected files from the first recorded output of each case."""
    refuse_snapshot_update_in_ci()
    updated = []
    for case_path in find_cases(target):
        case = load_case(case_path, load_snapshot=False)
        snap = case["checks"].get("snapshot")
        if not snap or "file" not in snap:
            continue
        if not case["output_files"]:
            raise FileNotFoundError(
                f"{case_path}: no outputs match {case['outputs_glob']!r}"
            )
        data = _read_output(case["output_files"][0])
        dest = _resolve_under(case["_case_dir"], snap["file"], label="snapshot.file")
        dest.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        updated.append(dest.as_posix())
    return updated


def ingest_jsonl(source, out_dir, field=None):
    """Write one JSON file per JSONL line (or stdin) into out_dir.

    Returns (written, leftover): leftover are .json files that were already there
    and that this run did not replace.
    """
    if field and "*" in field.split("."):
        raise ValueError(f"--field must point at one value, got {field!r}")
    text = sys.stdin.read() if source in (None, "-") else Path(source).read_text(encoding="utf-8-sig")
    objects = []
    # Not splitlines(): it also splits on U+2028, which is legal inside a JSON string.
    for number, line in enumerate(text.split("\n"), start=1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line, parse_constant=_reject_constant)
        except ValueError as e:
            raise ValueError(f"invalid JSON on line {number}: {e}") from e
        if field:
            obj = checks.select(obj, field)[0][1]
            if obj is checks.MISSING or obj is None:
                raise ValueError(f"line {number}: field {field!r} not found")
        objects.append(obj)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for n, obj in enumerate(objects):
        path = out / f"{n:04d}.json"
        path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(path.as_posix())
    leftover = sorted({p.as_posix() for p in out.glob("*.json")} - set(written))
    return written, leftover
