"use client";

import { useRouter } from "next/navigation";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import type { components } from "@/lib/api/generated/schema";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Card, CardContent } from "@/components/ui/card";
import { toast } from "sonner";
import { startNodeSpec } from "@/lib/start-node-schema";
import { createExecution } from "@/lib/api/executions";
import { DocumentField } from "./document-field";
import { DatePickerInput, DateTimePickerInput } from "./date-field";

type Workflow = components["schemas"]["WorkflowRead"];

export function WorkflowInputForm({ workflow }: { workflow: Workflow }) {
  const router = useRouter();
  const { fields, schema } = startNodeSpec(
    workflow as unknown as { nodes: Array<{ type: string; data: Record<string, unknown> }> }
  );
  type FormValues = Record<string, unknown>;

  const form = useForm<FormValues>({ resolver: zodResolver(schema) });
  const watched = useWatch({ control: form.control });

  const mutation = useMutation({
    mutationFn: async (values: FormValues) => {
      // Serialize JSON string fields into real values; pass other types through.
      const input: Record<string, unknown> = {};
      for (const f of fields) {
        const raw = values[f.name];
        if (raw === undefined || raw === "") continue;
        if (f.type === "json" && typeof raw === "string") {
          try {
            input[f.name] = JSON.parse(raw);
          } catch {
            input[f.name] = raw;
          }
        } else {
          input[f.name] = raw;
        }
      }
      // Single-json shortcut (the default when no declared inputs):
      // if the only field is 'input' of type json, send it directly
      // rather than wrapping in an extra key.
      const firstField = fields[0];
      if (fields.length === 1 && firstField?.name === "input" && firstField?.type === "json") {
        const raw = values.input as string | undefined;
        if (raw) {
          try {
            return createExecution({ workflowId: workflow.id, input: JSON.parse(raw) });
          } catch {
            return createExecution({ workflowId: workflow.id, input: raw });
          }
        }
        return createExecution({ workflowId: workflow.id, input: {} });
      }
      return createExecution({ workflowId: workflow.id, input });
    },
    onSuccess: (execution) => {
      router.push(`/runs/${workflow.id}/executions/${execution.id}`);
    },
    onError: (err) => {
      toast.error(err instanceof Error ? err.message : "Failed to start execution.");
    },
  });

  return (
    <Card>
      <CardContent className="pt-6">
        <form onSubmit={form.handleSubmit((v) => mutation.mutate(v))} className="space-y-4">
          {fields.map((f) => (
            <div key={f.name} className="space-y-2">
              <Label htmlFor={`f-${f.name}`}>
                {f.label}
                {f.required && <span className="pl-0.5 text-destructive">*</span>}
              </Label>
              {f.type === "json" ? (
                <Textarea
                  id={`f-${f.name}`}
                  rows={6}
                  {...form.register(f.name)}
                  placeholder='{"example": "value"}'
                  className="font-mono text-xs"
                />
              ) : f.type === "document" ? (
                <DocumentField
                  name={f.name}
                  required={f.required}
                  setValue={(v) => form.setValue(f.name, v)}
                  registered={form.register(f.name)}
                  pageMarkers={f.pageMarkers}
                />
              ) : f.type === "date" ? (
                <DatePickerInput
                  name={f.name}
                  value={(watched[f.name] as string) ?? ""}
                  setValue={(v) => form.setValue(f.name, v, { shouldValidate: true })}
                  registered={form.register(f.name)}
                />
              ) : f.type === "datetime" ? (
                <DateTimePickerInput
                  name={f.name}
                  value={(watched[f.name] as string) ?? ""}
                  setValue={(v) => form.setValue(f.name, v, { shouldValidate: true })}
                  registered={form.register(f.name)}
                />
              ) : (
                <Input
                  id={`f-${f.name}`}
                  type={f.type === "number" ? "number" : f.type === "boolean" ? "checkbox" : "text"}
                  {...form.register(f.name)}
                />
              )}
              {form.formState.errors[f.name] && (
                <p className="text-xs text-destructive">
                  {String(form.formState.errors[f.name]?.message)}
                </p>
              )}
            </div>
          ))}
          <Button type="submit" disabled={mutation.isPending}>
            {mutation.isPending ? "Starting…" : "Run workflow"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
