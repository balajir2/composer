"use client";

import { useEffect, useRef, useState } from "react";
import { useTheme } from "next-themes";
import { CheckIcon, CopyIcon } from "lucide-react";
import { Button } from "@/components/ui/button";

/**
 * A fenced code block. The plain `<pre><code>` shows at once; the highlighter (shiki on its
 * JavaScript regex engine, see highlighter.ts) is loaded on demand and its output replaces
 * it when ready, so it never weighs on the main bundle.
 */
export function CodeBlock({ code, language }: { code: string; language: string }) {
  // No ThemeProvider yet (the app is light-only), so resolvedTheme is always undefined here.
  const { resolvedTheme } = useTheme();
  const shikiTheme = resolvedTheme === "dark" ? "github-dark" : "github-light";
  const key = `${shikiTheme}\u0000${language}\u0000${code}`;
  const [highlighted, setHighlighted] = useState<{ key: string; html: string } | null>(null);
  const [feedback, setFeedback] = useState<"Copied" | "Copy failed" | null>(null);
  const resetTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (!language) return;
    let cancelled = false;
    import("./highlighter")
      .then(({ highlightCode }) => highlightCode(code, language, shikiTheme))
      .then((html) => {
        if (!cancelled && html) setHighlighted({ key, html });
      })
      .catch(() => {
        /* load failure: the plain block stays */
      });
    return () => {
      cancelled = true;
    };
  }, [code, language, shikiTheme, key]);

  useEffect(
    () => () => {
      if (resetTimer.current) clearTimeout(resetTimer.current);
    },
    []
  );

  async function copy() {
    let result: "Copied" | "Copy failed" = "Copied";
    try {
      await navigator.clipboard.writeText(code);
    } catch {
      result = "Copy failed";
    }
    setFeedback(result);
    if (resetTimer.current) clearTimeout(resetTimer.current);
    resetTimer.current = setTimeout(() => setFeedback(null), 2000);
  }

  // Only html that shiki produced for exactly this code, language and theme is ever injected.
  const html = highlighted?.key === key ? highlighted.html : null;

  return (
    <div className="not-prose group relative my-4 overflow-hidden rounded-lg border bg-muted/30 text-sm">
      <div className="flex items-center justify-between border-b px-3 py-1 text-xs text-muted-foreground">
        <span>{language}</span>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-6 gap-1 px-2 text-xs print:hidden"
          onClick={copy}
        >
          {feedback === "Copied" ? (
            <CheckIcon className="size-3" />
          ) : (
            <CopyIcon className="size-3" />
          )}
          Copy
        </Button>
        <span role="status" aria-live="polite" className="sr-only">
          {feedback ?? ""}
        </span>
      </div>
      {html ? (
        <div
          className="overflow-x-auto p-3 [&_pre]:bg-transparent!"
          dangerouslySetInnerHTML={{ __html: html }}
        />
      ) : (
        <pre className="overflow-x-auto p-3">
          <code>{code}</code>
        </pre>
      )}
    </div>
  );
}
