"use client";

import { useQuery } from "@tanstack/react-query";

import { Card } from "@/components/ui/card";
import { api, problemMessage } from "@/lib/api/client";

const SKU_LABEL: Record<string, string> = {
  dynamic_maps: "Map loads",
  autocomplete: "Searches",
  place_details: "Place details",
  geocoding: "Address lookups",
};

/** Today's Google calls against the caps, and fallbacks to OpenStreetMap (Phase 2.2). */
export function MapsToday() {
  const today = useQuery({
    queryKey: ["admin", "maps", "today"],
    queryFn: async () => {
      const { data, error } = await api.GET("/v1/admin/maps/today");
      if (error !== undefined || data === undefined) throw new Error(problemMessage(error));
      return data;
    },
    refetchInterval: 60_000,
  });
  if (today.isError) return <Card className="text-sm text-critical">{today.error.message}</Card>;
  if (!today.data) return <Card className="text-sm text-muted">Loading maps usage…</Card>;
  const { provider, tracking_provider, usage, caps, errors } = today.data;
  const fallbacks = Object.values(errors).reduce((a, b) => a + b, 0);
  return (
    <Card className="flex flex-col gap-3 text-sm">
      <h2 className="text-lg font-semibold text-ink">Maps today</h2>
      <p className="text-muted">
        Location screen: <strong className="text-ink">{provider === "google" ? "Google" : "OpenStreetMap"}</strong> · Tracking:{" "}
        <strong className="text-ink">{tracking_provider === "google" ? "Google" : "OpenStreetMap"}</strong>
      </p>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-1">
        {Object.keys(SKU_LABEL).map((sku) => (
          <div key={sku} className="flex justify-between gap-2">
            <dt className="text-muted">{SKU_LABEL[sku]}</dt>
            <dd className="font-medium text-ink tabular-nums">
              {usage[sku] ?? 0} / {caps[sku] ?? 0}
            </dd>
          </div>
        ))}
      </dl>
      <p className={fallbacks ? "font-medium text-warning" : "text-muted"}>
        Fallbacks to OpenStreetMap: {fallbacks}
        {fallbacks
          ? ` (${Object.entries(errors)
              .map(([reason, n]) => `${reason} ${n}`)
              .join(", ")})`
          : ""}
      </p>
    </Card>
  );
}
