"use client";

import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";

const MAX_BYTES = 1024 * 1024;

/** Reads a local text file into a box. Nothing is uploaded; the text is saved with the workflow. */
export function LoadFromFile({
  accept,
  onLoad,
  label = "Load from file",
}: {
  accept: string;
  onLoad: (text: string) => void;
  label?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);

  async function handle(file: File | undefined) {
    if (!file) return;
    if (file.size > MAX_BYTES) {
      setError("That file is over 1 MB. Workflows are limited to 1 MB in total.");
      return;
    }
    setError(null);
    onLoad(await file.text());
  }

  return (
    <div className="flex items-center gap-2">
      <Button type="button" variant="outline" size="sm" onClick={() => input.current?.click()}>
        {label}
      </Button>
      <input
        ref={input}
        type="file"
        accept={accept}
        className="hidden"
        aria-label={label}
        onChange={(e) => {
          void handle(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}
