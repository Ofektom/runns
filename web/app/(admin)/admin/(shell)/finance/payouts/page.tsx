import type { Metadata } from "next";

import { FinanceTabs, PayoutsPanel } from "@/components/admin/finance";

export const metadata: Metadata = { title: "Payouts" };

export default function PayoutsPage() {
  return (
    <div className="max-w-5xl">
      <h1 className="text-[28px] font-semibold text-ink">Finance</h1>
      <p className="mb-4 text-sm text-muted">
        At 18:00 each agent&apos;s and rider&apos;s earnings for the day become one payout, less WhatsApp messages and the
        trust reserve. Nothing is sent until an owner or finance admin approves the batch.
      </p>
      <FinanceTabs />
      <PayoutsPanel />
    </div>
  );
}
