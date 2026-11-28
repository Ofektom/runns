"use client";

import { useEffect } from "react";

/** Registers the agent portal service worker (a stub until Phase 4). */
export function ServiceWorkerRegistration() {
  useEffect(() => {
    if ("serviceWorker" in navigator && process.env.NODE_ENV === "production") {
      navigator.serviceWorker.register("/sw.js", { scope: "/agent" }).catch(() => undefined);
    }
  }, []);
  return null;
}
