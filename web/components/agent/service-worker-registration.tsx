"use client";

import { useEffect } from "react";

/** Registers the agent app service worker (install and web push). */
export function ServiceWorkerRegistration() {
  useEffect(() => {
    if ("serviceWorker" in navigator && process.env.NODE_ENV === "production") {
      navigator.serviceWorker.register("/sw.js", { scope: "/agent" }).catch(() => undefined);
    }
  }, []);
  return null;
}
