import type { Metadata } from "next";

import { AgentsAdmin } from "@/components/admin/agents";

export const metadata: Metadata = { title: "Agents & KYC" };

export default function AgentsPage() {
  return (
    <div>
      <h1 className="text-[28px] font-semibold text-ink">Agents &amp; KYC</h1>
      <p className="mb-6 text-sm text-muted">Every application is checked by a person. Approving creates the agent&apos;s payout account.</p>
      <AgentsAdmin />
    </div>
  );
}
