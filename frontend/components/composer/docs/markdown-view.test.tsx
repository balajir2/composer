import { cleanup, render, screen } from "@testing-library/react";
import GithubSlugger from "github-slugger";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MarkdownView } from "./markdown-view";

vi.mock("./code-block", () => ({
  CodeBlock: ({ code, language }: { code: string; language: string }) => (
    <div data-testid="code-block" data-language={language}>
      {code}
    </div>
  ),
}));
vi.mock("./mermaid-block", () => ({
  MermaidBlock: ({ code }: { code: string }) => <div data-testid="mermaid-block">{code}</div>,
}));
vi.mock("./doc-image", () => ({
  DocImage: ({ src, alt }: { src: string; alt: string }) => (
    <div data-testid="doc-image" data-src={src} data-alt={alt} />
  ),
}));

afterEach(cleanup);

describe("MarkdownView headings", () => {
  it("gives headings the same ids github-slugger produces, duplicates included", () => {
    const md = ["Hello World", "Hello World", "Step 2: Run & Check", "The `http` node"]
      .map((t) => `## ${t}`)
      .join("\n\n");
    render(<MarkdownView markdown={md} />);
    const slugger = new GithubSlugger();
    const expected = ["Hello World", "Hello World", "Step 2: Run & Check", "The http node"].map(
      (t) => slugger.slug(t)
    );
    const ids = screen.getAllByRole("heading", { level: 2 }).map((h) => h.id);
    expect(ids).toEqual(expected);
    expect(ids[1]).toBe("hello-world-1");
  });

  it("adds a hover anchor link to each heading", () => {
    render(<MarkdownView markdown={"## Approvals"} />);
    const link = screen.getByRole("link", { name: "Link to section" });
    expect(link).toHaveAttribute("href", "#approvals");
  });
});

describe("MarkdownView content", () => {
  it("wraps GFM tables for horizontal scrolling", () => {
    render(<MarkdownView markdown={"| a | b |\n|---|---|\n| 1 | 2 |"} />);
    const table = screen.getByRole("table");
    expect(table.parentElement).toHaveClass("overflow-x-auto");
  });

  it("never turns raw HTML into elements", () => {
    const { container } = render(
      <MarkdownView
        markdown={'Hi <script>alert(1)</script> <img src="x" onerror="alert(1)"> <b>bold</b>'}
      />
    );
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
    expect(container.querySelector("[onerror]")).toBeNull();
  });

  it("renders a mermaid fence as a diagram and other fences as code blocks", () => {
    render(
      <MarkdownView
        markdown={
          "```mermaid\ngraph TD; A-->B\n```\n\n```python\nprint('x')\n```\n\n```\nplain\n```"
        }
      />
    );
    expect(screen.getByTestId("mermaid-block")).toHaveTextContent("graph TD; A-->B");
    const blocks = screen.getAllByTestId("code-block");
    expect(blocks).toHaveLength(2);
    expect(blocks[0]).toHaveAttribute("data-language", "python");
    expect(blocks[0]).toHaveTextContent("print('x')");
    expect(blocks[1]).toHaveAttribute("data-language", "text");
  });

  it("leaves inline code inline", () => {
    render(<MarkdownView markdown={"Use `npm test` here"} />);
    expect(screen.getByText("npm test").tagName).toBe("CODE");
    expect(screen.queryByTestId("code-block")).toBeNull();
  });

  it("renders internal links as client links and keeps the anchor", () => {
    render(<MarkdownView markdown={"[guide](/docs/manuals/designer-guide#intro)"} />);
    const a = screen.getByRole("link", { name: "guide" });
    expect(a).toHaveAttribute("href", "/docs/manuals/designer-guide#intro");
    expect(a).not.toHaveAttribute("target");
  });

  it("opens external links safely in a new tab", () => {
    render(<MarkdownView markdown={"[site](https://example.com/x)"} />);
    const a = screen.getByRole("link", { name: "site" });
    expect(a).toHaveAttribute("target", "_blank");
    expect(a).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("drops javascript: link targets", () => {
    render(<MarkdownView markdown={"[x](javascript:alert(1))"} />);
    const a = screen.queryByRole("link", { name: "x" });
    expect(a?.getAttribute("href") ?? "").not.toMatch(/^javascript:/i);
  });

  it("renders in-app asset images through DocImage", () => {
    render(<MarkdownView markdown={"![Diagram](/documents/assets/img/a.png)"} />);
    const img = screen.getByTestId("doc-image");
    expect(img).toHaveAttribute("data-src", "/documents/assets/img/a.png");
    expect(img).toHaveAttribute("data-alt", "Diagram");
  });

  it("does not load images from other origins", () => {
    const { container } = render(<MarkdownView markdown={"![Ext](https://evil.test/p.png)"} />);
    expect(container.querySelector("img")).toBeNull();
    expect(screen.queryByTestId("doc-image")).toBeNull();
  });
});
