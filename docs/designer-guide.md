# Designer Guide

Everything you need to build workflows on the canvas. If this is your first time, start with [getting-started.md](getting-started.md) and the Template gallery — this guide is the reference you come back to.

**Table of contents:**

- [Concepts](#concepts) — Workflows, executions, runs, drafts
- [The canvas](#the-canvas) — Editing nodes, drawing edges, the property panel
- [Variables and references](#variables-and-references) — `{{name}}` substitution and the eval scope
- [Node reference](#node-reference) — All 26 node types
- [Templates](#templates) — The 21 reference workflows and what each demonstrates
- [Publishing workflows](#publishing-workflows) — External invoke API
- [Document uploads](#document-uploads) — PDF / DOCX / Markdown / TXT inputs
- [Patterns and recipes](#patterns-and-recipes) — Common idioms

---

## Concepts

| Term | Meaning |
|---|---|
| **Workflow** | A graph of nodes + edges authored on the canvas. Stored as JSON in Postgres. |
| **Execution** | One run of a workflow against a specific input. Has a unique `executionId`, status (`running` / `completed` / `failed` / `waiting_approval` / `canceled`), and persisted state. |
| **Draft run** | A run started from inside the canvas via the Run Draft button. Uses the unsaved canvas state — useful for iteration. |
| **Production run** | A run started via the published external-invoke endpoint (`POST /api/run/{slug}`) or via the Runs page. Uses the saved workflow definition. |
| **Template** | A workflow flagged `isTemplate=true` + `isPublic=true` that any user can clone via "Use template" on `/designer/templates`. The clone is private and unaffected by template edits. |
| **Public workflow** | `isPublic=true` — anyone in the org can read, but only the owner (or admin) can edit. |
| **Shared workflow** | The owner (or an admin) has granted another user full read+write access via "Manage access." Shared workflows show a "Shared" badge and behave identically to owned ones for the assignee — except delete and owner-transfer, which stay owner/admin-only. |
| **Production workflow** | `isProduction=true` + has an `externalSlug` — callable via `POST /api/run/{slug}` with an API key. |
| **Node alias** | The snake_case form of the node's **Name** field. Available downstream as `{{<alias>}}` (e.g. a node named `Place Picker` is `{{place_picker}}`). |

## The sidebar, account menu and theme

The sidebar is named for tasks: **Workflows**, **Run**, **History** and **Insights**, plus **Documents** and (for admins) **Admin**, which open to a list of their own pages. The sidebar stays in view while the page scrolls, and **Collapse** at its foot shrinks it to an icon rail; in the rail, Documents and Admin open as a flyout. Each group remembers whether you left it open, per browser.

The **account menu** (your email at the foot of the sidebar) holds **API keys**, **Change password**, the **Theme** switch (Light, Dark or System, which follows your operating system) and **Sign out**. The theme is saved in your browser only. Printed Documents always use the light palette.

## The canvas

**Adding a node**: drag from the left palette onto the canvas, or right-click an empty area for the quick-add menu. Each node type has a coloured icon — the colour is consistent across the palette, the canvas chip, and the run-time decoration.

**Drawing edges**: drag from a node's right-hand source handle to the next node's left-hand target handle. Branching nodes (`if-else`, `while`, `user-approval`) have **two** labelled source handles — see [conditional routing](#conditional-routing) below.

**The property panel** opens on the right when you select a node. Every node has a **Name** field — set it. The name becomes the node's alias for prompt references and is what shows up in the run trace, so spend the 5 seconds to give nodes meaningful names. The panel also shows a description-of-this-node-type at the top so you don't have to remember which one does what.

**Save vs Run Draft**: Save persists the canvas state to the workflow row. Run Draft executes the *current canvas state* (which may differ from saved) — useful for iteration. After Run Draft, the canvas decorates each node live: pulsing purple → green (completed) / red (failed). Click any completed node in the result panel to see its input and output.

**Autosave**: the canvas also saves in the background 3 seconds after you stop editing — the same status indicator next to the Save button cycles through *idle → unsaved → saving → saved* (or an error state if the save fails). Autosave doesn't replace clicking Save when you want an immediate write, but it means leaving the tab open with unpersisted edits is no longer a way to lose work. Composer also warns before you close a tab with unsaved changes.

**Sharing access**: workflow owners (and admins) can grant other users full read+write access from the workflow's settings panel ("Manage access") — search by name or email, add or remove assignees. Assignees can open, edit, and run the workflow like the owner; only the owner or an admin can manage who else has access, and only the owner can delete the workflow or transfer ownership.

### Conditional routing

When you connect from an `if-else`/`while`/`user-approval` node, the edge label is auto-set from the source handle (`true`/`false`, `body`/`exit`, `approved`/`rejected`). Every exit is required for the workflow to *run* (a `decision` in choice mode needs one per option). A half-wired canvas still **saves** — you can build in steps — but it carries a warning: the node shows an amber badge (hover for the message) and the save controls show "N problems: this workflow can't run yet" with the full list. **Run draft**, **Publish**, the external `POST /api/run/{slug}` and the Drive file trigger refuse until every exit is connected, with a message such as `User approval step "approval-1" has no "rejected" path. Connect its "rejected" handle to a step (for example End).` No execution is created. An edge that leaves a conditional node without a branch label is still rejected on save.

Two exits may lead to the same End node (for example `approved` → a step → End and `rejected` → End): they can never both fire in one run, so the End needs no Join.

### Parallel paths and steps with several inputs

A step with two or more outgoing edges starts those paths in parallel. When two or more paths lead into the same step, that step waits until it has received an input from every path that runs in parallel, then runs exactly once, so the steps after it run once too, even when the paths have different lengths. This holds for every kind of step, End steps included. A **Join** is simply an explicit merge point that does no work; it is optional, and it makes the merge visible on the canvas.

Inputs that are *alternatives* are not waited for: the two exits of an If / Else meeting again, the outcomes of an approval, or a loop coming back. Only one of them fires in a run, so the step runs when whichever path was taken arrives. A step can have both kinds of input (for example `true` leads to a step that fans out into two paths that meet at step N, while `false` leads to a step that also feeds N): N waits for the two parallel paths and takes the alternative directly, and runs once either way.

Two problems are reported on the canvas:

- **A path may not arrive** (warning only). A parallel path can finish before it reaches the waiting step, so when that happens the step does not run. For example: `Step "Send summary email" (email) waits for every parallel path, but the path through "Is it urgent?" (urgent) can finish at "End" (end) without reaching it; when that happens "Send summary email" (email) will not run.` Only a conditional step (If / Else, approval, decision, while) inside a parallel path can take that path away. This is a warning, not a refusal: the workflow still runs, and a run that ends this way completes with the output of the End that did run. If the escaping path ends at a step that is not an End (a step with nothing after it), no End finishes: the run still completes, and its output is the last step's result (`lastOutput`); the warning says so. Connect that path to the waiting step, or end it after the step, if you want the step to always run.
- **Mixed inputs that cannot be waited for** (refused). In rare shapes the parallel and alternative inputs interleave so that no single wait can express them (for example a fan-out to two If / Else steps whose branches meet). The message reads `Step "N" mixes parallel paths with alternative paths in a way it cannot wait for: the steps "A1" and "A2" run in parallel, but "A3" runs instead of one of them. Merge the parallel paths with their own Join first, then connect that Join and the alternative path to this step.` The save controls warn, and **Run draft**, **Publish**, the external API and resume refuse until it is fixed.

**Loops.** Going round a loop starts its next iteration; it is not a parallel path, so it is never waited for. Exactly two loop shapes repeat, and both are allowed with a save-time warning (`loop_repeats`, advisory, never refuses a run):

- A step fed both from a path that a step inside the loop sends out on every iteration and from another input (for example the loop's exit) runs once per iteration plus once after the loop: `Step "M" runs once per loop iteration of "Loop", plus once after the loop ends.` It never waits for a body that may run zero times. The steps after it repeat too.
- An End with a single input that a step inside the loop reaches on every iteration finishes once per iteration, as it did before this rule: `End "end2" finishes once per loop iteration of "Loop": ...`; the run's output for it is the last iteration's.

An End with several inputs reached that way is refused, because it would finish more than once: `End node 'end' can be reached once per loop iteration: ...`. Let that path rejoin the loop, or end it at a step reached only after the loop. A step reached only from inside the loop is simply part of the loop and gets no warning; a normal loop exit (`while` → exit) does not repeat.

The older refusals "Two paths collide" (two parallel paths meeting at an ordinary step before a Join) and "End reachable by parallel paths" no longer exist: such a step or End now simply waits.

A separate parallel path that goes to its own End is fine; each End that finishes contributes its output (see [`end`](#end)).

Editing a workflow while a run is paused at an approval is supported. Reordering or re-dragging edges is harmless. Changing which paths feed a waiting step (adding or removing a path into it) is not: the run's saved wait cannot carry over, so the run fails with a message to start a new run instead of finishing without it. A run paused before this rule shipped is checked on resume. It fails with a message to start a new run only if a step that now waits is mid-wait: some of its parallel paths had reached it and others had not (it already ran, or is about to run, early), or all had but it was still about to run again. Otherwise it resumes: if no path had reached the step yet, it waits for all of them and runs once; if the step had already run and the run moved on (for example parallel research, a summary, then an approval), the run simply continues.

## Build with AI

The chat panel on the canvas builds and edits the workflow from a description. Beyond placing and wiring nodes, it fills them in: agent, MCP and Jira instructions, decision prompts, Gamma prompts, which guardrail checks are on, and the model. After each build it re-checks its own work and fixes empty or inconsistent nodes automatically (up to two short extra rounds, stopping early if a round fixes nothing). Use the arrow in the panel header to collapse it to a slim rail on the right edge when you need more room for the canvas, and click the rail to bring it back. Your conversation and any unsent message are kept, and Composer remembers the choice in your browser.

Build with AI reads the workflow stored in the database and saves its changes back to that workflow. Before Composer sends any builder request—including plan approvals and other builder-card actions—it first saves canvas edits that are still unsaved, currently saving, or in an error state. This prevents a builder turn from using an older stored graph and restoring an edge or node you just changed on the canvas.

If that save fails, Composer does not run the builder request. The chat shows: “I couldn't save your latest canvas edits, so I didn't run that request. Save the canvas and try again.” Resolve the save error, save the canvas, and retry the request.

- **Models:** it chooses models only from the ones your admin has enabled. On agent and MCP nodes, a model that is unset or not enabled is treated as a mistake and corrected; other nodes keep their default.
- **Credentials:** it does not invent API tokens or keys. It asks you for them, and an MCP node with no server selected is flagged unless it has asked you for credentials.
- **Edits stay scoped:** it only checks and fixes nodes it created or changed in that turn. A node you left unfinished on purpose, or didn't mention, is not touched. A label-only edit to a node also counts as changing it, so the builder then checks that node.
- **"Remaining issues: ..." notice:** the builder could not fix everything within its rounds. The notice lists up to 5 problems, such as a node with no instructions or a `{{name}}` that matches nothing. Fix those nodes yourself in their panels, or ask the builder to fix them. These are warnings only: they never stop you saving or running.
- **"Note: ..." notice:** advice the builder passes on without changing anything, such as a parallel path that can finish without reaching a step that waits for it. The workflow runs as it is; change it only if that is not what you want.
- **Duplicate connections:** if two identical connections (same source, target and branch) exist, only the first is kept on save.

## Variables and references

Workflow state lives in `state.variables` — a flat dict keyed by name. Every node reads from and writes to it.

**Two reference syntaxes** — both work in most fields:

| Where | Syntax | Engine |
|---|---|---|
| Prompt fields, URLs, headers, free-text values | `{{name}}` or `{{node.field}}` | Substitution: walks `state.variables` by dotted path, JSON-serialises non-strings |
| Conditions (if-else, while), expressions (transform, data-transform) | `{{name}}`, `name`, or `name["field"]` | simpleeval — sandboxed Python; supports arithmetic, comparisons, method calls on strings |

The `{{...}}` Mustache form is rewritten to subscript form (`a["b"]["c"]`) before simpleeval parses it, so designers can use the same syntax everywhere.

**Auto-aliases** — every node's output is automatically available under three names:

```
state.variables["lastOutput"]                 ← whatever the most recent node wrote (clobbered each step)
state.variables["<sanitized_node_name>"]      ← e.g. "place_picker" for a node named "Place Picker"
state.variables["<sanitized_node_id>"]        ← e.g. "agent_1"
state.node_results["<original_node_id>"]      ← full record: status, input, output, timing
```

Reach for the **node-name alias** for readability. `{{lastOutput}}` is fine for one-step handoffs but breaks the moment you insert a new node between source and consumer.

**Reserved names** that user variables cannot shadow: `variables`, `lastOutput`, `node_results`. Names starting with `_` are reserved for engine internals (`_while_iterations`, `_guardrails_result`).

**Useful eval-scope helpers**:

- Functions: `int`, `float`, `str`, `bool`, `len`
- String methods: `.upper()`, `.lower()`, `.strip()`, `.split(...)`, `.replace(...)`, `.startswith(...)`
- List/dict subscripts: `xs[0]`, `obj["key"]`
- Arithmetic + comparisons: `index + 1`, `score > 0.5`, `not flag and other`

What's *not* available: `import`, `eval`, `exec`, list comprehensions, dict literals, set literals, attribute access on user dicts (use subscript: `obj["key"]` not `obj.key`).

## Node reference

The twenty-six node types, grouped by what they do.

### Flow control

#### `start`

The entry point. Declares **input variables** the runtime form (or external invoke caller) must supply.

| Field | Purpose |
|---|---|
| `inputVariables[]` | Each: `name`, `type` (`text` / `number` / `boolean` / `json` / `document` / `date` / `datetime`), `required`, `description`, `defaultValue` |

`document` inputs render as a file picker on the run form; on select the file is uploaded to `/uploads/extract-text` and the extracted plain text becomes the variable value. See [Document uploads](#document-uploads).

`date` and `datetime` inputs render a calendar picker (with a time input for `datetime`) everywhere the field is edited — the Designer panel's default-value editor, the production run form, and the Run Draft dialog — instead of a plain text box. The submitted value is always plain ISO-8601 text, exactly like a `text` field: `YYYY-MM-DD` for `date`, `YYYY-MM-DDTHH:mm:ss` for `datetime`. Downstream nodes see a regular string either way — the type only changes how the value is entered, not how it's stored or referenced.

When the user submits a JSON object as input, the Start executor **spreads its keys** into top-level variables (so `{"name": "x"}` makes `{{name}}` resolve to `x`). When they submit a string, it lands under `{{input}}`.

#### `end`

Terminates the workflow. The current `lastOutput` becomes `WorkflowExecution.output`. Multiple ends are allowed (e.g. one per branch).

An End must have at least one incoming connection from a runnable step. Several exits of if/else, approval, while or decision steps that can never fire together may share one End. An End reached by parallel paths waits for all of them and finishes once, like any other step. An End with two inputs that are neither parallel nor alternatives (both could arrive one after the other, for example two edges leaving the same approval branch, one straight to the End and one through a step) is refused, naming the two steps: `End node 'e' has incoming edges from "ua" and "w" that are neither parallel paths nor alternatives: ...`. So is an End with several inputs reached once per loop iteration (see [Parallel paths and steps with several inputs](#parallel-paths-and-steps-with-several-inputs)). If no End finishes in a run (a waiting step in front of the only End never ran), the output is the last step's result. When several different Ends finish in one run, the run output is a dict keyed by End id; when exactly one finishes, the output is its value.

#### `join`

An explicit merge point for parallel paths. Any number of incoming connections, exactly one outgoing connection. It has no settings and does no work of its own; what matters is when it runs. It is optional: any other step reached by parallel paths also waits for all of them and runs once, so a Join mainly makes the merge visible.

- **Fed by parallel paths:** it waits for every path and then runs once, so the steps after it run once too, even when the paths have different lengths.
- **Merging alternatives** (the exits of an if/else meeting again, or a loop coming back): it does not wait. It just passes through whichever path was taken.

If a step cannot be made to wait correctly, the canvas still saves but shows a warning (`join_mixed_inputs`), and the workflow will not run, publish or resume until it is fixed. A path that may not arrive (`join_lane_escapes`) is a warning only. See [Parallel paths and steps with several inputs](#parallel-paths-and-steps-with-several-inputs).

#### `if-else`

Two outgoing handles: `true` / `false`. Routes based on the **Condition** field — a simpleeval boolean expression.

```
{{check_guard.passed}}
not {{check_guard.passed}} and mode == "strict"
{{lastOutput.score}} > 0.7
```

#### `while`

Two outgoing handles: `body` / `exit`. Loops while **Condition** is truthy. Hard cap **Max iterations** (default 10, ceiling 100). The engine maintains `_while_iterations[<node_id>]` automatically so you can write `{{_while_iterations.loop_1}} <= 3`.

Body branch should chain back to the while node to loop. Exit branch fires once when the condition is false (or the cap is hit — which raises `WhileMaxIterationsError`).

#### `user-approval`

Two outgoing handles: `approved` / `rejected`. **Connect both.** The canvas saves with one missing (it shows an amber badge: `User approval step "..." has no "rejected" path`), but the workflow will not run, publish or resume until the `rejected` handle leads somewhere, even if that is just an End. Pauses execution until a reviewer responds via the runs page. The execution status flips to `waiting_approval` and a row goes into the `approvals` table. Use **Approval message** to tell the reviewer what they're approving.

The reviewer's note (if any) is available downstream as `{{node_results.<id>.output.note}}`.

Set **Approver email** (`approverEmail`) and, optionally, **Approver CC** (`approverCc`) — both support `{{variable}}` substitution — to also notify the reviewer by email the moment the node pauses. The email contains two signed one-click links, Approve and Reject; clicking either resolves the decision directly, with no Composer login required, so an external reviewer with no account can still act. Each emailed link is valid for 72 hours by default (`approval_link_ttl_hours`); after it expires, the in-app Approve/Reject controls on the runs page still work exactly as before — the emailed link is a convenience shortcut, not the only way to decide. If the workflow was edited while the run waited and can no longer run (for example a branch was disconnected), neither the in-app button nor the emailed link records a decision: the in-app call answers with the problem, and the link shows "Workflow can't continue yet". The run stays paused, so fix the workflow and decide again. Approval expiration is disabled by default (`approval_wait_timeout_hours=0`), so a durable thread may wait for months subject to retention and explicit deletion. Operators can opt the whole deployment into a positive timeout; waiting itself consumes no worker compute because state is checkpointed in Postgres.

Optionally set **Attachment path** (`attachmentPath`), substituted from workflow state — typically `{{lastOutput}}` from an upstream `file-write` node — to attach that file to the approval email. The path is bounded to a server-side directory (`approval_attachment_root`, default `/tmp/composer-attachments`) and size cap (`approval_attachment_max_bytes`, default 10 MiB); a path outside that root, a missing file, an oversized file, or any other read failure is silently skipped and the email still sends without the attachment.

#### `decision`

Branches on a **judgment call**, not a formula — the LLM/judgment-provider counterpart to `if-else`'s deterministic `simpleeval` condition. Two modes:

- **Binary** — two outgoing handles, `true` / `false`. Set **Instruction** to the yes/no question.
- **Choice** — one outgoing handle per configured **Option** (label + optional description). No condition string to write; the number and names of handles come directly from the options list.

**Provider** picks the backend: `llm` (default — routes through Composer's existing model stack, same `provider/model` convention as `agent`) or `typesafe` (TypeSafe's Jev, a purpose-built structured-decision model — reachable only from this node, never from any other node's model field). **Model** follows the selected provider's own catalog (Admin → Models & keys → Models).

Optionally add **Examples** — `{input, result}` pairs for binary mode, `{input, option}` for choice mode — folded into the judgment call as few-shot guidance. For the `llm` provider these become real few-shot conversation turns; TypeSafe has no native few-shot mechanism, so its provider folds them into descriptive `criteria` text instead — a weaker signal, not equivalent behavior.

Output: `{{<node>.decision}}` (the chosen `true`/`false` or option label) and `{{<node>.confidence}}` (0–1). `lastOutput` passes through untouched, same transparent-filter contract as `guardrails` — branching reads `decision`/`confidence`, not `lastOutput`.

See Template 21 for the reference pattern (TypeSafe-backed ticket routing) and the note at the end of [Classify and branch](#classify-and-branch) for when to reach for this instead of an `agent` + `if-else` chain.

### Compute

#### `agent`

The workhorse. Calls an LLM with optional tool access.

| Field | Purpose |
|---|---|
| `provider` + `model` | Provider dropdown (Anthropic / OpenAI / Google / Groq) + admin-curated model list. Models verified `unavailable` are auto-disabled and won't appear. |
| `instructions` | The user message. Use `{{...}}` for variables. |
| `outputFormat` | `Text` (default) or `JSON`. JSON mode invokes the provider's structured-output API and parses the result. |
| `jsonSchema` | Required when `outputFormat=JSON`. Standard JSON Schema. |
| `selectedTools` | List of qualified tool names (e.g. `tavily.tavily_search`, `firecrawl.firecrawl_scrape`). |
| `mcpServerIds` | List of admin-registered MCP server IDs. |
| `maxIterations` | LLM ↔ tool round-trips before giving up. Default 10, ceiling 100. |
| `includeChatHistory` | Pass the workflow's chat history to the agent. |

The agent loop: invoke → if response has tool calls, run them in parallel and feed `ToolMessage`s back → repeat until response has no tool calls (or cap is hit).

JSON mode + a schema makes downstream `{{<agent_name>.<field>}}` references work via Mustache substitution.

#### `mcp`

Direct MCP server invocation outside the agent loop. Calls a specific tool on a registered MCP server with a prepared argument dict — useful when the LLM-driven agent loop is overkill.

#### `transform`

Run a **simpleeval expression** over state, write the result.

| Field | Purpose |
|---|---|
| `transformScript` | Expression (no return statement — just an expression) |
| `outputKey` | Optional named state variable. When set, the result is written to *both* `lastOutput` AND `state.variables[outputKey]`. Lets compute + persist happen in one node. |

Examples: `{{index}} + 1`, `tickers[{{index}}]`, `len(results)`, `results + [{"id": current_id, "data": lastOutput}]`.

Validation rejects reserved names (`variables`, `lastOutput`, `node_results`) and underscore-prefixed names for `outputKey`.

#### `data-transform`

Map / filter / reduce a list.

| Field | Purpose |
|---|---|
| `operation` | `map` / `filter` / `reduce` |
| `collection` | Expression yielding a list (e.g. `vectorDbResults["results"]`) |
| `expression` | Per-item expression. Item bound to `itemVar` (default `item`). For reduce, `acc` is also bound. |
| `itemVar` | Override the binding name |
| `initial` | Starting value for reduce |

Example: filter chunks above a score threshold — `collection: chunks`, `expression: item["score"] > 0.5`.

#### `set-state`

Write a value into state. Substitutes `{{...}}` in the value before storing.

| Field | Purpose |
|---|---|
| `stateKey` | Variable name to write |
| `stateValue` | Value (any JSON; substitution applies recursively) |

Useful for initialising loop counters / accumulator lists, or passing a literal config to a downstream node.

#### `extract`

The step for pulling structured data out of a document: an invoice, a contract, a long table. Give it plain-language instructions and a JSON Schema describing what you want, and it returns one result that has been checked against that schema. It reads a long document in parts and merges them, so the document does not have to fit in one model call.

| Field | Purpose |
|---|---|
| **Document** | The text to read, a template. Defaults to `{{lastOutput}}`; point it at a `document` input such as `{{document}}`. |
| **Instructions** | Rules in plain language, such as "skip header rows" or "copy codes exactly as printed". *Load from file* accepts `.md` and `.txt`. |
| **Output schema** | Any standard JSON Schema (2020-12), including `$ref`, `format` and lists of types. A `$ref` must point inside the schema (`#/...`); references to other files or web addresses are not supported. A pattern with a repeat inside a repeat (such as `^(a+)+$`) is refused because it could make checking very slow. *Load from file* accepts `.json`. |
| **Example output** | Optional. One small example of a good result, as JSON. It shows the model the shape and style you expect. *Load from file* accepts `.json`. |
| **Model** | The model that reads. Empty means Claude Sonnet 5.5. |
| **Long documents** | **Automatic** (default), **Whole document** or **Page by page**. See below. |
| **Known values** | Optional. A JSON object of result field paths to values the run already knows, such as `{"document.sha256": "{{file.sha256}}"}`. See below. |
| **Advanced** | Shown for Automatic and Page by page only. **Assembly model** (defaults to Model) merges the parts; **Pages per batch** is 1 to 10, default 3. |

**Load from file** reads the file in your browser and puts its text in the box. The text is saved inside the workflow: nothing is uploaded separately, so later changes to the file on disk do not change the workflow until you load it again. Files over 1 MB are refused.

**What it returns.**

| Field | Meaning |
|---|---|
| `data` | The extracted result, in the shape of your schema. |
| `valid` | `true` when `data` matches the schema and every page was read. `false` when it still does not match after one retry, or when a batch of pages could not be read. |
| `errors` | When `valid` is `false`, a list of `{path, message}` items (at most 50). |
| `warnings` | Things worth knowing, such as a skipped batch or "schema too large for strict mode; checked after generation instead". |
| `mode` | How the document was read: whole document or page by page. |
| `pages` | `{total, read}`. `read` is lower than `total` when a batch failed and was skipped. |

Later steps use `{{extract_1.data.invoice_number}}` (with your step's alias in place of `extract_1`). A result that does not match the schema is still passed on, so you decide what happens to it: put an If / Else on `{{extract_1.valid}}` and send the invalid ones to a review folder (see [Extract data from a document](how-to/extract-data-from-a-document.md)).

**Long documents.**

- **Automatic** reads the whole document in one call when it is under about 50,000 estimated tokens (roughly 40 dense pages) and page by page otherwise.
- **Whole document** always uses one call.
- **Page by page** always reads in batches, then makes one more call that merges everything into one result.

Pages come from PDF page markers: tick **Keep PDF page markers** on the document input or the File Trigger (see [Document uploads](#document-uploads)). Without markers, the text is cut into sections of about 3,000 characters and warnings say "section 12" instead of "page 12". In page-by-page mode, batches are read in parallel (4 at a time by default) and each batch also sees the previous page as context. A batch that fails twice is skipped with a warning. The run view shows progress as it goes ("Reading pages 31-33 of 107", then "Assembling"). A run reads at most 500 pages.

**Known values.** Some fields must not come from the model: a file's name or checksum, the time the run started. A model cannot compute a checksum and will invent one. Each entry maps a field path in the result (dots for nested fields: `document.sha256`) to a value, usually a `{{...}}` reference. After every model reply, and before the schema check, the value is written at that path in place of whatever the model put there; missing objects along the path are created. A value that is exactly one reference keeps its type (a number stays a number); other text is substituted as text. A reference with nothing behind it in the run fails the step, rather than writing `{{file.sha256}}` into the result. So does a path that runs into a list or text in the result. A path with an empty part (`document..sha256`) is a save warning that blocks running. The run's start time is `{{state.nodeResults.start.startedAt}}` (with your Start step's id in place of `start`).

**Schema notes.** The model works from a simplified copy of your schema (references inlined, keywords it cannot enforce such as `format`, `pattern` and length limits dropped). Your full schema is enforced afterwards on the result. If Claude refuses the schema as too large for its strict mode, the step switches to a looser mode, adds a warning and still checks the result.

**Save warnings.** A schema that is not valid JSON Schema (including a `$ref` that points nowhere or a pattern with a repeat inside a repeat), or example text that is not JSON, shows a warning on the node and blocks running and publishing until you fix it. An example that does not match the schema is only advice and does not block. An admin-disabled Model or Assembly model refuses the run, as for the Agent step.

**Extract steps from before this feature.** An Extract step saved earlier keeps its old behaviour and output exactly, apart from a fix: when Claude replies in content blocks, the step now returns the parsed JSON instead of the raw blocks. Its panel shows an **Upgrade** banner. After upgrading, other steps that used its output need `.data` added (`{{extract_1.name}}` becomes `{{extract_1.data.name}}`); the save warning about unknown variables lists each one. New Extract steps, from the palette or the AI Builder, start upgraded.

#### `note`

Visual annotation on the canvas. No-op at run time — purely for documentation. Drag onto the canvas, write a markdown comment, leave it there as a sticky-note.

### Integrations

#### `http`

Make an HTTP call.

| Field | Purpose |
|---|---|
| `httpUrl` | URL (Mustache substitution applies) |
| `httpMethod` | `GET` / `POST` / `PUT` / `PATCH` / `DELETE` |
| `httpHeaders` | Dict — values substituted |
| `httpBody` | Optional body (substitution applies recursively to dicts/lists) |
| `responsePath` | Optional dotted path into the JSON response (e.g. `chart.result[0].meta`) — output is just that subtree |

#### `vector-db`

Query OR upsert against Pinecone / Qdrant / Chroma / Weaviate / Milvus.

| Field | Purpose |
|---|---|
| `vectorDbProvider` | Which DB |
| `vectorDbEndpoint` / `vectorDbApiKey` / `vectorDbCollection` | Connection |
| `vectorDbOperation` | `query` (default) or `upsert` |
| `vectorDbQueryPrompt` | (query) Text to embed and search with |
| `vectorDbTopK` / `vectorDbScoreThreshold` | (query) Result tuning |
| `vectorDbDocuments` | (upsert) simpleeval expression yielding chunks — list of `{id?, text, metadata?}`, list of strings, OR a single string |
| `vectorDbChunkSize` / `vectorDbChunkOverlap` | (upsert) Char-window auto-chunking when input is a single string |
| `vectorDbEmbeddingProvider` / `vectorDbEmbeddingModel` / `vectorDbDimension` | Embedding config |

Query output: `{query, results: [{id, score, text, metadata?, vector?}], total, provider, collection, dimension}`.

Upsert output: `{operation, provider, collection, inserted_count, ids, dimension}`. IDs are stable (sha1/uuid5 hashes of chunk text) so re-running the same input overwrites the same vectors instead of duplicating.

#### `join-chunks`

Stitch a list of chunks into a single string. Pairs naturally with `vector-db` query results or any list of text-bearing dicts.

| Field | Purpose |
|---|---|
| `joinChunksVariable` | Name of the state variable holding the chunks (must be a list) |
| `joinChunksSeparator` | Between chunks (default `\n\n`) |
| `joinChunksPrefix` / `joinChunksSuffix` | Around each chunk |
| `joinChunksIncludeMetadata` | Append `[metadata: {...}]` per chunk |

Chunks are read by checking, in order: `chunk["content"]`, `chunk["text"]`, `chunk["page_content"]`, then JSON-stringified as a fallback.

#### `guardrails`

Concurrent LLM-classifier safety filter on the upstream output.

| Field | Purpose |
|---|---|
| `piiEnabled` / `moderationEnabled` / `jailbreakEnabled` / `hallucinationEnabled` | Toggle each check |
| `actionOnViolation` | `block` (raise error) or `warn` (continue, expose verdict) |
| `model` | Optional override (default Haiku) |

Pass-through behaviour: `lastOutput` is **not** overwritten — upstream content keeps flowing. Verdict is exposed via the auto-aliased node handle:

```
{{<node_alias>.passed}}        ← boolean
{{<node_alias>.violations}}    ← list, e.g. ["PII detected"]
{{<node_alias>.message}}       ← human-readable summary
```

Branch on `{{<node_alias>.passed}}` with an `if-else` to deliver-or-redact.

**No verdict means failure, not a pass.** Each check asks the model for a single YES or NO. If the reply holds neither (it is empty, contains only reasoning, or is prose with no verdict), the node fails with `Guardrail check returned no verdict` in both `block` and `warn` modes. `warn` only softens *detected* violations. A check that could not decide is never counted as safe. Retry, or pick a model that answers directly.

#### `gamma-ai`

Generate a slide deck via [Gamma](https://gamma.app)'s API.

| Field | Purpose |
|---|---|
| `prompt` | Outline / brief / source text |
| `format` | `presentation` / `document` / `social` |
| `textMode` | `generate` (expand outline) / `condense` (summarise source) / `preserve` (verbatim) |
| `numCards` | Approximate slide count |
| `textAmount` | `brief` / `medium` / `detailed` |
| `imageSource` | `aiGenerated` / `unsplash` / `webFreeToUseCommercially` etc. |
| `language` | ISO code |
| `exportAs` | `web` (URL only) / `pptx` / `pdf` |

Polling: 60s initial, 10s poll, 4-min cap. Output includes the Gamma URL and (if `exportAs ∈ {pptx, pdf}`) the download URL.

#### `email`

Send a deterministic workflow email through Resend.

| Field | Purpose |
|---|---|
| `emailProvider` | Provider. Currently `resend`. |
| `emailFrom` | Optional sender address. Leave it empty to send from the platform's verified sender (`RESEND_FROM_EMAIL`). A From that renders empty after substitution (for example `{{sender}}` when `sender` has no value) also uses the platform sender. Friendly format like `Reports <reports@example.com>` is accepted. |
| `emailTo` / `emailCc` / `emailBcc` | Recipients. Comma, semicolon, and newline separated lists are accepted. |
| `emailReplyTo` | Optional reply-to address. |
| `emailSubject` | Subject line. Mustache substitution applies. |
| `emailBodyType` | `html` or `text`. |
| `emailBody` | Body content. Mustache substitution applies. |
| `emailIdempotencyKey` | Optional Resend idempotency key to avoid duplicate sends on retries. |

Output: `{provider, messageId, to, cc, bccCount, subject, status}`. Use a `user-approval` node before `email` for workflows where a human should review content before distribution.

**Resend sender rules:** if you set `emailFrom`, its domain must be verified in the Resend account and allowed by the API key. For example, if Resend has verified `example.com`, use `Reports <reports@example.com>` as the sender. The recipient can be Gmail/Outlook/etc.; the sender cannot be `gmail.com` unless that domain is verified in your Resend account, which normal users cannot do. If the domain is not verified, the run fails with an error naming the domain; either verify it in Resend (Domains) or clear `emailFrom` so the platform's verified sender is used. The AI Builder leaves `emailFrom` empty unless you give it an address.

**Recommended key type:** use a Resend **Sending access** key restricted to the verified sending domain. In Admin → Models & keys → API keys, Composer may report "Resend sending-only key accepted; domain listing is restricted." That is a successful least-privilege check, not a delivery error. Full-access keys are only needed for broader Resend administration outside Composer.

#### `arcade`

Per-user OAuth-mediated tool calls (Google Docs, Slack, etc.) via [Arcade](https://arcade.dev).

| Field | Purpose |
|---|---|
| `arcadeTool` | Tool ID (e.g. `Google.CreateDocument`) |
| `arcadeInput` | Argument dict (substitution applies) |
| `arcadeUserId` | Per-user identifier (typically `{{input.user_id}}`) |

If the user hasn't authorised Arcade for the requested scope, the executor pauses with an interrupt — the runs page shows an "Authorise" button. Once they finish OAuth in Arcade's UI, click Resume; execution continues. Reuses the same interrupt machinery as `user-approval`.

#### `jira`

Agentic Jira Cloud access (create, search, update, transition, and comment on issues) via REST API v3. Unlike the shared MCP/tool-provider credentials used elsewhere, Jira credentials are entered directly on the node — per-node, per-workflow, no shared connection required.

| Field | Purpose |
|---|---|
| `domain` | Jira Cloud domain (e.g. `your-org.atlassian.net`). |
| `email` | Jira Cloud account email used for Basic auth. |
| `apiToken` | API token from [id.atlassian.com/manage/api-tokens](https://id.atlassian.com/manage/api-tokens). |
| `instructions` | Prompt describing what the node should do; the LLM picks which Jira tool(s) to call. |
| `model` | Optional `provider/modelId` override; falls back to a default model. |
| `maxIterations` | Cap on the tool-call ↔ LLM-response loop (default 10, hard ceiling 100). |

**Credential storage:** the API token is encrypted at rest (AES-256-GCM) the moment the workflow is saved, and every API response redacts it to a fixed `••••••••` marker — the plaintext or ciphertext never leaves the server after the initial save. The designer's Jira panel treats an unchanged, redacted field as "keep the existing token"; typing a new value replaces it. The token is only decrypted in-memory, server-side, at execution time.

Output: `{lastOutput}` — the model's final text response after any tool calls complete.

#### `confluence`

Deterministic (no LLM) Confluence Cloud page operations via REST API v1. Like `jira`, credentials are entered directly on the node — per-node, per-workflow, no shared connection required.

| Field | Purpose |
|---|---|
| `domain` | Confluence Cloud domain (e.g. `your-org.atlassian.net`). |
| `email` | Confluence Cloud account email used for Basic auth. |
| `apiToken` | API token from [id.atlassian.com/manage/api-tokens](https://id.atlassian.com/manage/api-tokens). |
| `operation` | `create_or_update_page` (default) / `get_page` / `get_property` / `set_property`. |
| `spaceKey` / `parentPageId` / `title` / `bodyStorageHtml` / `labels` | Used by `create_or_update_page` / `get_page` — `bodyStorageHtml` is Confluence's storage-format HTML, not Markdown. |
| `pageId` / `propertyKey` / `propertyValue` | Used by `get_property` / `set_property` — page content-properties are a simple per-page key/value store, handy for stamping a workflow-run marker or version tag onto a page without editing its body. |

**Credential storage:** the API token is encrypted at rest and redacted on every read, the same `encrypt_marked`/`decrypt_marked` pattern `jira` uses — the plaintext or ciphertext never leaves the server after the initial save.

Output varies by operation: `create_or_update_page`/`get_page` return the page object (id, title, version, links); `get_property`/`set_property` return the property object.

#### `file-trigger`

Visual-only, like `note` — never executes; `graph_builder` skips it when building the execution graph. It's a configuration surface, not a step in the flow. Two provider modes, both watching for new files and feeding extracted text into a **published (production)** workflow the same way — they differ only in who does the polling.

**`provider: "local"`** — the actual folder-watching happens outside the graph entirely, in a separate `composer watch` CLI process you run yourself.

| Field | Purpose |
|---|---|
| `provider` | `local` |
| `sourcePath` | Folder to watch for new files. |
| `destPath` | Folder a file is moved to after a successful trigger. |
| `errorPath` | Folder a file is moved to if extraction or the trigger call fails. |
| `targetInputVariable` | Name of the Start node's input variable the extracted file text populates. |
| `pollIntervalSeconds` | How often the CLI polls `sourcePath`, in seconds (default 30). |
| `pageMarkers` | Optional, PDF only. When on, the PDF's text keeps every page under an `=== PAGE n OF N ===` line (see [Document uploads](#document-uploads)). For `local`, pass `--page-markers` to `composer watch`. |

Dropping a `file-trigger` node on the canvas documents intent — by itself it does nothing at run time. To make it live: publish the workflow (see [Publishing workflows](#publishing-workflows)) and run `composer watch --api-url <backend> --slug <externalSlug> --api-key ck_... --source <sourcePath> --dest <destPath> --error <errorPath> --target-var <targetInputVariable> --interval <pollIntervalSeconds>` from a machine that can see those folders. The CLI polls `sourcePath`; a file must appear unchanged across two consecutive polls before it's claimed (guards against reading a file that's still being copied). Once claimed, it extracts plain text (`.txt` / `.md` / `.markdown` / `.pdf` / `.docx`) and calls `POST /api/run/{slug}` — the same external-invoke endpoint any other production trigger uses — with `{targetInputVariable: <extracted text>}` as input. On success the file moves to `destPath`; on extraction or trigger failure it moves to `errorPath` instead, and the loop moves on to the next file. If the workflow cannot run yet (HTTP 422), the file stays in place and the CLI backs off for that workflow: it skips its files for a window that starts at the poll interval and doubles on each consecutive 422, up to 15 minutes, then retries, so a workflow you fix in the Designer is picked up within 15 minutes. `local` is a genuinely local process — it has to run on whatever machine can see the folder, since the hosted backend has no visibility into your local disk.

**`provider: "google-drive"`** — polled server-side; no local process required. Connect your Google account from the node's property panel (a Google Picker lets you pick the watched folder, and optionally a processed/error folder), which stores an OAuth connection (`CloudStorageConnection`) rather than a plain path.

| Field | Purpose |
|---|---|
| `provider` | `google-drive` |
| `connectionId` | The OAuth connection created via the panel's "Connect Google Drive" flow. |
| `driveFolderId` | The watched Drive folder (picked via the Google Picker). |
| `targetInputVariable` | Same meaning as the local mode. |
| `pageMarkers` | Same meaning as the local mode; the server-side poller reads it from the node. |
| `fileInfoVariable` | Optional. Name of a second Start input (type JSON) that receives the file's details: `{"name": "syllabus.pdf", "sha256": "<hex>", "sizeBytes": 3412434}`. The checksum is of the bytes read from Drive. Later steps can name their output after the file (`filename: "{{file.name}}"` on a `file-write`) or record which file was read (an Extract step's **Known values**). Declare it on the Start step too. Unset, only the text is passed. |
| `driveProcessedFolderId` / `driveErrorFolderId` | Optional. When set, a successfully- or unsuccessfully-processed file is also visibly relocated there (mirroring `destPath`/`errorPath`'s visible-move behavior) in addition to the permanent claim marker below. Leave unset and processed files just stay in place with no visible sign they were handled — still safely never reprocessed, just not visually moved. |

A Cloud-Scheduler-triggered `POST /internal/poll-file-triggers` endpoint polls every production workflow's Drive file-trigger node every 15 minutes (`pollIntervalSeconds` is meaningful for the local/CLI case only — Drive triggers don't use it). Claim tracking uses a Drive `appProperties` marker on each file rather than a move, so a file is never reprocessed even without a processed-folder configured. A file is marked (and moved to the processed folder) when its run **starts**: a run that fails later shows in History, and the file is not moved to the error folder. The error folder is for files that could not be read or could not start a run.

#### `file-write`

Writes generated content to a file on the server (`local`) or in a Google Drive folder (`google-drive`). On Cloud Run the server's disk does not last, so use Google Drive there. Unlike `file-trigger`, this is a real executing node — it sits mid-flow like `email` or `jira`.

| Field | Purpose |
|---|---|
| `provider` | Storage provider name. Plain string rather than a fixed choice — an unrecognised provider raises at execution time rather than being rejected when the workflow is saved. |
| `connectionId` / `driveFolderId` | (`google-drive` only) The Drive connection and the folder to write into, picked in the panel as on `download-pdf`. Only the run's own user's connections can be used. `destinationPath` is ignored. A file with the same name in that folder is updated in place, not duplicated. Both are required; a missing one fails the step. |
| `destinationPath` | (`local` only) Folder to write into (substitution applies). Rejected if it resolves to blank/empty — the node refuses to fall back to writing into the server process's current working directory. |
| `filename` | Bare filename **without an extension** — `format` always supplies it (e.g. `filename: "{{project_name}}-BRD"` with `format: pdf` writes `<project_name>-BRD.pdf`). Defaults to `output` if left blank. Rejected if it contains `/` or `\`, or is `.` or `..` (a name such as `Q1..final` is fine) — use `destinationPath`, not the filename, for a nested output directory. |
| `format` | `md` (default) / `docx` / `pdf` / `html` / `json`. |
| `content` | Markdown source (Mustache substitution applies) for `md`/`docx`/`pdf`; raw HTML source for `format: html` — no Markdown parsing happens in that case, `content` is written through as-is; JSON text for `format: json`, typically an Extract step's result: `{{report_kpis.data}}`. |

Conversion: `json` content must parse as JSON; it is written indented by two spaces, non-ASCII characters kept, and content that does not parse fails the step without writing anything. `md` and `html` are both written as-is (UTF-8 bytes, no conversion — `html` just skips the Markdown step `md` also skips). `docx` and `pdf` both parse the Markdown and render headings, paragraphs, bullet/numbered lists, tables, and bold/italic/inline-code onto the target format — a purpose-built renderer for structured, table-heavy documents (BRDs and similar), not a full-fidelity general-purpose Markdown converter. The PDF path blocks all external resource resolution (images and any other remote reference are refused) so rendering a workflow's Markdown can't be turned into an outbound request against attacker-chosen infrastructure; both the DOCX and PDF renderers also disable raw-HTML passthrough so bracket placeholders like `<Client Name>` render as literal text instead of silently vanishing.

Output: `{lastOutput}` is the full path the file was written to (e.g. `/data/out/report.pdf`, or `drive://<folder id>/report.json` for Google Drive) — reference it downstream as `{{<node_alias>.output}}`, for example to mention the file in a follow-up email.

#### `download-pdf`

Renders HTML or Markdown content straight to a PDF and writes it via a storage provider — the PDF-producing counterpart to `file-write`, broken out as its own node type (rather than just another `file-write` format option) because PDF rendering needs an explicit input-format choice up front.

| Field | Purpose |
|---|---|
| `inputFormat` | `html` or `markdown` — which parser renders `content`. |
| `content` | Source content (Mustache substitution applies). |
| `provider` | `local` (default) or `google-drive`. |
| `destinationPath` | (local only) Folder to write into. Rejected if blank, same guard as `file-write`. |
| `connectionId` / `driveFolderId` | (google-drive only) An OAuth connection created via the panel's "Connect Google Drive" flow, and the destination folder picked via the Google Picker. Both required when `provider: google-drive` — there's no default destination to fall back to. |
| `filename` | Bare filename without an extension — `.pdf` is always appended. Defaults to `output`. Rejects `/`, `\` and any `..` in the name (stricter than `file-write`). |

Same SSRF-blocking rendering guarantee as `file-write`'s PDF path (shared implementation, `src/conversion/_pdf_security.py`) — no external resource resolution, no raw-HTML passthrough on the Markdown path.

Output: `{lastOutput}` is the full path written — `drive://<folderId>/<filename>.pdf` for Google Drive, or the local filesystem path otherwise.

## Insights

Path: `/designer/insights` (**Insights** in the sidebar).

Shows how the workflows you own are doing over the last 24 hours, 7, 30 or 90 days: run count, success rate, median run time, a daily volume chart, failures by reason with guidance, the slowest workflows and steps, how long approvals waited, and LLM tokens by day and by workflow.

- **Scope.** Only workflows you own. Workflows shared with you are not included. If someone else runs one of your workflows, their run is counted, but you see no run link or error text for it, only "Run by another user".
- **Success rate** is completed divided by completed plus failed; canceled runs are not counted in it.
- **Slowest steps** are sampled over your 2,000 most recent runs in the range.
- **Approval wait** only covers approvals decided since 2026-11-27.
- **LLM tokens** are counts only, for model calls made inside workflow runs (AI Builder chats are not counted), and start when Insights shipped.

## Documents

Path: `/docs` (**Documents** in the navigation, for every signed-in user).

- **Guides.** This guide, the getting-started and admin guides, the API reference and the operations runbooks, each with a "last updated" date.
- **Search.** Press **Ctrl+K** (or `/`) on any documentation page to search every page and every step, and Enter to open the top result.
- **Flow definitions.** One page per step type (**Steps**), generated from the same catalog the AI Builder uses: what the step does, each setting with its type, default and description, and which credentials it needs. It is the quickest way to check a setting you are unsure of.
- **Workflow pages (Workflows under Flow definitions).** A page for each workflow you own or are assigned, listing its steps in order with links to their reference, its inputs, any save warnings and a read-only diagram. The page shows **Open in Designer** only to the owner (and admins), and secrets in step settings are masked.

## Templates

The 21 templates seeded by `scripts/seed_templates.py`. Open the gallery at [/designer/templates](http://localhost:3000/designer/templates). For a walkthrough of exactly which parameters to set on each one, see [user-training-flow-setup.md](user-training-flow-setup.md).

| # | Name | Demonstrates | External deps |
|---|---|---|---|
| 1 | Simple Agent | Start → Agent → End — basic Q&A | LLM key |
| 2 | Web Research Agent | Tavily-tooled agent | LLM + Tavily |
| 3 | Scrape and Summarise | Firecrawl + chained agents (`{{lastOutput}}` handoff) | LLM + Firecrawl |
| 4 | Guardrails + Branching | Guardrails pass-through + `{{<node>.passed}}` branching | LLM only |
| 5 | Multi-Company Stock Analysis | Multi-source HTTP synthesis (Yahoo Finance) | LLM only |
| 6 | Yahoo Finance Stock Report | HTTP → Extract → Agent narrative | LLM only |
| 7 | Amazon Product Research | Firecrawl scrape → Extract → Recommendation | LLM + Firecrawl |
| 8 | Human-in-the-Loop Approval | user-approval + branched approve/reject | LLM only |
| 9 | Zillow Property Finder | Firecrawl + Extract + data-transform filter + Agent | LLM + Firecrawl |
| 10 | While-loop with Accumulator | Real iterating loop with `transform.outputKey` | LLM only |
| 11 | RAG (Vector DB + Join Chunks) | Query a vector DB, stitch chunks, RAG answer | LLM + vector DB + OpenAI embeddings |
| 12 | Document Ingestion (Vector DB Upsert) | Upload PDF/DOCX/MD/TXT → chunk → embed → upsert | LLM + vector DB + OpenAI embeddings |
| 13 | Meeting Transcript to Action Items | Document upload → JSON extraction → email drafting | LLM only |
| 14 | Customer Support Triage | Classify-and-branch — pure-LLM, no external deps | LLM only |
| 15 | Gamma AI Presentation Generator | Tavily research → outline → gamma-ai slides | LLM + Tavily + Gamma |
| 16 | Code Review Assistant | Agent JSON + guardrails on output + branched delivery | LLM only |
| 17 | Lead Enrichment | Multi-source research + structured CRM JSON | LLM + Tavily + Firecrawl |
| 18 | Approved Email Distribution | Agent drafts HTML → human approval → Resend email delivery | LLM + Resend |
| 19 | Arcade Tool Call | `arcade` node OAuth pause/resume against Arcade.dev | LLM + Arcade |
| 20 | File Watch to Summarize and Email | `file-trigger` (visual) + `composer watch` CLI → Agent → Email | LLM + Resend + `composer watch` |
| 21 | Decision Node Routing (TypeSafe Jev) | `decision` choice mode → per-department agents, TypeSafe provider | TypeSafe key + `jev-latest` model row |

Templates are owned by `userId=null` so no one can edit them through the API — clicking "Use template" creates a private user-owned copy. Edit the seed script + re-run to update the gallery.

## Publishing workflows

Three steps to make a workflow callable as `POST /api/run/{slug}`:

1. **Settings → Publish** — pick a URL-safe slug (e.g. `my-workflow`). The slug is globally unique. Publishing flips `isProduction=true`.
2. **Generate an API key** at [/runs/api-keys](http://localhost:3000/runs/api-keys). The plaintext `ck_...` value shows once.
3. **Call the endpoint**:
   ```bash
   curl -X POST "https://composer.example.com/api/run/my-workflow" \
     -H "Authorization: Bearer ck_YOUR_KEY" \
     -H "Content-Type: application/json" \
     -d '{"input": {"question": "..."}, "sync": true, "timeoutSeconds": 90}'
   ```

**Authz**: Public workflows are callable by any valid API key. Private workflows are callable only by the owner's keys (or an admin's key).

**Async by default**: Returns `{executionId, workflowId, status: "running", streamUrl}`. Connect to the `streamUrl` WebSocket for live events. Pass `"sync": true` to wait inline (max 300s); on timeout the call falls back to async shape.

The endpoint URL is shown on the canvas top bar (and on the Settings page) once published, with a one-click copy button.

## Document uploads

Start node inputs with `type: "document"` render as a file picker on the run form. Supported: `.txt`, `.md`, `.markdown`, `.pdf`, `.docx`, plus `.rst` and `.log`. Hard cap **10 MB**.

On select, the file is sent to `POST /uploads/extract-text` which extracts plain text in-memory and returns it. The form stashes the text as the input variable's value — downstream nodes see a regular string and reference it as `{{<variable_name>}}` like any other text input.

**PDF page markers (opt-in).** Tick **Keep PDF page markers** on a `document` input (it stores `pageMarkers: true` on the input variable) and a PDF arrives with every page, blank or unreadable ones included, under its own line:

```
=== PAGE 1 OF 4 ===
<text of page 1>

=== PAGE 2 OF 4 ===

=== PAGE 3 OF 4 ===
<text of page 3>
```

`n` is the page's position in the file (page 1 is the first page, whatever the footer prints) and `N` is the file's page count, so a step that must cite where something came from can do so. The upload request is `POST /uploads/extract-text?page_markers=true`. Off, the text is joined as before and blank pages are left out. Other file types are unaffected. A caller of `POST /api/run/{slug}` that sends its own text can use the same format.

No persistent storage. The file's bytes are gone after extraction. For workflows that need to keep the source around, hook up an HTTP node to fetch from your own storage.

The natural ingest pipeline (Template 12) is **Start (file picker) → vector-db upsert (auto-chunks the extracted text)** — three nodes total. The vector-db executor's char-window chunking is opinionated but cheap; for production you'd typically pre-chunk upstream and pass a list to vector-db instead of a string.

## Patterns and recipes

### Compute and persist in one node

`transform.outputKey` collapses what used to be `transform → set-state` into a single node. Use it for loop counters, accumulators, and any "compute X and store as Y" step.

```
transform script:    {{index}} + 1
outputKey:           index
```

### Real loops with accumulators

Template 10 is the canonical reference. Pattern:

```
set-state index=0  →  set-state results=[]  →  while (index < len(items))
                                                ├─body─→ … work … → transform: results + [...]  → outputKey=results
                                                │                  → transform: index + 1       → outputKey=index
                                                │                  → (loop back to while)
                                                └─exit─→ final agent reads {{results}}
```

### Classify and branch

Template 14 is the cleanest reference for the hand-rolled version. Pattern: agent in JSON mode emits a classification → if-else condition is `{{<classifier>.<some_boolean>}}` → specialist agents on each branch.

For multi-category routing this way, chain if-else nodes (binary routing only is built into `if-else`; nested if-else covers any tree) — or reach for `decision` in choice mode instead (Template 21): one node, one handle per category, no JSON schema to design and no condition string to write. Use the hand-rolled agent+if-else version when the classification needs to *do* more than classify (e.g. also produce a summary or extracted fields alongside the verdict, as Template 14's classifier does); use `decision` when the judgment call is the whole job.

### Output-side guardrails

Template 16: place guardrails *after* an agent that handles untrusted input. Catches PII / credentials the agent would otherwise surface verbatim. Branch on `{{<guardrails>.passed}}` to deliver vs redact.

### Designer reference convention

When you create a new node, **set the Name field**. The snake_case form is the alias every downstream prompt uses. Without a name you're stuck with `{{node_id}}` (the auto-generated UUID-ish string), which makes prompts brittle to canvas edits.
