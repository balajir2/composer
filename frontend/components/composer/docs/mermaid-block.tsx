"use client";

import { useEffect, useId, useState } from "react";
import { useTheme } from "next-themes";

type Drawn = { key: string; svg: string | null };

/**
 * A ```mermaid fence drawn as a diagram. Mermaid is imported on demand and runs with
 * `securityLevel: "strict"`, which makes it sanitise its own SVG before we insert it.
 */
export function MermaidBlock({ code }: { code: string }) {
  // No ThemeProvider yet (the app is light-only), so resolvedTheme is always undefined here.
  const { resolvedTheme } = useTheme();
  const theme = resolvedTheme === "dark" ? "dark" : "default";
  const id = `mermaid-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const key = `${theme}\u0000${code}`;
  const [drawn, setDrawn] = useState<Drawn | null>(null);

  useEffect(() => {
    let cancelled = false;
    import("mermaid")
      .then(async ({ default: mermaid }) => {
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          suppressErrorRendering: true,
          theme,
        });
        const { svg } = await mermaid.render(id, code);
        if (!cancelled) setDrawn({ key, svg });
      })
      .catch(() => {
        if (!cancelled) setDrawn({ key, svg: null });
      });
    return () => {
      cancelled = true;
    };
  }, [code, theme, id, key]);

  const current = drawn?.key === key ? drawn : null;

  if (current && current.svg === null) {
    return (
      <div className="not-prose my-4 rounded-lg border bg-muted/30 p-3 text-sm">
        <p className="mb-2 text-xs text-muted-foreground">Diagram could not be drawn</p>
        <pre className="overflow-x-auto">
          <code>{code}</code>
        </pre>
      </div>
    );
  }
  if (current?.svg) {
    return (
      <div
        className="not-prose my-4 flex justify-center overflow-x-auto"
        // Mermaid's strict security level sanitises this SVG itself.
        dangerouslySetInnerHTML={{ __html: current.svg }}
      />
    );
  }
  return (
    <div
      role="img"
      aria-label="Loading diagram"
      className="my-4 h-24 animate-pulse rounded-lg bg-muted/40"
    />
  );
}
