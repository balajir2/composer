import { describe, expect, it, vi } from "vitest";

// auth.ts calls NextAuth() at import time; stub it so only the config is under test.
vi.mock("next-auth", () => ({
  default: () => ({ handlers: {}, auth: vi.fn(), signIn: vi.fn(), signOut: vi.fn() }),
}));

describe("authConfig", () => {
  it("offers only the email-and-password provider, even with Azure AD variables set", async () => {
    // The removed Azure AD provider switched itself on from these variables, so
    // setting them makes this test fail if it ever comes back unreviewed.
    vi.stubEnv("AZURE_AD_CLIENT_ID", "client-id");
    vi.stubEnv("AZURE_AD_TENANT_ID", "tenant-id");
    vi.stubEnv("AZURE_AD_CLIENT_SECRET", "not-a-secret");
    vi.resetModules();
    try {
      const { authConfig } = await import("./auth");
      const ids = authConfig.providers.map((provider) =>
        typeof provider === "function" ? provider().id : provider.id
      );
      expect(ids).toEqual(["credentials"]);
    } finally {
      vi.unstubAllEnvs();
    }
  });
});
