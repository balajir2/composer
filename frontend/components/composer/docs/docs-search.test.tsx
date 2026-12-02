import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import MiniSearch from "minisearch";

const api = vi.hoisted(() => ({ getSearchIndex: vi.fn() }));
vi.mock("@/lib/api/documents", () => api);
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

import { DocsSearchProvider } from "./docs-search-provider";
import { DocsSearchButton } from "./docs-search-button";
import { buildSearchIndex, searchDocs } from "./use-docs-search-index";

const ENTRIES = [
  {
    slug: "manuals/approvals",
    title: "Approval steps",
    section: "User manuals",
    headings: ["Approval steps"],
    text: "Pause a run until a person approves it.",
  },
  {
    slug: "manuals/insights",
    title: "Insights",
    section: "User manuals",
    headings: ["Insights", "Usage", "Usage"],
    text: "Charts of runs and cost. Mentions approval once in the body.",
  },
  {
    slug: "architecture/overview",
    title: "Architecture",
    section: "Architecture",
    headings: ["Architecture"],
    text: "How the insights tables are filled. <script>alert(1)</script> done.",
  },
];

beforeEach(() => {
  push.mockReset();
  api.getSearchIndex.mockReset();
  api.getSearchIndex.mockResolvedValue(ENTRIES);
  Element.prototype.scrollIntoView = vi.fn();
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});
afterEach(cleanup);

function mount(extra?: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DocsSearchProvider>{extra}</DocsSearchProvider>
    </QueryClientProvider>
  );
}

async function openAndType(text: string) {
  fireEvent.keyDown(document, { key: "k", ctrlKey: true });
  const input = await screen.findByRole("combobox", { name: "Search documentation" });
  fireEvent.change(input, { target: { value: text } });
  return input;
}

describe("searchDocs", () => {
  const index = () => buildSearchIndex(ENTRIES);

  it("ranks a title match above a body match", () => {
    const hits = searchDocs(index(), "approval");
    expect(hits[0]?.slug).toBe("manuals/approvals");
    expect(hits.map((h) => h.slug)).toContain("manuals/insights");
  });

  it("finds typos by fuzzy matching", () => {
    expect(searchDocs(index(), "aproval")[0]?.title).toBe("Approval steps");
  });

  it("finds prefixes", () => {
    expect(searchDocs(index(), "insi")[0]?.title).toBe("Insights");
  });

  it("returns at most 20 results", () => {
    const many = Array.from({ length: 30 }, (_, i) => ({
      slug: `p/${i}`,
      title: `Widget ${i}`,
      section: "S",
      headings: [],
      text: "widget",
    }));
    expect(searchDocs(buildSearchIndex(many), "widget")).toHaveLength(20);
  });

  it("anchors a heading hit", () => {
    const hit = searchDocs(index(), "usage")[0];
    expect(hit?.slug).toBe("manuals/insights");
    expect(hit?.heading).toBe("Usage");
    // Headings are ["Insights", "Usage", "Usage"]; the first "Usage" is the plain id.
    expect(hit?.anchor).toBe("usage");
  });

  it("numbers duplicate headings the way github-slugger does", () => {
    // The H1 "Usage" owns the plain id, so the second "Usage" heading is "usage-1".
    const idx = buildSearchIndex([
      { slug: "d", title: "Usage", section: "S", headings: ["Usage", "Intro", "Usage"], text: "x" },
    ]);
    const hit = searchDocs(idx, "usage")[0];
    expect(hit?.heading).toBe("Usage");
    expect(hit?.anchor).toBe("usage-1");
  });

  it("builds a snippet of about 80 characters around the match", () => {
    const text = `${"a ".repeat(100)}needle ${"b ".repeat(100)}`;
    const idx = buildSearchIndex([{ slug: "x", title: "X", section: "S", headings: [], text }]);
    const hit = searchDocs(idx, "needle")[0];
    const joined = hit?.snippet.map((s) => s.text).join("") ?? "";
    expect(joined.length).toBeGreaterThan(0);
    expect(joined.length).toBeLessThan(110);
    expect(hit?.snippet.find((s) => s.match)?.text.toLowerCase()).toBe("needle");
  });

  it("tokenizes accented and Greek words", () => {
    const idx = buildSearchIndex([
      { slug: "u", title: "Unicode", section: "S", headings: [], text: "Un café noir et λόγος." },
    ]);
    expect(searchDocs(idx, "café")[0]?.slug).toBe("u");
    expect(searchDocs(idx, "λόγος")[0]?.slug).toBe("u");
  });

  it("is a MiniSearch instance", () => {
    expect(index()).toBeInstanceOf(MiniSearch);
  });
});

describe("DocsSearch dialog", () => {
  it("opens on Ctrl+K and closes on Escape", async () => {
    mount();
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.keyDown(document, { key: "k", ctrlKey: true });
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole("combobox"), { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("opens on Cmd+K", async () => {
    mount();
    fireEvent.keyDown(document, { key: "k", metaKey: true });
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("opens on / but not while typing in an input", async () => {
    mount(<input aria-label="other" />);
    const other = screen.getByLabelText("other");
    other.focus();
    fireEvent.keyDown(other, { key: "/" });
    expect(screen.queryByRole("dialog")).toBeNull();
    other.blur();
    fireEvent.keyDown(document.body, { key: "/" });
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("opens from the search button", async () => {
    mount(<DocsSearchButton />);
    fireEvent.click(screen.getByRole("button", { name: /search documentation/i }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("shows a loading state while the index loads", async () => {
    api.getSearchIndex.mockReturnValue(new Promise(() => {}));
    mount();
    fireEvent.keyDown(document, { key: "k", ctrlKey: true });
    expect(await screen.findByText(/loading search index/i)).toBeInTheDocument();
  });

  it("shows an error with retry", async () => {
    api.getSearchIndex.mockRejectedValueOnce(new Error("boom"));
    mount();
    fireEvent.keyDown(document, { key: "k", ctrlKey: true });
    const retry = await screen.findByRole("button", { name: /retry/i });
    fireEvent.click(retry);
    await waitFor(() => expect(api.getSearchIndex).toHaveBeenCalledTimes(2));
  });

  it("shows the shortcut hint before typing", async () => {
    mount();
    fireEvent.keyDown(document, { key: "k", ctrlKey: true });
    expect(await screen.findByText(/to open search/i)).toBeInTheDocument();
  });

  it("shows an empty state", async () => {
    mount();
    await openAndType("zzzzqqq");
    expect(await screen.findByText("No results for “zzzzqqq”")).toBeInTheDocument();
  });

  it("groups results by section and announces the count", async () => {
    mount();
    await openAndType("insights");
    expect(
      await screen.findByText("Architecture", { selector: "[cmdk-group-heading]" })
    ).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/\d+ results?/);
  });

  it("navigates to a heading anchor", async () => {
    mount();
    const input = await openAndType("usage");
    await screen.findAllByRole("option");
    fireEvent.keyDown(input, { key: "Enter" });
    expect(push).toHaveBeenCalledWith("/docs/manuals/insights#usage");
  });

  it("navigates to the second result with Down then Enter", async () => {
    mount();
    const input = await openAndType("insights");
    const options = await screen.findAllByRole("option");
    expect(options.length).toBeGreaterThan(1);
    // Expected target comes from the rendered (grouped) order, not the ranked order.
    const second = options[1]?.getAttribute("data-value") ?? "";
    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });
    const url = push.mock.calls[0]?.[0] as string;
    expect(url).toBe(`/docs/${second.replace(/#$/, "")}`);
  });

  it("ignores Ctrl+Shift+K and toggles closed on a second Ctrl+K", async () => {
    mount();
    fireEvent.keyDown(document, { key: "K", ctrlKey: true, shiftKey: true });
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.keyDown(document, { key: "k", ctrlKey: true });
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "k", ctrlKey: true });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("prevents the browser default only when it opens search", async () => {
    mount();
    const open = new KeyboardEvent("keydown", {
      key: "k",
      ctrlKey: true,
      cancelable: true,
      bubbles: true,
    });
    document.dispatchEvent(open);
    expect(open.defaultPrevented).toBe(true);
    await screen.findByRole("dialog");
    const other = new KeyboardEvent("keydown", {
      key: "k",
      altKey: true,
      cancelable: true,
      bubbles: true,
    });
    document.dispatchEvent(other);
    expect(other.defaultPrevented).toBe(false);
  });

  it("types a slash into the search input without toggling", async () => {
    mount();
    const input = await openAndType("a");
    const ev = new KeyboardEvent("keydown", { key: "/", cancelable: true, bubbles: true });
    input.dispatchEvent(ev);
    expect(ev.defaultPrevented).toBe(false);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("finds a typo typed through the dialog", async () => {
    mount();
    await openAndType("aproval");
    expect(await screen.findByRole("option", { name: /Approval steps/ })).toBeInTheDocument();
  });

  it("returns focus to the trigger after Escape", async () => {
    mount(<DocsSearchButton />);
    const trigger = screen.getByRole("button", { name: /search documentation/i });
    trigger.focus();
    fireEvent.click(trigger);
    const input = await screen.findByRole("combobox");
    fireEvent.keyDown(input, { key: "Escape" });
    await waitFor(() => expect(document.activeElement).toBe(trigger));
  });

  it("does not refocus the trigger after selecting a result", async () => {
    mount(<DocsSearchButton />);
    const trigger = screen.getByRole("button", { name: /search documentation/i });
    trigger.focus();
    fireEvent.click(trigger);
    const input = await screen.findByRole("combobox");
    fireEvent.change(input, { target: { value: "insights" } });
    await screen.findAllByRole("option");
    const focus = vi.spyOn(trigger, "focus");
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await new Promise((r) => setTimeout(r, 50));
    expect(focus).not.toHaveBeenCalled();
  });

  it("prefetches the index when the search button is hovered", () => {
    mount(<DocsSearchButton />);
    fireEvent.mouseEnter(screen.getByRole("button", { name: /search documentation/i }));
    expect(api.getSearchIndex).toHaveBeenCalledTimes(1);
  });

  it("renders HTML in snippets as text", async () => {
    mount();
    await openAndType("alert");
    await screen.findAllByRole("option");
    expect(document.querySelector("script")).toBeNull();
    expect(document.body.textContent).toContain("<script>");
  });
});
