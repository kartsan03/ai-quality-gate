# Checks reference

Every check is deterministic: same inputs, same verdict, no model calls. This
page documents every check and every `case.yml` key.

## Case file anatomy

A case is a directory containing a `case.yml`, a source text file, and recorded
JSON outputs.

```yaml
name: invoice_extraction      # required; shown in reports
task_type: extraction         # optional free-form label
source_file: invoice.txt      # required; path relative to the case directory
outputs_glob: outputs/*.json  # required; glob relative to the case directory
checks:                       # required; one or more of the checks below
  ...
```

`case.yaml` works too. An output file ending in `.txt` or `.md` is read as free
text and checked as `{"text": "..."}`.

Missing required keys, unknown checks or options, empty rules, broken regexes,
invalid JSON Schemas and invalid YAML are setup errors: `aiqg` prints a message
and exits `2`.

`aiqg init` puts a `yaml-language-server` comment at the top of `case.yml`, which
gives completion and validation in editors that support it.

## Paths

Every field name is a path into the output:

| Path | Selects |
|---|---|
| `customer.name` | a key in a nested object |
| `items.0.sku` | one list element, counted from 0 |
| `items.*.sku` | that key in every element |

A path that matches nothing, including `items.*.sku` on an empty list, fails the
check.

## json_schema

Validates each output against a JSON Schema (Draft 2020-12).

```yaml
json_schema:
  schema_file: schema.json    # path relative to the case directory
  # or inline:
  # schema: {type: object, required: [total]}
```

`$ref` works inside the schema. Remote schemas are never downloaded; a `$ref` to
one is a setup error.

Failure message:

```
schema: $.total: '5' is not of type 'number'
```

## required_fields

```yaml
required_fields:
  fields: [customer.name, total]   # dotted paths into the output
```

Fails when a value is missing, `null`, a blank string, an empty list or an empty
object. `0` and `false` count as present.

```
required field missing or empty: total
```

## regex

```yaml
regex:
  fields:
    invoice_number: "^INV-\\d{4}-\\d{4}$"   # re.search semantics
```

A missing field fails; so does a present value that does not match.

```
regex: invoice_number='INV-1187' does not match '^INV-\\d{4}-\\d{4}$'
```

## grounding

Three independent options, combinable:

```yaml
grounding:
  fields: [vendor, total, citations.*.quote]   # each value must appear in the source text
  numbers_in: [answer]          # every number in the field must appear in the source
  require_citations: citations  # the field must be a non-empty list
```

Text is compared in lower case with whitespace and quote marks normalized. A value
must start at the start of a word: `art` is not found in `party`, while `refund`
is found in `refunds`.

Numbers are compared by value, whether the output has `5868.5` or `"5,868.50"`:

| In the source | Read as |
|---|---|
| `5,868.50`, `5 868.50`, `5.868,50`, `€5868.5` | 5868.5 |
| `1,250` | 1250 (a comma before three digits separates thousands) |
| `1.250` | 1.25 |
| `-50`, `-$50`, `(50)` | -50 or 50, because a dash can also be a hyphen |
| `INV-0187` | not a number, because of the leading zero |

A number never matches part of a longer one: `10` is not found in `100`.

This catches invented values, not paraphrase. See Limitations in the README.

```
grounding: total='6,868.50' not found in source
grounding: number '30' in answer not found in source
grounding: no citations in citations
```

## tool_calls

For agents. Checks which tools were called in a recorded run. Use at least one of
`required`, `forbidden` and `allowed`:

```yaml
tool_calls:
  field: tool_calls             # where the calls are; this is the default
  required: [lookup_order]      # each must be called at least once
  forbidden: [issue_refund]     # none may be called
  allowed: [lookup_order, reply_to_customer]   # nothing else may be called
```

The field is a list. Each call can be a name (`"lookup_order"`), an object with
`name`, or an object with `function.name`. Blocks with a `type` but no name, such
as text blocks, are skipped, so you can point `field` at a full `content` list.

Record `[]` when no tool was called. A missing field is a failure.

```
tool_calls: 'lookup_order' was not called
tool_calls: forbidden tool 'issue_refund' was called
tool_calls: 'escalate_to_manager' is not an allowed tool
```

To check arguments, use the other checks with a path such as
`tool_calls.*.arguments.order_id`. That needs `arguments` recorded as an object,
not as a JSON string.

## forbidden_phrases

```yaml
forbidden_phrases: {}           # {} uses the built-in list below
forbidden_phrases:
  phrases: ["i cannot help with that"]
```

Searches every string in the output, including nested ones. Case, line breaks and
curly quotes make no difference. Your own `phrases` replace the built-in list.

Built-in list:

- `as an ai language model`
- `as a language model`
- `as an ai assistant`
- `as an ai model`
- `i don't have enough information`
- `i do not have enough information`
- `i cannot assist with`
- `i can't assist with`
- `i cannot help with that`
- `i can't help with that`
- `i'm unable to assist with`
- `i'm unable to help with that`
- `as of my last knowledge update`
- `<think>`
- `</think>`

```
forbidden phrase 'as an ai language model' in output
```

## snapshot

Compares each output to an approved JSON snapshot. `ignore` drops keys
recursively before the diff — for volatile values like timestamps, confidence,
or latency.

```yaml
snapshot:
  file: expected.json           # path relative to the case directory
  ignore: [confidence, extracted_at]
```

Structural equality, no fuzzy matching. Failures show a full diff:

```
snapshot: line_items.1.total: expected '100', got '140'
snapshot: vendor: unexpected value 'Nordwind Logistics GmbH'
```

## stability

Runs once per case, not per output: every recorded output must agree on each
listed field. To use it, record the same input several times (`run_1.json`,
`run_2.json`, ...); the gate matches `outputs_glob` and sorts by filename. Fewer
than two recorded outputs is a setup error, because there is nothing to compare.

```yaml
stability:
  fields: [category, total]
```

```
stability: category differs across outputs: run_1.json="account_access", run_3.json="billing"
```

## Malformed JSON

An output file that is not valid JSON is reported as a `json_parse` failure for
that file. So are `NaN` and `Infinity`, which JSON does not allow, and files that
are not UTF-8. The run continues; the gate exits `1`.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | All checks passed |
| `1` | At least one check failed — a gate failure |
| `2` | Setup error: bad path, no cases, malformed case file, broken regex or schema |
