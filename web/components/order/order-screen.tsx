"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useState } from "react";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { CostCard, HELD_SAFE, Notice, SampleTag, Section, selectedOption } from "@/components/order/parts";
import { DeliveryPin, LiveMap } from "@/components/order/phase4";
import { Button } from "@/components/ui/button";
import type { Order } from "@/lib/api/types";
import { formatNaira, formatQuantity } from "@/lib/money";
import { ApiError, cancelOrder, getConfig, getOrder, payOrder } from "@/lib/order/api";

export const POLL_MS = 10_000;

const HEADLINE: Record<string, string> = {
  quoted: "Your quote is ready",
  awaiting_payment: "Waiting for payment",
  expired: "This order expired",
  cancelled: "This order is cancelled",
  funded: "Paid. Finding your agent",
  agent_assigned: "Your agent is on the way to the market",
  shopping: "Your agent is shopping",
  extra_approval: "Your agent needs your OK",
  out_for_delivery: "On the way to you",
  arrived: "Your rider has arrived",
  completed: "Delivered",
  settled: "Delivered",
};

const STEPS: Array<{ label: string; reached: string[] }> = [
  { label: "Order placed", reached: ["awaiting_payment", "funded", "agent_assigned", "shopping", "extra_approval", "out_for_delivery", "arrived", "completed", "settled"] },
  { label: "Paid", reached: ["funded", "agent_assigned", "shopping", "extra_approval", "out_for_delivery", "arrived", "completed", "settled"] },
  { label: "Agent accepted", reached: ["agent_assigned", "shopping", "extra_approval", "out_for_delivery", "arrived", "completed", "settled"] },
  { label: "Shopping", reached: ["shopping", "extra_approval", "out_for_delivery", "arrived", "completed", "settled"] },
  { label: "On the way", reached: ["out_for_delivery", "arrived", "completed", "settled"] },
  { label: "Delivered", reached: ["completed", "settled"] },
];

export function OrderScreen() {
  const { token } = useParams<{ token: string }>();
  const client = useQueryClient();
  const config = useQuery({ queryKey: ["config"], queryFn: getConfig });
  const order = useQuery({
    queryKey: ["order", "token", token],
    queryFn: () => getOrder(token),
    refetchInterval: POLL_MS,
    retry: false,
  });
  const search = useSearchParams();
  const [confirmCancel, setConfirmCancel] = useState(false);
  const pay = useMutation({ mutationFn: () => payOrder(token) });
  const paymentNote =
    pay.data?.message ??
    (search.get("payment") === "not_live" ? "Payment is not live yet. We'll message you when it is." : null);
  const cancel = useMutation({
    mutationFn: () => cancelOrder(token),
    onSuccess: (o: Order) => {
      client.setQueryData(["order", "token", token], o);
      setConfirmCancel(false);
    },
  });

  if (order.error instanceof ApiError && order.error.status === 404) {
    return (
      <>
        <h1 className="mb-2 text-2xl font-semibold text-ink">Order not found</h1>
        <p className="text-sm text-muted">
          This link isn&apos;t valid. <Link href="/order/find" className="text-primary underline">Find my order</Link> with your phone number.
        </p>
      </>
    );
  }
  const data = order.data;
  if (!data) return <RunnsLoader size={28} />;
  const option = selectedOption(data);
  const features = config.data?.features ?? {};
  const cancellable = data.status === "awaiting_payment" || data.status === "quoted";

  return (
    <>
      <p className="text-sm text-muted">
        Order {data.code}
        {data.is_sample ? <SampleTag /> : null}
      </p>
      <h1 className="mb-1 text-2xl font-semibold text-ink">{HEADLINE[data.status] ?? data.status}</h1>
      <p className="mb-5 text-xs text-muted">Updates by itself every 10 seconds.</p>

      <div aria-live="polite" className="mb-5 space-y-3">
        {paymentNote ? <Notice>{paymentNote}</Notice> : null}
        {data.status === "awaiting_payment" && data.payment_expires_at ? (
          <p className="text-sm text-muted">
            Pay by{" "}
            {new Date(data.payment_expires_at).toLocaleTimeString("en-NG", { hour: "numeric", minute: "2-digit", timeZone: "Africa/Lagos" })}{" "}
            to keep this order.
          </p>
        ) : null}
      </div>

      {data.status === "awaiting_payment" ? (
        <Button className="mb-6 h-11 w-full" disabled={pay.isPending} onClick={() => pay.mutate()}>
          Pay {formatNaira(data.total_kobo)}
        </Button>
      ) : null}

      {features.order_live_map && (data.status === "out_for_delivery" || data.status === "arrived") ? (
        <div className="mb-6">
          <LiveMap />
        </div>
      ) : null}

      <Section title="Your list">
        <ul className="divide-y divide-line rounded-card border border-line bg-card text-sm">
          {data.items.map((item, i) => (
            <li key={`${item.name}-${i}`} className="flex justify-between gap-3 px-4 py-3">
              <span className="text-ink">
                {item.name}
                {item.kind === "B" ? (
                  <span className="text-muted">
                    {" "}
                    · {formatQuantity(item.quantity_milli)} {item.unit}
                  </span>
                ) : null}
              </span>
              <span className="text-right text-ink tabular-nums">
                {item.kind === "A" ? `up to ${formatNaira(item.cap_kobo)}` : item.kind === "B" ? `about ${formatNaira(item.est_kobo)}` : "not priced"}
              </span>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Cost">
        <CostCard order={data} option={option} />
        <p className="mt-3 text-sm text-ink">{HELD_SAFE}</p>
      </Section>

      <Section title="Progress">
        <ol className="space-y-2 text-sm">
          {STEPS.map((step) => {
            const done = step.reached.includes(data.status);
            return (
              <li key={step.label} className="flex items-center gap-3">
                <span aria-hidden="true" className={done ? "size-3 rounded-full bg-primary" : "size-3 rounded-full border border-line bg-card"} />
                <span className={done ? "text-ink" : "text-muted"}>{step.label}</span>
                <span className="sr-only">{done ? "done" : "not yet"}</span>
              </li>
            );
          })}
        </ol>
      </Section>

      {features.order_live_purchases && (data.status === "out_for_delivery" || data.status === "arrived") ? (
        <div className="mb-6">
          <DeliveryPin pin={null} />
        </div>
      ) : null}

      {cancellable ? (
        <Section>
          {confirmCancel ? (
            <div className="space-y-2 rounded-card border border-critical bg-critical-bg p-4">
              <p className="text-sm text-critical">Cancel order {data.code}? This can&apos;t be undone.</p>
              <div className="flex gap-2">
                <Button variant="outline" className="h-11 flex-1" onClick={() => cancel.mutate()} disabled={cancel.isPending}>
                  Yes, cancel it
                </Button>
                <Button variant="ghost" className="h-11 flex-1" onClick={() => setConfirmCancel(false)}>
                  Keep my order
                </Button>
              </div>
            </div>
          ) : (
            <Button variant="ghost" className="h-11 w-full text-critical" onClick={() => setConfirmCancel(true)}>
              Cancel order
            </Button>
          )}
          {cancel.isError ? <Notice tone="critical">{cancel.error.message}</Notice> : null}
        </Section>
      ) : null}

      <p className="text-xs text-muted">
        Keep this page&apos;s link to come back to your order. Lost it?{" "}
        <Link href="/order/find" className="underline">
          Find my order
        </Link>{" "}
        with your phone number.
      </p>
    </>
  );
}
