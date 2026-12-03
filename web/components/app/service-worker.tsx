"use client";

import { useEffect } from "react";

/** Registers the customer app's service worker (static assets and the app shell only). */
export function AppServiceWorker() {
  useEffect(() => {
    if ("serviceWorker" in navigator && process.env.NODE_ENV === "production") {
      navigator.serviceWorker.register("/sw-app.js", { scope: "/" }).catch(() => undefined);
    }
  }, []);
  return null;
}
