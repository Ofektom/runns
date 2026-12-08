import type { Metadata } from "next";

import { LiveOrders } from "@/components/admin/agents";

export const metadata: Metadata = { title: "Live orders" };

export default function LivePage() {
  return (
    <div>
      <h1 className="text-[28px] font-semibold text-ink">Live orders</h1>
      <p className="mb-6 text-sm text-muted">Refreshes every 10 seconds. A location older than 2 minutes is shown in red.</p>
      <LiveOrders />
    </div>
  );
}
