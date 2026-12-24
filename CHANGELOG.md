# Changelog

## 0.4.0 - 2026-12-24

### Added

- The GitHub Action works from any repository: `uses: kartsan03/ai-quality-gate@v0.4.0`. It annotates failed outputs, writes a job summary and leaves the job's own Python alone. It replaces `.github/actions/aiqg-run`, which installed the caller's checkout instead of aiqg by default.
- `tool_calls` check for agents: required, forbidden and allowed tools.
- Paths reach into lists: `items.0.name` and `items.*.name`.
- `.txt` and `.md` outputs, read as `{"text": "..."}`.
- `aiqg run --github` prints GitHub annotations and writes the job summary.
- `case.yaml` is found as well as `case.yml`. `aiqg init` adds a schema comment for editor completion.
- More built-in forbidden phrases: newer refusal wordings and leaked `<think>` tags.

### Changed

These can turn a passing case into a failing one. In each of them the old pass checked nothing or was wrong.

- `stability` with fewer than two recorded outputs is a setup error. A field that is missing from every output fails.
- `grounding.numbers_in` fails when the field is missing.
- `required_fields` rejects blank strings and empty objects.
- Empty rules (`grounding: {}`, `phrases: []`) and unknown options in `snapshot` and `json_schema` are setup errors.
- `NaN` and `Infinity` in an output are invalid JSON.
- Grounded text must start at the start of a word: `art` no longer matches `party`.
- Requires `jsonschema` 4.18 or newer.

### Fixed

- A broken regex, an invalid JSON Schema, an unreadable file or an internal error exited `1`, the code for a gate failure. They exit `2`.
- Grounding rejected correct numbers: JSON numbers such as `5868.5` for `5,868.50`, European notation (`5.868,50`) and spaces between thousands (`5 868.50`).
- A remote `$ref` in a JSON Schema was downloaded during the run. It is now a setup error.
- Forbidden phrases missed curly apostrophes and line breaks.
- `ingest` broke on U+2028 inside a string, reported wrong line numbers after blank lines, and left files from an earlier run without a word. It now warns about them.
- An output that is not UTF-8 fails that file instead of stopping the run. A byte order mark is accepted.
- Two cases with the same name were merged in reports.
- JUnit reports with control characters were not valid XML.
- On Windows, an `outputs_glob` starting with `/` crashed instead of giving a setup error.
- Grounding no longer accepts a value that is only part of a larger number in the source: an invented `10` passed against `Total due: 100 EUR`, `250` against `$1,250.00`. A zero decimal tail still matches (`1250` against `1,250.00`).
- Snapshot compares values as JSON, like stability, so `true` no longer matches `1` and `false` no longer matches `0`.

## 0.3.1 - 2026-09-05

### Added

- Composite GitHub Action at `.github/actions/aiqg-run/` (default `pip install .` from checkout; env-safe inputs) with a copy-paste workflow example in the README.
- `aiqg snapshot --update` and `aiqg run --update-snapshots` rewrite snapshot expected files from recorded outputs; hard-refused when `CI` or `GITHUB_ACTIONS` is truthy (`1`, `true`, `TRUE`, `yes`).
- `aiqg ingest` turns JSONL or stdin into `outputs/*.json` (optional `--field` dotted path).
- JSON Schema for `case.yml` (`aiqg/case_schema.json`); invalid cases exit `2` with a clear setup error.
- Docs: [with promptfoo / DeepEval](docs/with-promptfoo-deepeval.md); ingest and snapshot update covered in [recording outputs](docs/recording-outputs.md).

## 0.3.0 - 2026-09-02

### Added

- `--junit FILE` on `aiqg run` writes JUnit XML, so CI renders gate failures as annotated test results.
- `aiqg init DIR` scaffolds a working example case to edit into your own.
- Docs: [checks reference](docs/checks.md) and [recording outputs](docs/recording-outputs.md).
- CONTRIBUTING, issue/PR templates, code of conduct.

### Changed

- Malformed case files (missing required keys, unknown checks, `json_schema`/`snapshot` without a schema source, bare sections, invalid YAML) now fail with a clear setup error and exit `2` instead of a traceback.
- Output paths are printed with forward slashes on every platform.

## 0.2.0 - 2026-08-25

### Changed

- Setup errors (bad path, no cases, unknown check) exit `2`, keeping exit `1` unambiguous for gate failures.
- `--version` flag.

## 0.1.0 - 2026-07-15

### Added

- Initial release: seven deterministic checks, static HTML report, passing and regression example sets, CI workflow.
