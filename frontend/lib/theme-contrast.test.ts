import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { contrastRatio } from "./contrast";

const css = readFileSync(join(__dirname, "..", "app", "globals.css"), "utf8");

/** Collects every `--name: #rrggbb;` declared in all blocks for the selector (indented ones included). */
function parseTokens(selector: ":root" | ".dark"): Record<string, string> {
  const out: Record<string, string> = {};
  const escaped = selector.replace(".", "\\.");
  const re = new RegExp(`(?:^|\\n)[ \\t]*${escaped}[ \\t]*\\{([^}]*)\\}`, "g");
  for (const block of css.matchAll(re)) {
    for (const m of (block[1] ?? "").matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)) {
      out[m[1] as string] = m[2] as string;
    }
  }
  return out;
}

const BODY: [string, string][] = [
  ["foreground", "background"],
  ["foreground", "card"],
  ["card-foreground", "card"],
  ["popover-foreground", "popover"],
  ["muted-foreground", "background"],
  ["muted-foreground", "card"],
  ["muted-foreground", "muted"],
  ["accent-foreground", "accent"],
  ["secondary-foreground", "secondary"],
  ["primary-foreground", "primary"],
  ["heading", "background"],
  ["heading", "card"],
  ["success", "success-muted"],
  ["warning", "warning-muted"],
  ["success", "card"],
  ["warning", "card"],
];
const UI: [string, string][] = [
  ["ring", "background"],
  ["canvas-edge", "background"],
];

describe("token parser", () => {
  it("finds the tokens in both themes (not vacuous)", () => {
    expect(Object.keys(parseTokens(":root")).length).toBeGreaterThan(30);
    expect(Object.keys(parseTokens(".dark")).length).toBeGreaterThan(20);
  });
});

describe.each([":root", ".dark"] as const)("%s token contrast", (sel) => {
  const t = { ...parseTokens(":root"), ...(sel === ".dark" ? parseTokens(".dark") : {}) };
  it.each(BODY)("%s on %s is at least 4.5:1", (fg, bg) => {
    expect(t[fg], `--${fg} must be a hex token`).toMatch(/^#/);
    expect(t[bg], `--${bg} must be a hex token`).toMatch(/^#/);
    expect(contrastRatio(t[fg] ?? "", t[bg] ?? "")).toBeGreaterThanOrEqual(4.5);
  });
  it.each(UI)("%s on %s is at least 3:1", (fg, bg) => {
    expect(t[fg], `--${fg} must be a hex token`).toMatch(/^#/);
    expect(t[bg], `--${bg} must be a hex token`).toMatch(/^#/);
    expect(contrastRatio(t[fg] ?? "", t[bg] ?? "")).toBeGreaterThanOrEqual(3);
  });
});
