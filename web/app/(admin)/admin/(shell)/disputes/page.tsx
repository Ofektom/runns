import type { Metadata } from "next";

import { DisputesAdmin } from "@/components/admin/disputes";

export const metadata: Metadata = { title: "Disputes" };

export default function DisputesPage() {
  return (
    <div>
      <h1 className="text-[28px] font-semibold text-ink">Disputes</h1>
      <p className="mb-6 text-sm text-muted">Decide within the time shown (counted inside dispute hours). Every decision is audited.</p>
      <DisputesAdmin />
    </div>
  );
}
