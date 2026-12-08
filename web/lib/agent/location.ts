import type { Fix } from "@/lib/agent/api";

/** One high-accuracy fix, or an Error with a plain reason. */
export function getFix(timeoutMs = 20_000): Promise<Fix> {
  return new Promise((resolve, reject) => {
    if (typeof navigator === "undefined" || !("geolocation" in navigator)) {
      reject(new Error("This phone can't share its location."));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lat: p.coords.latitude, lng: p.coords.longitude, accuracy_m: Math.round(p.coords.accuracy) }),
      (e) =>
        reject(
          new Error(
            e.code === e.PERMISSION_DENIED
              ? "Allow location for Runns in your browser settings."
              : "We couldn't get your location. Step outside and try again.",
          ),
        ),
      { enableHighAccuracy: true, timeout: timeoutMs, maximumAge: 5_000 },
    );
  });
}

type WakeLockSentinelLike = { release: () => Promise<void> };

/** Keep the screen on during an order where the browser allows it (Screen Wake Lock). */
export async function holdScreen(): Promise<() => void> {
  const nav = navigator as Navigator & { wakeLock?: { request: (t: "screen") => Promise<WakeLockSentinelLike> } };
  if (!nav.wakeLock) return () => undefined;
  try {
    const lock = await nav.wakeLock.request("screen");
    return () => void lock.release().catch(() => undefined);
  } catch {
    return () => undefined;
  }
}
