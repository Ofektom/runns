import type { Metadata } from "next";

import { FinanceTabs, ReconPanel } from "@/components/admin/finance";
import { SameDayPanel } from "@/components/admin/same-day";

export const metadata: Metadata = { title: "Finance" };

export default function FinancePage() {
  return (
    <div className="max-w-5xl">
      <h1 className="text-[28px] font-semibold text-ink">Finance</h1>
      <p className="mb-4 text-sm text-muted">
        Each night Runns checks Paystack&apos;s records for the day against its own. Anything that doesn&apos;t match opens an
        issue here. Resolve it with a note once you know why.
      </p>
      <FinanceTabs />
      <SameDayPanel />
      <ReconPanel />
    </div>
  );
}
