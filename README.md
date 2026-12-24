# AI Quality Gate

[![ci](https://github.com/kartsan03/ai-quality-gate/actions/workflows/ci.yml/badge.svg)](https://github.com/kartsan03/ai-quality-gate/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/aiqg)](https://pypi.org/project/aiqg/)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Fail the build when your LLM feature or agent starts returning bad output.

You commit recorded outputs and a short YAML file of rules. `aiqg` checks the
outputs against the rules and exits `0` or `1`. It never calls a model, needs no
API key and makes no network requests, so the same files always get the same verdict.

```
$ aiqg run examples/regressions
FAIL  agent_tool_calls_regression  tool_calls  .../agent_tool_calls/outputs/bad.json
      - tool_calls: forbidden tool 'issue_refund' was called
      - tool_calls: 'escalate_to_manager' is not an allowed tool
FAIL  agent_tool_calls_regression  grounding  .../agent_tool_calls/outputs/bad.json
      - grounding: tool_calls.1.arguments.order_id='ORD-4812' not found in source
      - grounding: number '294.90' in answer not found in source
FAIL  support_ticket_classification_regression  stability  (all outputs)
      - stability: category differs across outputs: run_1.json="account_access", run_2.json="account_access", run_3.json="billing"
```

(Shortened. The full set is in [examples/regressions](examples/regressions).)

## Quick start

```
pip install aiqg
aiqg init my_feature
aiqg run my_feature
```

`init` creates a small case that passes. Replace `source.txt` and `outputs/` with
your own data, then edit the rules in `case.yml`.

## Use it in GitHub Actions

```yaml
name: ai-quality-gate
on: [push, pull_request]
permissions:
  contents: read
jobs:
  gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: kartsan03/ai-quality-gate@v0.4.0
        with:
          path: path/to/your/cases
```

Failed checks become annotations on the recorded output files (GitHub shows the
first 10), and the job summary gets a table of failures. No secrets are needed.

| Input | Default | Meaning |
|---|---|---|
| `path` | required | A `case.yml` file or a directory of cases |
| `junit` | none | Also write a JUnit XML report here |
| `html` | none | Also write a static HTML report here |
| `install` | this version | Another pip requirement to install, such as `aiqg==0.4.0` |
| `python-version` | `3.14` | Python that runs the gate. Your job's own Python is not changed |

On any other CI, run `pip install aiqg` and `aiqg run path/to/your/cases --junit junit.xml`.

## Checks

| Check | What it catches |
|---|---|
| `json_schema` | Output does not match a JSON Schema |
| `required_fields` | A field is missing or empty |
| `regex` | An ID, date or code has the wrong format |
| `grounding` | A value, number or quote is not in the source text, or citations are missing |
| `tool_calls` | An agent skipped a required tool, called a forbidden one or invented one |
| `forbidden_phrases` | Refusals, "as an AI language model", leaked `<think>` tags |
| `snapshot` | Output differs from an approved one, apart from fields you ignore |
| `stability` | Key fields change between runs of the same input |

Broken JSON in an output file is a failure of that file. The other files are still checked.

## Writing a case

```
my_feature/
  case.yml
  source.txt        # what the model was given
  outputs/
    run_1.json      # what it returned
    run_2.json
```

```yaml
name: my_feature
source_file: source.txt
outputs_glob: outputs/*.json
checks:
  required_fields:
    fields: [customer.name, items.*.sku]
  grounding:
    fields: [total, citations.*.quote]   # each value must appear in source.txt
    numbers_in: [answer]                 # so must every number in this text
  tool_calls:
    required: [lookup_order]
    forbidden: [issue_refund]
  forbidden_phrases: {}                  # {} uses the built-in list
  stability:
    fields: [total]
```

Paths reach into objects (`customer.name`), lists (`items.0.sku`) and every
element of a list (`items.*.sku`). A path that matches nothing fails the check,
so a typo cannot turn a rule off.

Outputs can also be `.txt` or `.md` files, which are read as `{"text": "..."}`.

More detail:

- [Checks reference](docs/checks.md): every check and every `case.yml` key.
- [Recording outputs](docs/recording-outputs.md): logs, JSONL, replay scripts, updating snapshots.
- [Using it next to an eval runner](docs/with-promptfoo-deepeval.md).

## Commands

| Command | What it does |
|---|---|
| `aiqg init DIR` | Create an example case |
| `aiqg run PATH` | Run the checks. Options: `--html FILE`, `--junit FILE`, `--github` |
| `aiqg ingest FILE --out DIR` | Split a JSONL log into output files. `--field response` keeps one field |
| `aiqg snapshot --update PATH` | Accept current outputs as the new snapshots. Refused in CI |

| Exit code | Meaning |
|---|---|
| `0` | All checks passed |
| `1` | At least one check failed |
| `2` | The setup is wrong: bad path, invalid `case.yml`, broken regex or schema |

`1` only ever means that the recorded outputs broke a rule.

## Limitations

- **It checks recordings.** If you change a prompt and do not record new outputs,
  the gate has nothing new to check. See
  [replay scripts](docs/recording-outputs.md#from-a-replay-script).
- **Grounding compares text and numbers, not meaning.** It finds an invented total.
  It does not find a correct number used in the wrong place, a wrong sign
  (`50` for `-50`) or a false claim in different words.
- **Snapshots are exact.** There is no fuzzy comparison.

For judging tone, relevance or meaning, use an eval tool with a model as judge
alongside this one.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). A bug report with a small `case.yml` and one
output file is very useful.

## License

[MIT](LICENSE)
