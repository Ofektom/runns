"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { api, problemMessage } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type Market = components["schemas"]["MarketOut"];
type Status = "pending" | "active" | "rejected";

async function data<T>(call: Promise<{ data?: T; error?: unknown }>): Promise<T> {
  const { data: d, error } = await call;
  if (error !== undefined || d === undefined) throw new Error(problemMessage(error));
  return d;
}

const UNNAMED = ["Unnamed spot", "Unnamed market"];

/** Most markets are known by their community ("Itam" -> "Itam market"); a few have a proper
 * name ("Akpan Andem"). Active markets can be edited the same way. */
function VerifyForm({ market, onDone }: { market: Market; onDone: () => void }) {
  const active = market.status === "active";
  const [community, setCommunity] = useState(UNNAMED.includes(market.community) ? "" : market.community);
  const [properName, setProperName] = useState(market.proper_name ?? "");
  const [lat, setLat] = useState(String(market.lat ?? ""));
  const [lng, setLng] = useState(String(market.lng ?? ""));
  const [radius, setRadius] = useState(String(market.radius_m));
  const verify = useMutation({
    mutationFn: () =>
      data(
        api.POST("/v1/admin/markets/{market_id}/verify", {
          params: { path: { market_id: market.id } },
          body: {
            community: community.trim(),
            proper_name: properName.trim() || null,
            lat: Number(lat),
            lng: Number(lng),
            radius_m: Number(radius),
          },
        }),
      ),
    onSuccess: onDone,
  });
  const reject = useMutation({
    mutationFn: () => data(api.POST("/v1/admin/markets/{market_id}/reject", { params: { path: { market_id: market.id } } })),
    onSuccess: onDone,
  });
  return (
    <form
      className="grid gap-2 sm:grid-cols-[2fr_2fr_1fr_1fr_1fr_auto_auto] sm:items-end"
      onSubmit={(e) => {
        e.preventDefault();
        verify.mutate();
      }}
    >
      {[
        ["Community (e.g. Itam)", community, setCommunity],
        ["Proper name, only if it has one", properName, setProperName],
        ["Latitude", lat, setLat],
        ["Longitude", lng, setLng],
        ["Radius (m)", radius, setRadius],
      ].map(([label, value, set]) => (
        <label key={label as string} className="text-xs text-muted">
          {label as string}
          <input
            value={value as string}
            onChange={(e) => (set as (v: string) => void)(e.target.value)}
            className="mt-1 h-9 w-full rounded-md border border-line px-2 text-sm text-ink"
          />
        </label>
      ))}
      <Button type="submit" disabled={community.trim().length < 2 || verify.isPending}>
        {active ? "Save" : "Verify"}
      </Button>
      {active ? null : (
        <Button type="button" variant="outline" onClick={() => reject.mutate()} disabled={reject.isPending}>
          Reject
        </Button>
      )}
      {verify.isError || reject.isError ? (
        <p role="alert" className="text-xs text-critical sm:col-span-7">
          {(verify.error ?? reject.error)?.message}
        </p>
      ) : null}
    </form>
  );
}

/** Market candidates (OpenStreetMap, agents' stops, Google place IDs) waiting for an admin. */
export function MarketsReview() {
  const client = useQueryClient();
  const [status, setStatus] = useState<Status>("pending");
  const markets = useQuery({
    queryKey: ["admin", "markets", status],
    queryFn: () => data(api.GET("/v1/admin/markets", { params: { query: { status } } })),
  });
  const refresh = () => void client.invalidateQueries({ queryKey: ["admin", "markets"] });
  return (
    <div className="flex flex-col gap-4">
      <div role="tablist" aria-label="Market status" className="flex gap-2">
        {(["pending", "active", "rejected"] as const).map((s) => (
          <button
            key={s}
            role="tab"
            type="button"
            aria-selected={status === s}
            onClick={() => setStatus(s)}
            className="rounded-full border border-line px-4 py-2 text-sm capitalize aria-selected:bg-primary aria-selected:text-white"
          >
            {s} {markets.data ? `(${markets.data.counts[s] ?? 0})` : ""}
          </button>
        ))}
      </div>
      {markets.data?.items.map((m) => (
        <Card key={m.id} className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className="font-semibold text-ink">{m.name}</span>
            <span className="text-muted">
              from {m.source}
              {m.has_place_id ? " · has a Google place ID" : ""} · {m.lat?.toFixed(5)}, {m.lng?.toFixed(5)}
              {m.notes ? ` · ${m.notes}` : ""}
            </span>
          </div>
          {status === "rejected" ? null : <VerifyForm market={m} onDone={refresh} />}
        </Card>
      ))}
      {markets.data && !markets.data.items.length ? <p className="text-sm text-muted">Nothing here.</p> : null}
      {markets.isError ? <p role="alert" className="text-sm text-critical">{markets.error.message}</p> : null}
    </div>
  );
}
