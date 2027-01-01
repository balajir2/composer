import { z } from "zod";

type StartField = {
  name: string;
  label: string;
  // `document`: rendered as a file picker; on select we POST to
  // /uploads/extract-text and stash the returned plain text as the
  // input value.  From the engine's perspective this is a regular
  // string variable — same path as a `text` input.
  type: "text" | "number" | "json" | "boolean" | "document" | "date" | "datetime";
  required: boolean;
  default?: unknown;
  // `document` only: keep PDF page markers ("=== PAGE n OF N ===").
  pageMarkers?: boolean;
};

type Workflow = {
  nodes: Array<{ type: string; data: Record<string, unknown> }>;
};

type RawVariable = {
  name?: unknown;
  label?: unknown;
  description?: unknown;
  type?: unknown;
  required?: unknown;
  default?: unknown;
  defaultValue?: unknown;
  pageMarkers?: unknown;
};

function normalizeField(raw: RawVariable): StartField {
  const rawType = String(raw.type ?? "text");
  // `string` is OAB's name for plain text — accept it as an alias
  // so workflows imported from OAB render correctly.
  const aliased = rawType === "string" ? "text" : rawType;
  const type: StartField["type"] = (
    ["text", "number", "boolean", "json", "document", "date", "datetime"] as const
  ).includes(aliased as StartField["type"])
    ? (aliased as StartField["type"])
    : "text";
  const name = String(raw.name ?? "");
  // Prefer description (backend/canvas field); fall back to label (legacy).
  const label =
    (typeof raw.description === "string" && raw.description) ||
    (typeof raw.label === "string" && raw.label) ||
    name;
  return {
    name,
    label,
    type,
    required: Boolean(raw.required),
    default: raw.defaultValue ?? raw.default,
    pageMarkers: raw.pageMarkers === true,
  };
}

/**
 * Read the Start node's declared inputs and return both the
 * field spec (for rendering) and a zod schema (for validation).
 * Workflows without explicit Start-node field declarations default
 * to a single free-form JSON text field.
 */
/** A schema for the whole Start form: one value per declared field. */
export type StartFormSchema = z.ZodType<Record<string, unknown>, Record<string, unknown>>;

export function startNodeSpec(wf: Workflow): { fields: StartField[]; schema: StartFormSchema } {
  const startNode = wf.nodes.find((n) => n.type === "start");
  // Prefer the canonical `inputVariables` key.  Fall back to legacy `inputs`
  // so workflows saved by older builds still render correctly.
  const raw =
    (startNode?.data?.inputVariables as RawVariable[] | undefined) ??
    (startNode?.data?.inputs as RawVariable[] | undefined) ??
    null;
  const declared = raw?.map(normalizeField).filter((f) => f.name);

  if (!declared || declared.length === 0) {
    return {
      fields: [
        {
          name: "input",
          label: "Input (JSON)",
          type: "json",
          required: false,
        },
      ],
      schema: z.object({ input: z.string().optional() }),
    };
  }

  const shape: Record<string, z.ZodTypeAny> = {};
  for (const f of declared) {
    let field: z.ZodTypeAny;
    switch (f.type) {
      case "text":
      case "date":
      case "datetime":
        field = f.required ? z.string().min(1, "required") : z.string().optional();
        break;
      case "number":
        field = z.coerce.number();
        if (!f.required) field = field.optional();
        break;
      case "boolean":
        field = z.boolean();
        if (!f.required) field = field.optional();
        break;
      case "document":
        // The form stores extracted text once the file is uploaded.
        // For required fields the user must complete the upload; for
        // optional fields they can skip it.
        field = f.required ? z.string().min(1, "please upload a document") : z.string().optional();
        break;
      case "json":
      default: {
        const jsonField = z.string().refine(
          (v) => {
            if (!v) return !f.required;
            try {
              JSON.parse(v);
              return true;
            } catch {
              return false;
            }
          },
          { message: "must be valid JSON" }
        );
        field = f.required ? jsonField : jsonField.optional();
        break;
      }
    }
    shape[f.name] = field;
  }
  return { fields: declared, schema: z.object(shape) };
}
