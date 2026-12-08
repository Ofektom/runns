import type { Metadata } from "next";

import { FinanceTabs, RefundsPanel } from "@/components/admin/finance";

export const metadata: Metadata = { title: "Refunds" };

export default function RefundsPage() {
  return (
    <div className="max-w-5xl">
      <h1 className="text-[28px] font-semibold text-ink">Finance</h1>
      <p className="mb-4 text-sm text-muted">
        Refunds go back to the customer&apos;s card or account through Paystack. When the bank needs an account number, the
        customer gives it on their order page; you can also retry or send the money by bank transfer.
      </p>
      <FinanceTabs />
      <RefundsPanel />
    </div>
  );
}
