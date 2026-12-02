import { beforeEach, describe, expect, it, vi } from "vitest";

const shiki = vi.hoisted(() => {
  const highlighter = {
    getLoadedLanguages: vi.fn(() => [] as string[]),
    loadLanguage: vi.fn(async () => {}),
    codeToHtml: vi.fn(() => "<pre>HTML</pre>"),
  };
  return {
    highlighter,
    createHighlighterCore: vi.fn(async () => highlighter),
    createJavaScriptRegexEngine: vi.fn(() => ({ engine: "js" })),
    wasmImported: vi.fn(),
  };
});
vi.mock("shiki/core", () => ({ createHighlighterCore: shiki.createHighlighterCore }));
vi.mock("shiki/engine/javascript", () => ({
  createJavaScriptRegexEngine: shiki.createJavaScriptRegexEngine,
}));
// The WASM engine, the all-in-one entry and the WASM loader must never be loaded.
vi.mock("shiki", () => {
  shiki.wasmImported("shiki");
  return {};
});
vi.mock("shiki/engine/oniguruma", () => {
  shiki.wasmImported("shiki/engine/oniguruma");
  return {};
});
vi.mock("shiki/wasm", () => {
  shiki.wasmImported("shiki/wasm");
  return {};
});
vi.mock("shiki/themes/github-light.mjs", () => ({ default: { name: "github-light" } }));
vi.mock("shiki/themes/github-dark.mjs", () => ({ default: { name: "github-dark" } }));
vi.mock("shiki/langs/python.mjs", () => ({ default: [{ name: "python" }] }));
vi.mock("shiki/langs/bash.mjs", () => ({ default: [{ name: "bash" }] }));

import { highlightCode } from "./highlighter";

beforeEach(() => {
  shiki.highlighter.getLoadedLanguages.mockReset().mockReturnValue([]);
  shiki.highlighter.loadLanguage.mockClear();
  shiki.highlighter.codeToHtml.mockClear();
});

describe("highlightCode", () => {
  it("builds one highlighter on the JavaScript regex engine, never the WASM one", async () => {
    await highlightCode("print(1)", "python", "github-light");
    await highlightCode("echo", "bash", "github-dark");
    expect(shiki.createHighlighterCore).toHaveBeenCalledTimes(1);
    const options = (shiki.createHighlighterCore.mock.calls as unknown[][])[0]?.[0] as {
      engine: unknown;
      themes: { name: string }[];
    };
    expect(options.engine).toEqual({ engine: "js" });
    expect(options.themes.map((t) => t.name).sort()).toEqual(["github-dark", "github-light"]);
    expect(shiki.wasmImported).not.toHaveBeenCalled();
  });

  it("loads a language on first use and highlights with the requested theme", async () => {
    const html = await highlightCode("print(1)", "python", "github-dark");
    expect(html).toBe("<pre>HTML</pre>");
    expect(shiki.highlighter.loadLanguage).toHaveBeenCalledTimes(1);
    expect(shiki.highlighter.codeToHtml).toHaveBeenCalledWith("print(1)", {
      lang: "python",
      theme: "github-dark",
    });
  });

  it("does not reload a language that is already loaded", async () => {
    shiki.highlighter.getLoadedLanguages.mockReturnValue(["python"]);
    await highlightCode("x", "python", "github-light");
    expect(shiki.highlighter.loadLanguage).not.toHaveBeenCalled();
  });

  it("maps aliases such as sh to the bash grammar", async () => {
    await highlightCode("ls", "sh", "github-light");
    expect((shiki.highlighter.codeToHtml.mock.calls as unknown[][])[0]?.[1]).toMatchObject({
      lang: "bash",
    });
  });

  it("returns null for a language it has no grammar for", async () => {
    expect(await highlightCode("x", "cobol", "github-light")).toBeNull();
    expect(await highlightCode("x", "", "github-light")).toBeNull();
    expect(shiki.highlighter.codeToHtml).not.toHaveBeenCalled();
  });
});
