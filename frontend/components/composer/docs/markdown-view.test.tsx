import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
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
    const link = screen.getByRole("link", { name: "Link to section: Approvals" });
    expect(link).toHaveAttribute("href", "#approvals");
    expect(link.className).toContain("focus-visible:opacity-100");
    expect(link.className).toContain("pointer-coarse:opacity-60");
  });

  it("copies the full heading URL and announces it, while still setting the hash", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<MarkdownView markdown={"## Approvals"} />);
    await act(async () => {
      fireEvent.click(screen.getByRole("link", { name: "Link to section: Approvals" }));
    });
    expect(writeText).toHaveBeenCalledWith(new URL("#approvals", window.location.href).href);
    expect(screen.getByRole("status")).toHaveTextContent("Link copied");
  });

  it("keeps duplicate-heading ids aligned with the backend when the page starts with an H1", () => {
    render(<MarkdownView markdown={"# Setup\n\nintro\n\n## Setup"} />);
    const ids = screen.getAllByRole("heading").map((h) => h.id);
    expect(ids).toEqual(["setup", "setup-1"]);
  });

  it("announces when copying a heading link fails", async () => {
    const writeText = vi.fn().mockRejectedValue(new Error("denied"));
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<MarkdownView markdown={"## Approvals"} />);
    await act(async () => {
      fireEvent.click(screen.getByRole("link", { name: "Link to section: Approvals" }));
    });
    expect(screen.getByRole("status")).toHaveTextContent("Copy failed");
  });

  it("renders afterTitle right after the leading H1 without changing heading ids", () => {
    render(
      <MarkdownView
        markdown={"# Setup\n\nintro\n\n## Setup"}
        afterTitle={<p data-testid="after">Updated today</p>}
      />
    );
    const h1 = screen.getByRole("heading", { level: 1 });
    const after = screen.getByTestId("after");
    expect(h1.compareDocumentPosition(after) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(h1.nextElementSibling).toBe(after);
    expect(screen.getAllByRole("heading").map((h) => h.id)).toEqual(["setup", "setup-1"]);
    expect(screen.getAllByTestId("after")).toHaveLength(1);
  });

  it("can demote the H1 to an H2 without changing its id", () => {
    render(<MarkdownView markdown={"# Composer"} demoteTitle />);
    expect(screen.queryByRole("heading", { level: 1 })).toBeNull();
    expect(screen.getByRole("heading", { level: 2 }).id).toBe("composer");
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
    expect(blocks[1]).toHaveAttribute("data-language", "");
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

  it("treats protocol-relative links as external, not internal", () => {
    render(<MarkdownView markdown={"[evil](//evil.test/x)"} />);
    const a = screen.getByRole("link", { name: "evil" });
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

  it("rejects image paths that climb out of the assets folder", () => {
    render(<MarkdownView markdown={"![Up](/documents/assets/../../admin/users)"} />);
    expect(screen.queryByTestId("doc-image")).toBeNull();
    render(<MarkdownView markdown={"![Enc](/documents/assets/%2e%2e/steps)"} />);
    expect(screen.queryByTestId("doc-image")).toBeNull();
  });

  it("does not load images from other origins", () => {
    const { container } = render(<MarkdownView markdown={"![Ext](https://evil.test/p.png)"} />);
    expect(container.querySelector("img")).toBeNull();
    expect(screen.queryByTestId("doc-image")).toBeNull();
  });
});
