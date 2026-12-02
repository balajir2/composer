"use client";

import { useEffect, useRef, useState } from "react";
import { useTheme } from "next-themes";
import { CheckIcon, CopyIcon } from "lucide-react";
import { Button } from "@/components/ui/button";

/**
 * A fenced code block. The plain `<pre><code>` shows at once; shiki is loaded on demand
 * and its output replaces it when ready, so the highlighter never weighs on the main bundle.
 */
export function CodeBlock({ code, language }: { code: string; language: string }) {
  const { resolvedTheme } = useTheme();
  const shikiTheme = resolvedTheme === "dark" ? "github-dark" : "github-light";
  const key = `${shikiTheme}\u0000${language}\u0000${code}`;
  const [highlighted, setHighlighted] = useState<{ key: string; html: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const resetTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    let cancelled = false;
    import("shiki")
      .then(({ codeToHtml }) => codeToHtml(code, { lang: language, theme: shikiTheme }))
      .then((html) => {
        if (!cancelled) setHighlighted({ key, html });
      })
      .catch(() => {
        /* unknown language or load failure: the plain block stays */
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
    try {
      await navigator.clipboard.writeText(code);
    } catch {
      return;
    }
    setCopied(true);
    if (resetTimer.current) clearTimeout(resetTimer.current);
    resetTimer.current = setTimeout(() => setCopied(false), 2000);
  }

  // Only html that shiki produced for exactly this code, language and theme is ever injected.
  const html = highlighted?.key === key ? highlighted.html : null;

  return (
    <div className="not-prose bg-muted/30 group relative my-4 overflow-hidden rounded-lg border text-sm">
      <div className="flex items-center justify-between border-b px-3 py-1 text-xs text-muted-foreground">
        <span>{language}</span>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-6 gap-1 px-2 text-xs print:hidden"
          onClick={copy}
        >
          {copied ? <CheckIcon className="size-3" /> : <CopyIcon className="size-3" />}
          Copy
        </Button>
        <span role="status" aria-live="polite" className="sr-only">
          {copied ? "Copied" : ""}
        </span>
      </div>
      {html ? (
        <div
          className="overflow-x-auto p-3 [&_pre]:!bg-transparent"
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
