"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import type { Order } from "@/lib/api/types";
import { ApiError, getCurrentOrder } from "@/lib/order/api";

/** The order held by the draft cookie; sends the customer back to the start if there is none. */
export function useCurrentOrder() {
  const router = useRouter();
  const client = useQueryClient();
  const query = useQuery({ queryKey: ["order", "current"], queryFn: getCurrentOrder, retry: false });
  useEffect(() => {
    if (query.error instanceof ApiError && query.error.status === 404) router.replace("/order");
  }, [query.error, router]);
  const set = (order: Order) => client.setQueryData(["order", "current"], order);
  return { ...query, set };
}
