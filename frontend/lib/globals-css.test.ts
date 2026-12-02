import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// Tailwind 4 preflight dropped several v3 defaults and the app has no ThemeProvider.
// These rules in globals.css restore the old look, so guard against their removal.
const css = readFileSync(join(__dirname, "..", "app", "globals.css"), "utf8");

describe("globals.css compatibility rules", () => {
  it("keeps the pointer cursor on enabled buttons", () => {
    expect(css).toMatch(
      /button:not\(:disabled\),\s*\[role="button"\]:not\(:disabled\)\s*\{\s*cursor:\s*pointer/
    );
  });

  it("binds dark: utilities to a .dark class (the app is light-only for now)", () => {
    expect(css).toContain("@custom-variant dark (&:where(.dark, .dark *));");
  });

  it("keeps the v3 muted placeholder colour", () => {
    expect(css).toMatch(
      /input::placeholder,\s*textarea::placeholder\s*\{\s*color:\s*var\(--muted-foreground\)/
    );
  });

  it("keeps the v3 default border colour", () => {
    expect(css).toMatch(/border-color:\s*var\(--color-gray-200/);
  });
});
