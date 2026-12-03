"use client";

import { useQuery } from "@tanstack/react-query";

import { FeeBands, FeeExample, NoFees } from "@/components/site/fee-tables";
import { getFees } from "@/lib/order/api";

/** Browser fallback when the server couldn't fetch the fee bands at build or revalidation. */
export function FeesLive({ part }: { part: "example" | "bands" }) {
  const fees = useQuery({ queryKey: ["fees"], queryFn: getFees, staleTime: 3_600_000 });
  if (fees.isPending) return <div className="skeleton h-40 rounded-[24px]" aria-hidden="true" />;
  if (!fees.data) return part === "bands" ? <NoFees /> : null;
  return part === "example" ? <FeeExample fees={fees.data} /> : <FeeBands fees={fees.data} />;
}
