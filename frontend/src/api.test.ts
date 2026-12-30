import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, OFFLINE, api, detail, forgetLegacyToken, statusText } from "./api";

function reply(status: number, body: unknown, statusTextValue = "") {
  return new Response(typeof body === "string" ? body : JSON.stringify(body), { status, statusText: statusTextValue });
}

// the tests run in plain Node: give the token store something to read
beforeEach(() => vi.stubGlobal("localStorage", { getItem: () => null, setItem: () => {}, removeItem: () => {} }));
afterEach(() => vi.unstubAllGlobals());

describe("detail", () => {
  it("uses the server's message as is", () => {
    expect(detail({ detail: "No existe ese trabajo" }, "x")).toBe("No existe ese trabajo");
  });

  it("falls back when there is no usable message", () => {
    expect(detail(null, "Respuesta")).toBe("Respuesta");
    expect(detail({ detail: "   " }, "Respuesta")).toBe("Respuesta");
    expect(detail({}, "Respuesta")).toBe("Respuesta");
  });

  it("joins the old list form of validation errors, in Spanish when an item has no message", () => {
    expect(detail({ detail: [{ msg: "uno" }, { msg: "dos" }, {}] }, "x")).toBe("uno; dos; dato no válido");
  });
});

describe("statusText", () => {
  it("knows the usual statuses and never shows English or an empty string", () => {
    expect(statusText(404)).toBe("No encontrado");
    expect(statusText(503)).toBe("El servidor no está disponible ahora mismo");
    expect(statusText(418)).toBe("Error 418");
  });
});

describe("api errors", () => {
  it("shows the server's Spanish message", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => reply(409, { detail: "El trabajo no está esperando revisión" })));
    await expect(api("/jobs/1/approve", { method: "POST" })).rejects.toMatchObject({ status: 409, message: "El trabajo no está esperando revisión" });
  });

  it("does not show a proxy's English reason phrase when the body is not ours", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => reply(502, "<html>Bad Gateway</html>", "Bad Gateway")));
    await expect(api("/jobs")).rejects.toMatchObject({ status: 502, message: "Respuesta incorrecta de un servicio externo" });
  });

  it("explains in Spanish when the server cannot be reached", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    const error = (await api("/jobs").catch((e: unknown) => e)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 0, message: OFFLINE });
    expect(error.message).not.toMatch(/fetch/i);
  });

  it("lets a cancelled request stay a cancellation", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new DOMException("aborted", "AbortError"); }));
    await expect(api("/jobs")).rejects.toMatchObject({ name: "AbortError" });
  });
});

describe("the session", () => {
  it("sends the CSRF header on every request and never an Authorization header", async () => {
    const fetchMock = vi.fn(async () => reply(200, {}));
    vi.stubGlobal("fetch", fetchMock);
    await api("/queue/pause", { method: "POST" });
    const headers = new Headers((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].headers);
    expect(headers.get("X-AUR-CSRF")).toBe("1");
    expect(headers.has("Authorization")).toBe(false);
  });

  it("removes the token an older version kept in localStorage", () => {
    const removeItem = vi.fn();
    vi.stubGlobal("localStorage", { getItem: () => null, setItem: () => {}, removeItem });
    forgetLegacyToken();
    expect(removeItem).toHaveBeenCalledWith("aur.token");
  });

  it("copes with storage being blocked", () => {
    vi.stubGlobal("localStorage", { removeItem: () => { throw new Error("blocked"); } });
    expect(() => forgetLegacyToken()).not.toThrow();
  });
});
