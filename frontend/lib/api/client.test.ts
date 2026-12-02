import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const auth = vi.hoisted(() => ({
  session: { accessToken: "tok" } as Record<string, unknown> | null,
  signOut: vi.fn(),
}));
vi.mock("next-auth/react", () => ({
  getSession: async () => auth.session,
  signOut: auth.signOut,
}));

import { apiFetchBlob, ComposerApiError } from "./client";

describe("apiFetchBlob", () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    auth.session = { accessToken: "tok" };
    auth.signOut.mockReset();
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("sends the bearer token and returns the body as a Blob", async () => {
    const body = new Blob(["png-bytes"], { type: "image/png" });
    fetchMock.mockResolvedValue({ ok: true, status: 200, blob: async () => body });
    const blob = await apiFetchBlob("/documents/assets/a.png");
    expect(blob).toBe(body);
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toMatch(/\/documents\/assets\/a\.png$/);
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer tok");
  });

  it("throws ComposerApiError on a non-2xx response", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ detail: "nope" }), { status: 404 }));
    await expect(apiFetchBlob("/documents/assets/x.png")).rejects.toMatchObject({
      status: 404,
    });
    await expect(apiFetchBlob("/documents/assets/x.png")).rejects.toBeInstanceOf(ComposerApiError);
  });

  it("signs out when the refresh token failed", async () => {
    auth.session = { error: "RefreshAccessTokenError" };
    await expect(apiFetchBlob("/documents/assets/x.png")).rejects.toMatchObject({ status: 401 });
    expect(auth.signOut).toHaveBeenCalled();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
