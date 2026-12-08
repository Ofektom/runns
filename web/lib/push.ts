import { api } from "@/lib/api/client";

function keyBytes(base64: string): Uint8Array<ArrayBuffer> {
  const padded = (base64 + "=".repeat((4 - (base64.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(padded);
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

export type PushTarget = { keyPath: "agent" } | { keyPath: "order"; token: string };

/** Ask for notifications and register this browser for web push. Returns false when the
 * browser can't (iOS needs the app on the Home Screen) or the person said no. */
export async function enablePush(target: PushTarget): Promise<boolean> {
  if (typeof window === "undefined" || !("serviceWorker" in navigator) || !("PushManager" in window)) return false;
  const registration = await navigator.serviceWorker.getRegistration(target.keyPath === "agent" ? "/agent" : "/");
  if (!registration) return false; // registered only in production builds
  const key =
    target.keyPath === "agent"
      ? (await api.GET("/v1/agent/push-key")).data
      : (await api.GET("/v1/orders/by-token/{token}/push-key", { params: { path: { token: target.token } } })).data;
  if (!key?.enabled || !key.public_key) return false;
  if ((await Notification.requestPermission()) !== "granted") return false;
  const subscription =
    (await registration.pushManager.getSubscription()) ??
    (await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key.public_key) }));
  const json = subscription.toJSON() as { endpoint: string; keys: { p256dh: string; auth: string } };
  const body = { endpoint: json.endpoint, p256dh: json.keys.p256dh, auth: json.keys.auth };
  const { error } =
    target.keyPath === "agent"
      ? await api.POST("/v1/agent/push-subscriptions", { body })
      : await api.POST("/v1/orders/by-token/{token}/push-subscriptions", { params: { path: { token: target.token } }, body });
  return !error;
}
