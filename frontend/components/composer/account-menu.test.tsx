import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccountMenu } from "./account-menu";

const theme = vi.hoisted(() => ({ value: "system", set: vi.fn() }));
vi.mock("next-themes", () => ({
  useTheme: () => ({ theme: theme.value, setTheme: theme.set }),
}));
const auth = vi.hoisted(() => ({ signOut: vi.fn() }));
vi.mock("next-auth/react", () => ({ signOut: auth.signOut }));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

async function open(collapsed = false) {
  render(<AccountMenu email="ada@example.com" collapsed={collapsed} />);
  const trigger = screen.getByRole("button", { name: "Account menu" });
  await act(async () => {
    fireEvent.click(trigger);
  });
}

describe("AccountMenu", () => {
  it("shows the email initial on the trigger", () => {
    render(<AccountMenu email="ada@example.com" collapsed={false} />);
    const trigger = screen.getByRole("button", { name: "Account menu" });
    expect(trigger.textContent).toContain("A");
    expect(trigger.textContent).toContain("ada@example.com");
  });

  it("shows only the initial when collapsed", () => {
    render(<AccountMenu email="ada@example.com" collapsed />);
    const trigger = screen.getByRole("button", { name: "Account menu" });
    expect(trigger.textContent).toBe("A");
  });

  it("lists API keys, Change password, the theme choices and Sign out", async () => {
    await open();
    expect(screen.getByRole("menuitem", { name: /api keys/i })).toHaveAttribute(
      "href",
      "/runs/api-keys"
    );
    expect(screen.getByRole("menuitem", { name: /change password/i })).toHaveAttribute(
      "href",
      "/change-password"
    );
    expect(screen.getByRole("menuitemradio", { name: /system/i })).toHaveAttribute(
      "aria-checked",
      "true"
    );
    expect(screen.getByRole("menuitem", { name: /sign out/i })).toBeInTheDocument();
  });

  it("sets the theme when a choice is picked", async () => {
    await open();
    await act(async () => {
      fireEvent.click(screen.getByRole("menuitemradio", { name: /dark/i }));
    });
    expect(theme.set).toHaveBeenCalledWith("dark");
  });

  it("signs out to /login", async () => {
    await open();
    await act(async () => {
      fireEvent.click(screen.getByRole("menuitem", { name: /sign out/i }));
    });
    expect(auth.signOut).toHaveBeenCalledWith({ callbackUrl: "/login" });
  });
});
