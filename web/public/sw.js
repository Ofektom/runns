// Runns agent portal service worker: a stub until Phase 4 adds offline support and push.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
