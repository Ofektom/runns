import type { Metadata } from "next";

import { MarketsReview } from "@/components/admin/markets-review";

export const metadata: Metadata = { title: "Markets" };

export default function MarketsPage() {
  return (
    <div className="max-w-4xl">
      <h1 className="text-[28px] font-semibold text-ink">Markets</h1>
      <p className="mb-6 text-sm text-muted">
        Internal only: customers never see markets. Verify a candidate by typing its name and setting its point and radius
        yourself. Only active markets are used for matching and prices.
      </p>
      <MarketsReview />
    </div>
  );
}
