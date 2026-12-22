# Extract step for documents — design

**Date:** 2026-12-22
**Status:** Draft, awaiting review
**Decision record:** ADR-0046 (to be added to `docs/decisions.md` with the implementation)
**Follow-on:** Design B, File Write output formats and destinations (separate spec)

## 1. Problem

A user who wants to pull structured data out of an uploaded document (a curriculum, an
invoice, a contract) cannot build that flow in the Designer today.

- The Extract step has three fields (Input, Output schema, Model). Its prompt is fixed in
  code as "Extract structured data from: …", so there is nowhere to write rules such as
  "skip header rows" or "keep codes exactly as printed".
- A long document is sent in one call. Accuracy drops on long, dense tables, and very
  large documents fail outright.
- Real-world JSON Schemas (with `$ref`, `format`, type lists) are rejected by Claude's
  strict structured output, and large ones fail with "compiled grammar is too large".
- The Extract step's default model is a generation old.

A course-extraction flow built to work around these gaps needed 43 hand-wired steps and an
off-product script that rewrote the user's schema. No user could build or maintain that.
Composer is a product: the gaps belong in the platform, solved generically.

## 2. Goal

A user builds **File Trigger → Extract → File Write → End** in the Designer, gives the
Extract step plain-language instructions, a standard JSON Schema and an optional example,
and gets one schema-checked JSON document back, for a document of any length up to the
page cap. Nothing in the platform knows about courses, invoices or any other domain.

### Non-goals

- New output formats or destinations for File Write (Design B).
- Merging in stages for results larger than one assembly reply.
- OCR for scanned PDFs.
- Live-linked instruction or schema files (for example from Google Drive).
- Changing the default model of the Agent, Guardrails, Jira and MCP steps.

## 3. Decisions

| # | Decision | Chosen | Rejected |
|---|---|---|---|
| D1 | Which step owns extraction | Extract is the dedicated document-extraction step; Agent stays the general reasoning/tools step | Fold into Agent; leave both overlapping |
| D2 | Long documents | Read in batches, then assemble with one model call | Rule-based stitching (breaks nested schemas); whole document only |
| D3 | Invalid result | Retry once with the errors, then pass it on with `valid: false` and the errors | Fail the step; per-step choice |
| D4 | Getting rules, example and schema in | Text boxes with *Load from file*; text is saved inside the workflow | Stored attachments; live-linked files |
| D5 | Models | One Model field, plus an Assembly model under Advanced | One field only; two always-visible fields |
| D6 | Whole-document cut-off | Automatic mode reads in one call below 50,000 estimated tokens | 30,000 |
| D7 | Schema checking | Add the `jsonschema` dependency (approved 2026-12-22) | Hand-written checker; Pydantic (cannot check arbitrary schemas) |

## 4. What the user sees

### 4.1 The Extract panel

| Field | Stored as | Notes |
|---|---|---|
| Document | `input` (existing) | Template; defaults to `{{lastOutput}}` as today. |
| Instructions | `instructions` | Multi-line text. *Load from file* (`.md`, `.txt`). Optional; when empty, the panel shows a hint that results are better with instructions. |
| Output schema | `jsonSchema` (existing) | JSON Schema text. *Load from file* (`.json`). Empty means free-form JSON. |
| Example output | `exampleOutput` | JSON text. *Load from file* (`.json`). Optional. Must parse as JSON. |
| Model | `model` (existing) | Default changes to `anthropic/claude-sonnet-5-5`. |
| Long documents | `documentMode` | `auto` (default), `whole`, `pages`. |
| Advanced ▸ Assembly model | `assemblyModel` | Shown only for `auto` and `pages`. Empty means use Model. |
| Advanced ▸ Pages per batch | `pagesPerBatch` | Shown only for `auto` and `pages`. Integer 1–10, default 3. |

*Load from file* reads the file in the browser and fills the box. Nothing is uploaded or
stored separately; the workflow stays self-contained, so export, import, versions and
publishing are unchanged. The box stays editable. Files over 1 MB are refused in the
browser with a message (the workflow body limit is 1 MB).

The schema box is checked as the user types: it must parse as JSON and be an object. A
full meta-schema check runs on save (§6.4).

### 4.2 What the step outputs

New steps produce:

```json
{
  "data": {},
  "valid": true,
  "errors": [],
  "warnings": [],
  "mode": "whole",
  "pages": { "total": 1, "read": 1 }
}
```

| Field | Meaning |
|---|---|
| `data` | The extracted document. With no schema, whatever JSON the model returned. |
| `valid` | `true` when `data` passed the check against the user's original schema, or when there is no schema. |
| `errors` | Schema errors after the retry, each `{ "path": "/programmes/0/name", "message": "…" }`, at most 50. |
| `warnings` | Plain sentences, for example "pages 31–33 could not be read", "schema too large for strict mode; checked after generation instead". |
| `mode` | The mode actually used: `whole` or `pages`. |
| `pages.total` / `pages.read` | Pages (or sections) in the document, and how many were read successfully. |

Later steps refer to these as `{{<step>.data}}`, `{{<step>.valid}}` and so on.

### 4.3 Existing workflows

Existing Extract steps output the extracted data directly, and flows refer to
`{{extract_1.someField}}`. To keep them working, the new shape is opt-in per step through a
stored flag, `outputShape: "v2"`.

- New Extract steps dropped from the palette, and steps generated by the AI Builder, get
  `outputShape: "v2"`.
- A step without the flag keeps the old output exactly, including the old prompt, so a
  saved workflow behaves the same after the upgrade. The new fields are ignored for such
  steps.
- The panel of an old step shows a banner: "This step uses the old output. Upgrade to get
  instructions, long-document reading and schema checks. Steps that use this step's
  output will need `.data` added." with an **Upgrade** button. Upgrading sets the flag; it
  does not rewrite references in other steps (the save-time unknown-variable warning
  already flags broken references).

## 5. How the step reads a document

### 5.1 Choosing the mode

- `whole`: always one call.
- `pages`: always batches, then assembly.
- `auto`: estimate tokens as `ceil(len(text) / 4)`. Below 50,000, use `whole`; otherwise
  `pages`.

### 5.2 Pages

- If the text contains page markers (`=== PAGE n OF m ===`, from the opt-in PDF setting),
  each marker starts a page and page numbers come from the markers.
- Otherwise the text is cut into sections of about 3,000 characters, breaking at the last
  blank line (else the last newline, else exactly) before the limit. Warnings then say
  "section 12" instead of "page 12".
- A page cap of 500 per run (setting `EXTRACT_MAX_PAGES`, default 500) is checked before
  any model call; above it the step fails with "document has N pages; the limit is 500".

### 5.3 Whole-document mode

One call to the Model with: instructions, the example (if any), and the document. The
schema is enforced with strict structured output where possible (§6.2). The result is
checked against the original schema; on failure, one retry with the errors (§6.3).

### 5.4 Page-by-page mode

**Reading.** Pages are grouped into batches of `pagesPerBatch`. Each batch makes one call
to the Model containing:

1. the user's instructions;
2. the schema as text, described as "the shape of the final result; return only the parts
   that appear on these pages";
3. the example (if any);
4. the page just before the batch, labelled "context only, do not extract from this
   page" (omitted for the first batch);
5. the batch's pages.

The reply is a plain JSON **fragment**, requested in JSON mode, not checked against the
schema (a page cannot fill every required field). The step asks for each extracted item to
carry its page number where the schema allows, and records the batch's page range itself.

Batches run with at most 4 calls in flight (setting `EXTRACT_READ_CONCURRENCY`, default 4).
A batch whose call fails or whose reply is not JSON is retried once; if it fails again the
step continues without it, adds the warning "pages a–b could not be read", and those pages
do not count toward `pages.read`.

If every batch fails, the step fails.

**Assembling.** One call to the Assembly model (default: Model) containing the
instructions, the schema, the example, and every fragment in page order, each labelled with
its page range. It is told to merge them into one document: join items split across pages,
apply headings in force from earlier pages, keep order, and drop duplicates caused by the
context page. Strict structured output is used where possible (§6.2). The result is checked
and retried once as in §6.3.

If the assembly reply is cut off by the output limit, the step fails with "result too
large to assemble in one pass".

### 5.5 Progress, cost and time

- Progress is published through the existing execution events: "Reading pages 31–33 of
  107", then "Assembling". The run view shows them as the step's live status.
- Every model call goes through `build_chat_model`, so usage is recorded in `llm_usage` and
  appears in Insights for the workflow.
- Time: an execution attempt may run for 1,740 s (`EXECUTION_MAX_RUNTIME_SECONDS`). A
  107-page document is about 36 batches, 9 rounds of 4 at about 20 s each, plus assembly:
  about 5 minutes. The 500-page cap is about 167 batches, 42 rounds: about 15 minutes plus
  assembly, which still fits. No saving of progress between batches in this version; if an
  attempt is cut off, the durable executor's bounded retry reruns the step from the start.
  The implementation plan records this limit next to `EXTRACT_MAX_PAGES` so neither is
  raised alone.

## 6. Schema handling

### 6.1 Two copies

- **Original**: the user's schema as saved. Shown in the panel and used for checking.
- **Model copy**: built from the original at run time, never stored or shown:
  - local `$ref` (`#/$defs/...`, `#/definitions/...`) replaced by the referenced schema;
    recursive references are left as a plain `{"type": "object"}` at the second visit;
  - `type: [a, b]` turned into `anyOf` of single types;
  - keywords strict mode cannot enforce removed (at least `format`, `pattern`,
    `minLength`, `maxLength`, `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum`,
    `multipleOf`, `minItems` above 1, `maxItems`, `uniqueItems`, `patternProperties`,
    `$schema`, `$id`, `$comment`, `examples`, `default`); the exact list is pinned by tests
    against the provider's documented support;
  - objects without `additionalProperties` get `additionalProperties: false`.

Everything removed from the model copy is still enforced by the check against the original.

### 6.2 Strict mode and its fallback

Strict structured output (`structured_invoke` with the model copy) is used for whole-document
calls and assembly. If the provider rejects the schema itself (for example "compiled grammar
is too large", or any 400 that names the schema), the step:

1. adds the warning "schema too large for strict mode; checked after generation instead";
2. calls again in JSON mode with the schema in the prompt;
3. does not try strict mode again for the rest of the run.

Other provider errors are not treated as schema rejections.

### 6.3 Checking and retrying

After whole-document and assembly calls, `data` is checked against the original with
`jsonschema` (Draft 2020-12, format checking on). On failure, one retry sends the reply and
the errors back to the same model and asks for a corrected document. If the retry still
fails, the step completes with `valid: false` and the errors from the retry. Later steps
decide what to do (D3).

### 6.4 Checking the schema itself

- On save, each Extract step's schema is checked against the JSON Schema meta-schema, and
  `exampleOutput` must parse as JSON. A failure is a save warning.
- Run, publish, promote, invoke and resume refuse (422) a workflow whose Extract step has an
  invalid schema or example, using the same mechanism as the existing required-branch
  validation.
- The example is not required to match the schema; if it does not, a save warning says so.

## 7. Required fix

`structured_invoke`'s JSON-mode path returns Claude 5.x replies as raw content blocks
(thinking plus text) without flattening them. The fallback in §6.2 depends on it, so the fix
(keep only text blocks, then parse) is part of this work, with a regression test using a
thinking-then-text reply.

## 8. AI Builder

The Builder's step catalogue and prompt learn the new Extract fields, so a request such as
"pull invoice totals out of PDFs into a JSON file" produces Trigger → Extract → File Write
with instructions and a schema filled in and `outputShape: "v2"` set. Covered by a Builder
test with a scripted model.

## 9. Testing

All automated tests use scripted models; no paid calls.

- **Schema copy:** `$ref` replacement, recursion guard, type lists, keyword removal,
  `additionalProperties`; the course_parse schema shape as a fixture (a neutral copy
  without institute data).
- **Checking:** a `format: date-time` or `pattern` violation is caught by the original even
  though the model copy dropped it; errors are capped at 50 with JSON-pointer paths.
- **Fallback:** a scripted "grammar too large" rejection switches to JSON mode once and
  records the warning; other 400s do not.
- **Reply blocks:** JSON mode with a thinking-then-text reply returns the parsed text.
- **Modes:** `auto` picks `whole` below 50,000 estimated tokens and `pages` above; markers
  versus sections; the context page is included and labelled; concurrency never exceeds the
  setting.
- **Assembly:** fragments arrive in page order; invalid output retries once, then
  `valid: false` with errors; a cut-off reply fails with the stated message.
- **Failures:** a batch failing twice is skipped with a warning and lowers `pages.read`; all
  batches failing fails the step; over-cap documents fail before any call.
- **Old steps:** without `outputShape`, output and prompt are byte-for-byte as before.
- **Save and run validation:** invalid schema or example gives a save warning and a 422 on
  run.
- **Frontend (vitest):** new fields, *Load from file* (including the 1 MB refusal), Advanced
  shown only for `auto`/`pages`, the live schema check, the upgrade banner.
- **Acceptance (manual, paid, with approval and a cost quote first):** build the course
  extractor in the Designer by hand: File Trigger (page markers on) → Extract (PARSING_TIPS
  as instructions; schema and example loaded from file; page by page) → File Write → End.
  Run pages 1–5 of the sample PDF (expected under $0.30) and compare with the example. Until
  Design B adds JSON output, File Write saves the JSON inside a Markdown file.

## 10. Documentation

- ADR-0046 in `docs/decisions.md`: D1–D7.
- `docs/designer-guide.md`: the Extract section rewritten; the generated step reference
  regenerated.
- In-app Documents: a "Extract data from a document" how-to using a neutral invoice example
  (added to `docs/manifest.json` and re-included in `.dockerignore`).
- `CHANGELOG.md` entry.
- `docs/deferred-backlog.md`: merging in stages, OCR, live-linked files, other steps'
  default models, saving progress between batches.

## 11. Order of work

Branch `feat/extract-step-documents` also carries two finished, generic changes that ship
with this work:

- **AI Builder reply fix:** the Builder chat showed the raw Claude 5.x reply blocks
  (thinking plus text) instead of the text; `_extract_text` now keeps only text blocks, with
  regression tests.
- **PDF page markers:** an opt-in `pageMarkers` setting on Start document fields, the File
  Trigger and `composer watch --page-markers`, giving each page an `=== PAGE n OF m ===`
  line. §5.2 uses these markers for page numbers.

0. Commit those two changes separately, ahead of the steps below.
1. Reply-block fix in `structured_invoke`; `jsonschema` dependency; schema copy and checker.
2. New Extract fields, `outputShape: "v2"`, whole-document mode, save/run validation.
3. Page-by-page reading, assembly, progress events, settings.
4. Panel UI.
5. AI Builder awareness.
6. Documentation.
7. Acceptance run (with approval).
