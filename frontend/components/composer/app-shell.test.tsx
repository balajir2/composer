import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "./app-shell";

vi.mock("next/navigation", () => ({ usePathname: () => "/designer" }));
vi.mock("next-auth/react", () => ({
  useSession: () => ({ data: { user: { email: "ada@example.com" }, role: "member" } }),
  signOut: vi.fn(),
}));
vi.mock("next-themes", () => ({ useTheme: () => ({ theme: "system", setTheme: vi.fn() }) }));

afterEach(() => {
  cleanup();
  localStorage.clear();
});

describe("AppShell", () => {
  it("has no Sign out or email in the header", () => {
    render(
      <AppShell role="designer">
        <p>body</p>
      </AppShell>
    );
    const header = screen.getByRole("banner");
    expect(header.textContent).not.toMatch(/sign out|ada@example.com/i);
  });

  it("makes the content column the scroll container", () => {
    render(
      <AppShell role="designer">
        <p>body</p>
      </AppShell>
    );
    expect(document.getElementById("app-content")?.className).toContain("overflow-y-auto");
  });

  it("collapses to the rail and remembers it", () => {
    render(
      <AppShell role="designer">
        <p>body</p>
      </AppShell>
    );
    act(() => {
      fireEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    });
    expect(localStorage.getItem("composer.nav.collapsed")).toBe("1");
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toBeInTheDocument();
  });
});
