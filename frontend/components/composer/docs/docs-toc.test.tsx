import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DocsToc } from "./docs-toc";

type Callback = (entries: Partial<IntersectionObserverEntry>[]) => void;
const observers: { callback: Callback; observed: Element[] }[] = [];

beforeEach(() => {
  observers.length = 0;
  class FakeObserver {
    entry: { callback: Callback; observed: Element[] };
    constructor(cb: Callback) {
      this.entry = { callback: cb, observed: [] };
      observers.push(this.entry);
    }
    observe(el: Element) {
      this.entry.observed.push(el);
    }
    unobserve() {}
    disconnect() {
      this.entry.observed = [];
    }
  }
  vi.stubGlobal("IntersectionObserver", FakeObserver);
  for (const id of ["intro", "setup", "details"]) {
    const h = document.createElement("h2");
    h.id = id;
    document.body.appendChild(h);
  }
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

const HEADINGS = [
  { level: 1, text: "Title", id: "title" },
  { level: 2, text: "Intro", id: "intro" },
  { level: 3, text: "Setup", id: "setup" },
  { level: 4, text: "Deep", id: "deep" },
  { level: 2, text: "Details", id: "details" },
];

function intersect(id: string, isIntersecting: boolean) {
  const target = document.getElementById(id)!;
  act(() => observers[0]!.callback([{ target, isIntersecting }]));
}

describe("DocsToc", () => {
  it("lists only H2 and H3 headings, with anchor links", () => {
    render(<DocsToc headings={HEADINGS} />);
    const links = screen.getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")]);
    expect(links).toEqual([
      ["Intro", "#intro"],
      ["Setup", "#setup"],
      ["Details", "#details"],
    ]);
  });

  it("renders nothing when there are no H2 or H3 headings", () => {
    const { container } = render(<DocsToc headings={[HEADINGS[0]!]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("highlights the heading that scrolls into view", () => {
    render(<DocsToc headings={HEADINGS} />);
    intersect("setup", true);
    expect(screen.getByRole("link", { name: "Setup" })).toHaveAttribute("aria-current", "location");
    expect(screen.getByRole("link", { name: "Intro" })).not.toHaveAttribute("aria-current");
  });

  it("prefers the earliest visible heading, and keeps the last one when none is visible", () => {
    render(<DocsToc headings={HEADINGS} />);
    intersect("details", true);
    intersect("intro", true);
    expect(screen.getByRole("link", { name: "Intro" })).toHaveAttribute("aria-current", "location");
    intersect("intro", false);
    expect(screen.getByRole("link", { name: "Details" })).toHaveAttribute(
      "aria-current",
      "location"
    );
    intersect("details", false);
    expect(screen.getByRole("link", { name: "Details" })).toHaveAttribute(
      "aria-current",
      "location"
    );
  });
});
