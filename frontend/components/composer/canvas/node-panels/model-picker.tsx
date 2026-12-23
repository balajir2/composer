"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { listEnabledLlmModels } from "@/lib/api/llm-models";

export const PROVIDER_OPTIONS = [
  { value: "anthropic", label: "Anthropic" },
  { value: "openai", label: "OpenAI" },
  { value: "google", label: "Google" },
  { value: "groq", label: "Groq" },
  { value: "deepseek", label: "DeepSeek" },
  { value: "qwen", label: "Qwen" },
];

// `provider` is frontend-only UI state — it's never persisted on node data (the backend
// has no `provider` field, only the combined `model` string the executor reads
// directly). Templates and older saves set `model` (e.g.
// "anthropic/claude-haiku-4-5-20251001") without ever setting `provider`, so a freshly
// opened node with a perfectly valid, already-configured model showed an empty
// "Select provider" placeholder. Derive the provider from the stored model's
// "<provider>/<modelId>" prefix so the dropdown reflects what will actually run.
export function providerFromModel(model: string | undefined): string {
  if (!model) return "";
  const idx = model.indexOf("/");
  return idx === -1 ? "" : model.slice(0, idx);
}

/**
 * Provider + model dropdowns that write only the combined "<provider>/<modelId>" string.
 * The provider is kept in local state, so it is never saved on the step.
 */
export function ModelPicker({
  id,
  label,
  value,
  onChange,
  emptyHint,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (model: string) => void;
  emptyHint: string;
}) {
  const [provider, setProvider] = useState(() => providerFromModel(value));
  const { data: models = [], isLoading } = useQuery({
    queryKey: ["llm-models", provider],
    queryFn: () => listEnabledLlmModels(provider),
    enabled: Boolean(provider),
  });
  const options = models.map((m) => ({
    value: `${provider}/${m.modelId}`,
    label: m.label ? `${m.label} (${m.modelId})` : m.modelId,
  }));
  const missing =
    !isLoading && Boolean(value) && options.length > 0 && !options.some((o) => o.value === value);
  const shown = missing
    ? [{ value, label: `${value.split("/").pop()} (unavailable — pick a replacement)` }, ...options]
    : options;

  return (
    <div className="space-y-2">
      <Label htmlFor={`${id}-provider`}>{label}</Label>
      <NativeSelect
        id={`${id}-provider`}
        value={provider}
        onValueChange={(v) => {
          setProvider(v);
          onChange("");
        }}
        options={PROVIDER_OPTIONS}
        placeholder="Select provider"
      />
      {provider &&
        (isLoading ? (
          <p className="text-xs text-muted-foreground">Loading models…</p>
        ) : options.length === 0 ? (
          <p className="text-xs text-muted-foreground">
            No models configured for this provider. Ask an admin to add one under Admin → LLM
            models.
          </p>
        ) : (
          <NativeSelect
            id={id}
            aria-label={`Select ${label.toLowerCase()}`}
            value={value}
            onValueChange={onChange}
            options={shown}
            placeholder="Select model"
          />
        ))}
      {!value && <p className="text-xs text-muted-foreground">{emptyHint}</p>}
      {missing && (
        <p className="text-xs text-destructive">
          This model is no longer available. Pick a replacement, or the next run will fail.
        </p>
      )}
    </div>
  );
}
