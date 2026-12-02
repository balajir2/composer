import type { HighlighterCore, LanguageRegistration } from "shiki/core";

/**
 * Syntax highlighting for documentation code blocks.
 *
 * This deliberately avoids `import "shiki"` and shiki's default Oniguruma engine: that engine
 * compiles WebAssembly, which needs `'wasm-unsafe-eval'` in the Content-Security-Policy.
 * Instead it uses shiki's pure-JavaScript regex engine, loads only the two GitHub themes, and
 * loads each grammar the first time a block in that language appears. Languages not listed in
 * LANGUAGES are shown as plain text.
 */

type LanguageLoader = () => Promise<{ default: LanguageRegistration[] }>;

const LANGUAGES: Record<string, LanguageLoader> = {
  bash: () => import("shiki/langs/bash.mjs"),
  css: () => import("shiki/langs/css.mjs"),
  dockerfile: () => import("shiki/langs/dockerfile.mjs"),
  http: () => import("shiki/langs/http.mjs"),
  ini: () => import("shiki/langs/ini.mjs"),
  javascript: () => import("shiki/langs/javascript.mjs"),
  json: () => import("shiki/langs/json.mjs"),
  jsx: () => import("shiki/langs/jsx.mjs"),
  markdown: () => import("shiki/langs/markdown.mjs"),
  powershell: () => import("shiki/langs/powershell.mjs"),
  prisma: () => import("shiki/langs/prisma.mjs"),
  python: () => import("shiki/langs/python.mjs"),
  sql: () => import("shiki/langs/sql.mjs"),
  toml: () => import("shiki/langs/toml.mjs"),
  tsx: () => import("shiki/langs/tsx.mjs"),
  typescript: () => import("shiki/langs/typescript.mjs"),
  yaml: () => import("shiki/langs/yaml.mjs"),
};

const ALIASES: Record<string, string> = {
  sh: "bash",
  shell: "bash",
  shellscript: "bash",
  zsh: "bash",
  console: "bash",
  js: "javascript",
  ts: "typescript",
  yml: "yaml",
  md: "markdown",
  ps1: "powershell",
  pwsh: "powershell",
  docker: "dockerfile",
};

let highlighter: Promise<HighlighterCore> | undefined;

function getHighlighter(): Promise<HighlighterCore> {
  highlighter ??= (async () => {
    const [{ createHighlighterCore }, { createJavaScriptRegexEngine }, light, dark] =
      await Promise.all([
        import("shiki/core"),
        import("shiki/engine/javascript"),
        import("shiki/themes/github-light.mjs"),
        import("shiki/themes/github-dark.mjs"),
      ]);
    return createHighlighterCore({
      themes: [light.default, dark.default],
      langs: [],
      engine: createJavaScriptRegexEngine(),
    });
  })().catch((err: unknown) => {
    highlighter = undefined; // let the next block retry
    throw err;
  });
  return highlighter;
}

/** Highlighted HTML (shiki's own output) or null when there is no grammar for `language`. */
export async function highlightCode(
  code: string,
  language: string,
  theme: "github-light" | "github-dark"
): Promise<string | null> {
  const name = language.toLowerCase();
  const id = ALIASES[name] ?? name;
  const loadGrammar = LANGUAGES[id];
  if (!loadGrammar) return null;
  const h = await getHighlighter();
  if (!h.getLoadedLanguages().includes(id)) await h.loadLanguage(loadGrammar());
  return h.codeToHtml(code, { lang: id, theme });
}
