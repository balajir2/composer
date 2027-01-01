"use client";

import { useEffect, useState } from "react";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { Button } from "@/components/ui/button";
import { LoadFromFile } from "./load-from-file";
import { ModelPicker } from "./model-picker";

function stringifySchema(schema: unknown): string {
  if (schema && typeof schema === "object" && Object.keys(schema).length > 0) {
    return JSON.stringify(schema, null, 2);
  }
  return "";
}

const SCHEMA_PLACEHOLDER = JSON.stringify(
  {
    type: "object",
    properties: { invoice_number: { type: "string" }, total: { type: "number" } },
    required: ["invoice_number"],
  },
  null,
  2
);

const DEFAULT_PAGES_PER_BATCH = 3;

function PagesPerBatchInput({
  value,
  onCommit,
}: {
  value: number | undefined;
  onCommit: (n: number) => void;
}) {
  const stored = value ?? DEFAULT_PAGES_PER_BATCH;
  const [text, setText] = useState(String(stored));
  const [syncedStored, setSyncedStored] = useState(stored);
  if (syncedStored !== stored) {
    setSyncedStored(stored);
    setText(String(stored));
  }

  function commit() {
    const n = Math.round(Number(text));
    const clamped =
      text.trim() === "" || !Number.isFinite(n)
        ? DEFAULT_PAGES_PER_BATCH
        : Math.min(10, Math.max(1, n));
    setText(String(clamped));
    onCommit(clamped);
  }

  return (
    <Input
      id="extract-pages-per-batch"
      type="number"
      min={1}
      max={10}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") commit();
      }}
    />
  );
}

function parseExample(text: string): string | null {
  if (!text.trim()) return null;
  try {
    JSON.parse(text);
    return null;
  } catch {
    return "Invalid JSON.";
  }
}

const KNOWN_VALUES_PLACEHOLDER = JSON.stringify(
  { "document.file_name": "{{file.name}}", "document.sha256": "{{file.sha256}}" },
  null,
  2
);

/** Backend contract is dict[str, str] (ExtractNodeData.known_values): field path -> template. */
function parseKnownValues(text: string): {
  value?: Record<string, string> | undefined;
  error?: string;
} {
  if (!text.trim()) return { value: undefined };
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { error: "Invalid JSON." };
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    return { error: "Known values must be a JSON object." };
  }
  const entries = Object.entries(parsed as Record<string, unknown>);
  if (entries.some(([, v]) => typeof v !== "string")) {
    return { error: 'Each value must be text, for example "{{file.sha256}}".' };
  }
  return { value: entries.length ? (parsed as Record<string, string>) : undefined };
}

function KnownValuesField({
  value,
  onChange,
}: {
  value: unknown;
  onChange: (next: Record<string, string> | undefined) => void;
}) {
  const [text, setText] = useState(() =>
    value && typeof value === "object" && Object.keys(value).length > 0
      ? JSON.stringify(value, null, 2)
      : ""
  );
  const [error, setError] = useState<string | null>(null);

  function handle(next: string) {
    setText(next);
    const parsed = parseKnownValues(next);
    if (parsed.error) {
      setError(parsed.error);
      return;
    }
    setError(null);
    onChange(parsed.value);
  }

  return (
    <div className="space-y-2">
      <Label htmlFor="extract-known-values">Known values (optional)</Label>
      <Textarea
        id="extract-known-values"
        value={text}
        onChange={(e) => handle(e.target.value)}
        rows={4}
        placeholder={KNOWN_VALUES_PLACEHOLDER}
        className="font-mono text-xs"
        aria-invalid={error !== null}
      />
      {error && <p className="text-xs text-destructive">{error}</p>}
      <p className="text-[10px] text-muted-foreground">
        Fields the run already knows, such as the file&apos;s name or checksum. Each is written into
        the result at its path (dots for nested fields) in place of the model&apos;s answer, before
        the schema check. A value with nothing behind it fails the step.
      </p>
    </div>
  );
}

const DOCUMENT_MODE_OPTIONS = [
  { value: "auto", label: "Automatic" },
  { value: "whole", label: "Whole document" },
  { value: "pages", label: "Page by page" },
];

function parseSchema(text: string): { value?: Record<string, unknown> | null; error?: string } {
  if (!text.trim()) return { value: null };
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { error: "Invalid JSON." };
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    return { error: "Output schema must be a JSON object." };
  }
  return { value: parsed as Record<string, unknown> };
}

export default function ExtractPanel({
  data,
  onChange,
  currentNodeId,
}: {
  data: Record<string, unknown>;
  onChange: (patch: Record<string, unknown>) => void;
  currentNodeId?: string;
}) {
  // Legacy-field migration (P0-0): the Designer used to write
  // inputVariable/schema instead of the canonical input/jsonSchema
  // aliases ExtractNodeData actually reads.
  useEffect(() => {
    const patch: Record<string, unknown> = {};
    let dirty = false;
    if (data.input === undefined && typeof data.inputVariable === "string") {
      patch.input = data.inputVariable;
      patch.inputVariable = undefined;
      dirty = true;
    }
    if (data.jsonSchema === undefined && typeof data.schema === "string") {
      const { value } = parseSchema(data.schema);
      if (value) {
        patch.jsonSchema = value;
        patch.schema = undefined;
        dirty = true;
      }
    }
    if (dirty) onChange(patch);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentNodeId]);

  const [schemaText, setSchemaText] = useState(() => stringifySchema(data.jsonSchema));
  const [schemaError, setSchemaError] = useState<string | null>(null);

  const [syncedNodeId, setSyncedNodeId] = useState(currentNodeId);
  if (syncedNodeId !== currentNodeId) {
    setSyncedNodeId(currentNodeId);
    setSchemaText(stringifySchema(data.jsonSchema));
    setSchemaError(null);
  }

  function handleSchemaChange(text: string) {
    setSchemaText(text);
    const { value, error } = parseSchema(text);
    if (error) {
      setSchemaError(error);
      return;
    }
    setSchemaError(null);
    onChange({ jsonSchema: value });
  }

  const upgraded = data.outputShape === "v2";
  const exampleText = (data.exampleOutput as string) ?? "";
  const exampleError = parseExample(exampleText);
  const documentMode = (data.documentMode as string) ?? "auto";
  const instructions = (data.instructions as string) ?? "";

  const documentField = (
    <div className="space-y-2">
      <Label htmlFor="extract-input">{upgraded ? "Document" : "Input"}</Label>
      <Input
        id="extract-input"
        value={(data.input as string) ?? ""}
        onChange={(e) => onChange({ input: e.target.value })}
        placeholder="{{lastOutput}} (default when left blank)"
      />
    </div>
  );

  const schemaField = (
    <div className="space-y-2">
      <Label htmlFor="extract-schema">Output schema (JSON, optional)</Label>
      <Textarea
        id="extract-schema"
        value={schemaText}
        onChange={(e) => handleSchemaChange(e.target.value)}
        rows={6}
        placeholder={SCHEMA_PLACEHOLDER}
        className="font-mono text-xs"
        aria-invalid={schemaError !== null}
      />
      {schemaError && <p className="text-xs text-destructive">{schemaError}</p>}
      <p className="text-[10px] text-muted-foreground">
        JSON schema describing the fields to extract. Leave blank to let the model return JSON
        without a fixed shape.
      </p>
      {upgraded && (
        <LoadFromFile accept=".json" label="Load schema from file" onLoad={handleSchemaChange} />
      )}
    </div>
  );

  if (!upgraded) {
    return (
      <div className="space-y-4">
        <div className="space-y-2 rounded-md border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-100">
          <p>
            This step uses the old output. Upgrade to get instructions, long-document reading and
            schema checks. Steps that use this step&apos;s output will need <code>.data</code>{" "}
            added; saving shows which.
          </p>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => onChange({ outputShape: "v2" })}
          >
            Upgrade
          </Button>
        </div>
        {documentField}
        {schemaField}
        <div className="space-y-2">
          <Label htmlFor="extract-model">Model (optional)</Label>
          <Input
            id="extract-model"
            value={(data.model as string) ?? ""}
            onChange={(e) => onChange({ model: e.target.value })}
            placeholder="anthropic/claude-haiku-4-5-20251001 (default when left blank)"
          />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {documentField}

      <div className="space-y-2">
        <Label htmlFor="extract-instructions">Instructions</Label>
        <Textarea
          id="extract-instructions"
          value={instructions}
          onChange={(e) => onChange({ instructions: e.target.value || undefined })}
          rows={8}
          placeholder="What to extract, what to skip, and how to handle unusual cases."
        />
        {!instructions && (
          <p className="text-xs text-muted-foreground">Results are better with instructions.</p>
        )}
        <LoadFromFile
          accept=".md,.txt"
          label="Load instructions from file"
          onLoad={(text) => onChange({ instructions: text || undefined })}
        />
      </div>

      {schemaField}

      <div className="space-y-2">
        <Label htmlFor="extract-example">Example output (optional)</Label>
        <Textarea
          id="extract-example"
          value={exampleText}
          onChange={(e) => onChange({ exampleOutput: e.target.value || undefined })}
          rows={6}
          className="font-mono text-xs"
          aria-invalid={exampleError !== null}
        />
        {exampleError && <p className="text-xs text-destructive">{exampleError}</p>}
        <LoadFromFile
          accept=".json"
          label="Load example from file"
          onLoad={(text) => onChange({ exampleOutput: text || undefined })}
        />
      </div>

      <KnownValuesField
        key={`known-${currentNodeId}`}
        value={data.knownValues}
        onChange={(next) => onChange({ knownValues: next })}
      />

      <ModelPicker
        key={`model-${currentNodeId}`}
        id="extract-model"
        label="Model"
        value={(data.model as string) ?? ""}
        onChange={(model) => onChange({ model: model || undefined })}
        emptyHint="Leave empty to use Claude Sonnet 5.5."
      />

      <div className="space-y-2">
        <Label htmlFor="extract-document-mode">Long documents</Label>
        <NativeSelect
          id="extract-document-mode"
          value={documentMode}
          onValueChange={(v) => onChange({ documentMode: v })}
          options={DOCUMENT_MODE_OPTIONS}
        />
        <p className="text-xs text-muted-foreground">
          Automatic reads short documents in one go and long ones page by page.
        </p>
      </div>

      {documentMode !== "whole" && (
        <details className="space-y-3 rounded-md border px-3 py-2 text-sm">
          <summary className="cursor-pointer font-medium">Advanced</summary>
          <div className="mt-3 space-y-4">
            <ModelPicker
              key={`assembly-${currentNodeId}`}
              id="extract-assembly-model"
              label="Assembly model"
              value={(data.assemblyModel as string) ?? ""}
              onChange={(model) => onChange({ assemblyModel: model || undefined })}
              emptyHint="Leave empty to use the Model above."
            />
            <div className="space-y-2">
              <Label htmlFor="extract-pages-per-batch">Pages per batch</Label>
              <PagesPerBatchInput
                value={data.pagesPerBatch as number | undefined}
                onCommit={(n) => onChange({ pagesPerBatch: n })}
              />
            </div>
          </div>
        </details>
      )}

      <p className="text-xs text-muted-foreground">
        Later steps use {"{{"}
        {currentNodeId ?? "step"}.data{"}}"}; {"{{"}
        {currentNodeId ?? "step"}.valid{"}}"} is false when the result does not match the schema.
      </p>
    </div>
  );
}
