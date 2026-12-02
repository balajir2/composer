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

import { apiFetch } from "./client";

describe("apiFetch", () => {
  const fetchMock = vi.fn();
  const ok = (body: unknown, status = 200) =>
    ({ ok: true, status, json: async () => body }) as unknown as Response;
  beforeEach(() => {
    auth.session = { accessToken: "tok" };
    auth.signOut.mockReset();
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("returns the parsed JSON body", async () => {
    fetchMock.mockResolvedValue(ok({ a: 1 }));
    expect(await apiFetch("/x")).toEqual({ a: 1 });
  });

  it("returns undefined for 204", async () => {
    fetchMock.mockResolvedValue({ ok: true, status: 204 } as Response);
    expect(await apiFetch("/x")).toBeUndefined();
  });

  it("sets the Authorization header and defaults Content-Type when a body is sent", async () => {
    fetchMock.mockResolvedValue(ok({}));
    await apiFetch("/x", { method: "POST", body: "{}" });
    const headers = new Headers(fetchMock.mock.calls[0]![1].headers);
    expect(headers.get("Authorization")).toBe("Bearer tok");
    expect(headers.get("Content-Type")).toBe("application/json");
  });

  it("adds no Content-Type without a body, and keeps one that was given", async () => {
    fetchMock.mockResolvedValue(ok({}));
    await apiFetch("/x");
    await apiFetch("/x", { method: "POST", body: "a", headers: { "Content-Type": "text/plain" } });
    expect(new Headers(fetchMock.mock.calls[0]![1].headers).has("Content-Type")).toBe(false);
    expect(new Headers(fetchMock.mock.calls[1]![1].headers).get("Content-Type")).toBe("text/plain");
  });

  it("signs out on a 401", async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 401, json: async () => ({}) } as Response);
    await expect(apiFetch("/x")).rejects.toMatchObject({ status: 401 });
    expect(auth.signOut).toHaveBeenCalled();
  });

  it("short-circuits without a request when the refresh token failed", async () => {
    auth.session = { error: "RefreshAccessTokenError" };
    await expect(apiFetch("/x")).rejects.toMatchObject({ status: 401 });
    expect(auth.signOut).toHaveBeenCalled();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("throws ComposerApiError with the status for a non-JSON error body", async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 500,
      json: async () => {
        throw new SyntaxError("not json");
      },
    } as unknown as Response);
    const err = await apiFetch("/x").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ComposerApiError);
    expect(err).toMatchObject({ status: 500, message: "Composer API 500" });
  });

  it("carries the server's detail text on a JSON error", async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 422,
      json: async () => ({ detail: "bad input" }),
    } as unknown as Response);
    await expect(apiFetch("/x")).rejects.toMatchObject({ status: 422, message: "422: bad input" });
  });
});
