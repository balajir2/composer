# Extract data from a document

This walk-through builds a workflow that reads a PDF invoice, pulls out the fields you care about, and files the result. Good results go to one folder; results that do not match your schema go to a review folder.

The flow is **File Trigger, Extract, If / Else, File Write (good), File Write (review), End**. The same steps work for any document, such as a contract or a long table: only the instructions and the schema change.

## Before you start

- You can build and publish a workflow (see the [Designer guide](../designer-guide.md)).
- A File Trigger watches a folder, so the workflow must be published to run from it. A Google Drive folder is checked by the server every 15 minutes; a local folder needs the `composer watch` command running on a machine that can see it. You can also test the Extract step on its own with **Run draft** and a document upload on the Start step.

## 1. Add the File Trigger

1. Drag a **File Trigger** onto the canvas. For Google Drive, connect your account and pick the watched, processed and error folders; for a local folder, set **Source path**, **Done path** and **Error path**.
2. Set **Target input variable** to `document`, and add a `document` input with that name to the Start step.
3. Optional, Google Drive: set **File details Start input** to `file`, and add a `file` input of type JSON to the Start step. The run then gets the file's `name`, `sha256` and `sizeBytes`, used in steps 2 and 4 below.
4. Turn on **Keep PDF page markers**. Extract uses the markers to read the document page by page and to name the page in any warning. Without them the text is cut into sections of about 3,000 characters.

## 2. Add the Extract step

Add an **Extract** step after Start. Fill in its panel:

**Document.** `{{document}}`.

**Instructions.** Plain-language rules, for example:

```text
Extract the invoice header and every line item.
Copy invoice and part numbers exactly as printed.
Amounts are numbers without currency symbols.
Dates are YYYY-MM-DD. Skip page headers and footers.
```

To keep your rules in a file, use **Load from file** (`.md` or `.txt`). The text is copied into the workflow; the file is not uploaded anywhere.

**Output schema.** Any standard JSON Schema. A small invoice schema:

```json
{
  "type": "object",
  "properties": {
    "invoice_number": { "type": "string" },
    "invoice_date": { "type": "string", "format": "date" },
    "vendor": { "type": "string" },
    "currency": { "type": "string" },
    "total": { "type": "number" },
    "line_items": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "description": { "type": "string" },
          "quantity": { "type": "number" },
          "unit_price": { "type": "number" },
          "amount": { "type": "number" }
        },
        "required": ["description", "amount"]
      }
    }
  },
  "required": ["invoice_number", "invoice_date", "vendor", "total", "line_items"]
}
```

**Example output (optional).** One short, correct result in the same shape. It shows the model the style you want:

```json
{
  "invoice_number": "INV-1042",
  "invoice_date": "2026-03-14",
  "vendor": "Example Supplies Ltd",
  "currency": "USD",
  "total": 118.5,
  "line_items": [
    { "description": "Paper, A4, 500 sheets", "quantity": 10, "unit_price": 4.5, "amount": 45.0 },
    { "description": "Toner cartridge", "quantity": 1, "unit_price": 73.5, "amount": 73.5 }
  ]
}
```

Leave **Model** empty to use Claude Sonnet 5.5, and leave **Long documents** on **Automatic**: a short invoice is read in one call, and a long document is read page by page and merged. If the schema or the example is not valid JSON, the node shows a warning and the workflow will not run or publish until you fix it.

**Known values (optional).** Fields that must not come from the model, such as which file was read or when. For example `{"source.file_name": "{{file.name}}", "source.sha256": "{{file.sha256}}"}`. They are written into the result in place of the model's answer, before the schema check. A model cannot compute a checksum and will invent one, so put such fields here rather than in the instructions.

## 3. Branch on `valid`

Add an **If / Else** after Extract with this condition (it is true when the result matches the schema):

```text
{{extract_1.valid}}
```

Use your step's alias in place of `extract_1` (the Name field in snake_case). Extract passes a result on even when it still does not match the schema after one retry, with `valid` set to `false` and the reasons in `{{extract_1.errors}}`. `valid` is also `false` when some pages could not be read, so a partly read document is never treated as complete. The If / Else is where you decide what happens to it.

## 4. Write the results

Both branches use a **File Write** step with **Format** set to **JSON (.json)**: the result is saved as an indented `.json` file, and content that is not valid JSON fails the step. Set **Provider** to **Google Drive** and pick a folder, or use **Local filesystem** with a **Destination path** for a self-hosted server (on Cloud Run the server's disk is not kept).

- **True branch.** A "results" folder, **Filename** `{{extract_1.data.invoice_number}}` (or `{{file.name}}` to name it after the source file), **Content**: `{{extract_1.data}}`.
- **False branch.** A "review" folder, **Filename** `needs-review-{{extract_1.data.invoice_number}}`, **Content**: `{{extract_1}}`. The whole output includes `errors` and `warnings`, so a reviewer sees what was wrong.

Connect both File Write steps to **End**. An If / Else needs both of its exits connected before the workflow can run.

## 5. Run it and watch progress

Publish the workflow and drop a PDF in the source folder, or use **Run draft**. For a document over about 40 dense pages, the run view shows progress ("Reading pages 31-33 of 107", then "Assembling"). The result's `pages` field shows `total` and `read`: if a batch failed twice it is skipped with a warning and `read` is lower than `total`, so check that before trusting a total.

A run reads up to 500 pages. Scanned PDFs without a text layer cannot be read yet.

## If you have an older Extract step

An Extract step saved before this feature keeps its old behaviour, apart from a fix: when Claude replies in content blocks, the step now returns the parsed JSON instead of the raw blocks. Its panel shows an **Upgrade** banner. After upgrading, other steps need `.data` added (`{{extract_1.name}}` becomes `{{extract_1.data.name}}`); the save warning about unknown variables lists each reference to change.

See also: [Extract in the Designer guide](../designer-guide.md#extract).
