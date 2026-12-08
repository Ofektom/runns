import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { AgentGate } from "@/components/agent/agent-gate";
import { ServiceWorkerRegistration } from "@/components/agent/service-worker-registration";
import { AgentSessionProvider } from "@/lib/agent/session";

export const metadata: Metadata = {
  title: { default: "Runns agent", template: "%s · Runns agent" },
  manifest: "/agent.webmanifest",
  appleWebApp: { capable: true, title: "Runns agent", statusBarStyle: "default" },
  robots: { index: false, follow: false },
};

export const viewport: Viewport = { themeColor: "#F7F6F1", viewportFit: "cover", width: "device-width", initialScale: 1 };

/** The agent app (PWA): sign in by SMS code, join, then home, orders, wallet and profile. */
export default function AgentLayout({ children }: { children: ReactNode }) {
  return (
    <AgentSessionProvider>
      <div className="mx-auto flex min-h-dvh w-full max-w-md flex-col bg-ground">
        <AgentGate>{children}</AgentGate>
      </div>
      <ServiceWorkerRegistration />
    </AgentSessionProvider>
  );
}
