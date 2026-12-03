import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { usePersistedFlag } from "./use-persisted-flag";

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

function Probe({ k }: { k: string }) {
  const [v, set] = usePersistedFlag(k, false);
  return (
    <button type="button" onClick={() => set(!v)}>
      {v ? "on" : "off"}
    </button>
  );
}

describe("usePersistedFlag", () => {
  it("reads a stored value after mount", () => {
    localStorage.setItem("k", "1");
    render(<Probe k="k" />);
    expect(screen.getByRole("button").textContent).toBe("on");
  });
  it("writes the new value", () => {
    render(<Probe k="k" />);
    act(() => screen.getByRole("button").click());
    expect(localStorage.getItem("k")).toBe("1");
  });
  it("survives a throwing localStorage", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("denied");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("denied");
    });
    render(<Probe k="k" />);
    act(() => screen.getByRole("button").click());
    expect(screen.getByRole("button").textContent).toBe("on");
  });
});
