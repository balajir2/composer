import { cleanup, render, screen, act } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useTheme } from "next-themes";
import { Providers } from "./providers";

Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  }),
});

vi.mock("next-auth/react", () => ({
  SessionProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

afterEach(() => {
  cleanup();
  document.documentElement.className = "";
  localStorage.clear();
});

function Probe() {
  const { theme, setTheme } = useTheme();
  return (
    <button type="button" onClick={() => setTheme("dark")}>
      theme:{theme ?? "none"}
    </button>
  );
}

describe("Providers theme", () => {
  it("defaults to the system theme", () => {
    render(
      <Providers>
        <Probe />
      </Providers>
    );
    expect(screen.getByRole("button").textContent).toBe("theme:system");
  });

  it("puts the dark class on <html> when dark is chosen", () => {
    render(
      <Providers>
        <Probe />
      </Providers>
    );
    act(() => screen.getByRole("button").click());
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(localStorage.getItem("theme")).toBe("dark");
  });
});
