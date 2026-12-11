import type { Metadata } from "next";

import { ConfigChecks } from "@/components/admin/config-checks";
import { MapsToday } from "@/components/admin/maps-today";
import { Card } from "@/components/ui/card";

export const metadata: Metadata = { title: "Overview" };

export default function OverviewPage() {
  return (
    <div className="max-w-3xl">
      <h1 className="text-[28px] font-semibold text-ink">Overview</h1>
      <p className="mb-6 text-sm text-muted">The dashboard screens arrive in Phase 5.</p>
      <ConfigChecks />
      <MapsToday />
      <Card className="mt-4 text-sm text-muted">
        Nothing to show yet. Orders, agents and money will appear here once WhatsApp ordering and payments are
        live.
      </Card>
    </div>
  );
}
