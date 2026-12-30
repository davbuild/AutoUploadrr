/** Helpers for Web Push in the browser. */

/** The server's key arrives as unpadded URL-safe base64; `pushManager.subscribe` wants the bytes. */
export function keyToBytes(key: string): Uint8Array {
  const padded = key.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (key.length % 4)) % 4);
  const raw = atob(padded);
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

/** The pieces of a browser subscription the server stores. */
export function subscriptionBody(sub: { endpoint: string; toJSON(): unknown }): { endpoint: string; keys: { p256dh: string; auth: string } } {
  const json = sub.toJSON() as { endpoint?: string; keys?: { p256dh?: string; auth?: string } };
  return { endpoint: sub.endpoint, keys: { p256dh: json.keys?.p256dh ?? "", auth: json.keys?.auth ?? "" } };
}

export type PushState = "unsupported" | "blocked" | "off" | "on";

export function pushSupported(): boolean {
  return typeof navigator !== "undefined" && "serviceWorker" in navigator && typeof window !== "undefined" && "PushManager" in window && "Notification" in window;
}

/** Where this browser stands: can't, was told no, could but hasn't, or already subscribed. */
export function pushState(supported: boolean, permission: string, subscribed: boolean): PushState {
  if (!supported) return "unsupported";
  if (permission === "denied") return "blocked";
  return subscribed && permission === "granted" ? "on" : "off";
}
