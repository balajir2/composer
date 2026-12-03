import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// Tailwind 4 preflight dropped several v3 defaults.
// These rules in globals.css restore Tailwind 3 defaults, so guard against their removal.
const css = readFileSync(join(__dirname, "..", "app", "globals.css"), "utf8");

describe("globals.css compatibility rules", () => {
  it("keeps the pointer cursor on enabled buttons", () => {
    expect(css).toMatch(
      /button:not\(:disabled\),\s*\[role="button"\]:not\(:disabled\)\s*\{\s*cursor:\s*pointer/
    );
  });

  it("binds dark: utilities to the .dark class next-themes sets", () => {
    // Screen only: printing from dark mode must not pick up any dark: utility.
    expect(css).toMatch(
      /@custom-variant dark \{\s*@media not print \{\s*&:where\(\.dark, \.dark \*\) \{\s*@slot;/
    );
  });

  it("prints shiki code and mermaid diagrams readably from dark mode", () => {
    const print = css.slice(css.lastIndexOf("@media print"));
    expect(print).toMatch(/\.dark \.shiki[\s\S]*color:[^;]*!important/);
    expect(print).toMatch(
      /\.dark \.mermaid-diagram svg\s*\{\s*filter:\s*invert\(1\) hue-rotate\(180deg\)/
    );
    expect(print).toMatch(/--muted:\s*#/);
  });

  it("keeps the v3 muted placeholder colour", () => {
    expect(css).toMatch(
      /input::placeholder,\s*textarea::placeholder\s*\{\s*color:\s*var\(--muted-foreground\)/
    );
  });

  it("does not leave the React Flow attribution as a light box in dark mode", () => {
    expect(css).toMatch(/\.dark \.react-flow__attribution\s*\{\s*background:\s*transparent/);
  });

  it("keeps the v3 default border colour", () => {
    expect(css).toMatch(/border-color:\s*var\(--color-gray-200/);
  });
});
