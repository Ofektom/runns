import type { Metadata } from "next";

import { Wordmark } from "@/components/brand/wordmark";
import { ServiceWorkerRegistration } from "@/components/agent/service-worker-registration";

export const metadata: Metadata = { title: "Agent portal", robots: { index: false, follow: false } };

// Placeholder; the agent portal is built in Phase 4 (docs/wireframes/png/agent-home.png).
export default function AgentHomePage() {
  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col px-5 py-8">
      <div className="mb-6">
        <Wordmark size={24} />
      </div>
      <h1 className="mb-2 text-xl font-semibold text-ink">Agent portal</h1>
      <p className="text-sm text-muted">Your orders, wallet and profile will live here.</p>
      <ServiceWorkerRegistration />
    </main>
  );
}
