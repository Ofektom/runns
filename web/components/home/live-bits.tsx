"use client";

import { useQuery } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import { useState } from "react";

import { mapStyleUrl } from "@/lib/map";
import { formatNaira } from "@/lib/money";
import { getConfig } from "@/lib/order/api";

const MarketsMap = dynamic(() => import("@/components/home/markets-map"), { ssr: false });
const MAP_STYLE = mapStyleUrl();

function hour(hhmm: string): string {
  const [h, m] = hhmm.split(":").map(Number);
  const twelve = h % 12 || 12;
  return `${m ? `${twelve}:${String(m).padStart(2, "0")}` : twelve} ${h < 12 ? "am" : "pm"}`;
}

function useConfig() {
  return useQuery({ queryKey: ["config"], queryFn: getConfig, staleTime: 5 * 60_000 });
}

/** "Order by 9 pm, delivered tomorrow by 1 pm", from the live settings. */
export function DeliveryLine({ className }: { className?: string }) {
  const config = useConfig().data;
  if (!config?.slots.length) return null;
  return (
    <p className={className}>
      Order by {hour(config.next_day_cutoff)}, delivered tomorrow by {hour(config.slots[0].deliver_by)}.
    </p>
  );
}

export function MinimumBasket() {
  const config = useConfig().data;
  return config ? <>{formatNaira(config.min_basket_kobo)}</> : <>a small minimum</>;
}

export function DeliveryTimes() {
  const config = useConfig().data;
  if (!config) return <>Order by the evening cutoff and we deliver the next day in the slot you choose.</>;
  const slots = config.slots.map((s) => `${s.label.replace(/^Tomorrow /, "").toLowerCase()} (by ${hour(s.deliver_by)})`);
  return (
    <>
      Order by {hour(config.next_day_cutoff)} and we deliver the next day in the slot you choose: {slots.join(", ")}.
      {config.same_day_enabled ? " Same-day runs are available too." : " Same-day runs are coming soon."}
    </>
  );
}

export function HomeMap() {
  const markets = useConfig().data?.markets ?? [];
  const [failed, setFailed] = useState(false);
  if (!MAP_STYLE || markets.length === 0 || failed) return null;
  return <MarketsMap styleUrl={MAP_STYLE} markets={markets} onUnavailable={() => setFailed(true)} />;
}
