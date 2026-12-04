"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ChevronLeft, Clock, MessageCircle, Phone, ShoppingBag, X } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { BottomSheet } from "@/components/app/bottom-sheet";
import { IconButton } from "@/components/app/icon-button";
import { Skeleton } from "@/components/app/skeleton";
import { ctaClass, ghostClass } from "@/components/app/sticky-cta";
import { WhatsAppButton } from "@/components/brand/whatsapp-button";
import { GoogleTrackingMap } from "@/components/map/google-tracking-map";
import { TrackingMap } from "@/components/map/tracking-map";
import { useMapProvider } from "@/lib/maps/provider";
import type { Tracking, TrackingItem } from "@/lib/api/types";
import { haptics } from "@/lib/app/haptics";
import { go } from "@/lib/app/transitions";
import { formatNaira } from "@/lib/money";
import { ApiError, callUrl, cancelOrder, decideApproval, getConfig, getTracking, payOrder } from "@/lib/order/api";
import { cn } from "@/lib/utils";

const STEPS = ["Paid", "Shopping", "On the way", "Delivered"];

const ITEM_STATE: Record<TrackingItem["state"], { label: string; className: string }> = {
  waiting: { label: "Waiting", className: "text-muted" },
  bought: { label: "Bought", className: "text-primary" },
  needs_ok: { label: "Needs your OK", className: "text-warning" },
  auto_approved: { label: "Bought (small price change)", className: "text-primary" },
  skipped: { label: "Skipped · money kept for your refund", className: "text-muted" },
};

export function minutesLeft(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "";
  const ms = Math.max(0, new Date(iso).getTime() - now);
  const m = Math.floor(ms / 60_000);
  const s = Math.floor((ms % 60_000) / 1000);
  return `${m}:${String(s).padStart(2, "0")}`;
}

function Progress({ done }: { done: number }) {
  return (
    <div>
      <div className="grid grid-cols-4 gap-1.5" role="img" aria-label={`${STEPS[Math.max(0, Math.min(done, 4) - 1)] ?? "Not paid yet"}: step ${done} of 4`}>
        {STEPS.map((s, i) => (
          <span key={s} className="h-1.5 overflow-hidden rounded-full bg-line-strong">
            <span className={cn("block h-full bg-primary", i < done ? "w-full" : i === done ? "w-1/2" : "w-0")} />
          </span>
        ))}
      </div>
      <div className="mt-2 grid grid-cols-4 text-sm">
        {STEPS.map((s, i) => (
          <span key={s} className={cn(i === done ? "font-semibold text-primary" : "text-muted", i === 3 && "text-right", i > 0 && i < 3 && "text-center")}>
            {s}
          </span>
        ))}
      </div>
    </div>
  );
}

function ItemsSheet({ data, onClose }: { data: Tracking; onClose: () => void }) {
  return (
    <BottomSheet modal title="Your items" onClose={onClose}>
      <h2 className="font-heading text-xl font-semibold">
        Items {data.items_bought}/{data.items_total}
      </h2>
      <ul className="flex flex-col divide-y divide-line">
        {data.items.map((item, i) => (
          <li key={`${item.name}-${i}`} className="flex min-h-12 items-center justify-between gap-3 py-2">
            <span className="text-ink">{item.name}</span>
            <span className={cn("text-sm font-medium", ITEM_STATE[item.state].className)}>{ITEM_STATE[item.state].label}</span>
          </li>
        ))}
      </ul>
    </BottomSheet>
  );
}

/** customer-tracking: the home of an order. Polls every `tracking_poll_seconds`. */
export function TrackingScreen() {
  const { token } = useParams<{ token: string }>();
  const router = useRouter();
  const client = useQueryClient();
  const config = useQuery({ queryKey: ["config"], queryFn: getConfig, staleTime: 300_000 });
  const every = (config.data?.tracking_poll_seconds ?? 10) * 1000;
  const tracking = useQuery({
    queryKey: ["tracking", token],
    queryFn: () => getTracking(token),
    refetchInterval: every,
    refetchIntervalInBackground: false,
  });
  const [itemsOpen, setItemsOpen] = useState(false);
  const maps = useMapProvider("tracking", "tracking");
  // Our own stored pin only (never Google content on the OpenStreetMap map).
  const pinLat = tracking.data?.delivery?.lat;
  const pinLng = tracking.data?.delivery?.lng;
  const pin = useMemo(() => (pinLat !== undefined && pinLng !== undefined ? { lat: pinLat, lng: pinLng } : null), [pinLat, pinLng]);
  const [message, setMessage] = useState<string | null>(null);
  const pay = useMutation({ mutationFn: () => payOrder(token), onSuccess: (r) => setMessage(r.message) });
  const cancel = useMutation({
    mutationFn: () => cancelOrder(token),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["tracking", token] }),
  });
  const decide = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: "approve" | "decline" }) => decideApproval(token, id, decision),
    onMutate: () => haptics.tap(),
    onSettled: () => void client.invalidateQueries({ queryKey: ["tracking", token] }),
  });

  if (tracking.isError) {
    const missing = tracking.error instanceof ApiError && tracking.error.status === 404;
    return (
      <main id="app-main" className="flex flex-1 flex-col items-center justify-center gap-4 p-8 text-center">
        <h1 className="font-heading text-xl font-semibold">{missing ? "We can't find that order" : "We couldn't load your order"}</h1>
        <p className="text-sm text-muted">{missing ? "This link isn't valid. Find your order with your phone number." : "Check your connection and try again."}</p>
        <Link className={ghostClass} href={missing ? "/order/find" : `/o/${token}`}>
          {missing ? "Find my order" : "Try again"}
        </Link>
      </main>
    );
  }
  const data = tracking.data;
  const approval = data?.approvals[0];
  const finding = data?.status === "funded";
  const unpaid = data?.status === "awaiting_payment";
  return (
    <div className="relative flex min-h-dvh flex-1 flex-col">
      {maps.provider === "google" ? (
        <GoogleTrackingMap pin={pin} agent={data?.agent_position ?? null} initials={data?.agent?.initials} onFail={maps.fail} />
      ) : (
        <TrackingMap pin={pin} agent={data?.agent_position ?? null} initials={data?.agent?.initials} finding={Boolean(finding)} />
      )}
      <header className="safe-top relative z-20 flex flex-col gap-3 px-4 pt-2.5">
        <div className="flex items-center gap-2">
          <IconButton label="New order" onClick={() => go(router, "/order", "back")}>
            <ChevronLeft aria-hidden="true" className="size-6" />
          </IconButton>
          <span className="flex flex-1 justify-center">
            {data ? (
              <span role="status" className="inline-flex min-h-11 items-center gap-2 rounded-full bg-primary px-4 text-[15px] font-semibold text-white">
                <span aria-hidden="true" className={cn("size-2.5 rounded-full", data.live ? "bg-bright" : "bg-white/60")} />
                {data.live ? `Live · ${data.label}` : data.label}
              </span>
            ) : (
              <Skeleton className="h-11 w-48 rounded-full" />
            )}
          </span>
          <WhatsAppButton size={26} />
        </div>
        {approval ? (
          <div className="flex items-center gap-3 rounded-[20px] bg-card p-3 shadow-lg" role="alert">
            <span className="flex-1">
              <strong className="block text-ink">
                {approval.item ?? "An item"} is {formatNaira(Math.abs(approval.delta_kobo))} {approval.delta_kobo >= 0 ? "over" : "under"}
              </strong>
              <span className="text-sm text-muted">Approve or skip in {minutesLeft(approval.expires_at)}</span>
            </span>
            <Link href={`/o/${token}/chat`} className="flex min-h-11 items-center rounded-2xl bg-primary px-4 font-semibold text-white">
              Review
            </Link>
          </div>
        ) : null}
      </header>
      <span className="flex-1" />
      <BottomSheet title="Your order" className="relative">
        <main id="app-main" className="flex flex-col gap-4">
          {!data ? (
            <>
              <Skeleton className="h-16" />
              <Skeleton className="h-10" />
            </>
          ) : (
            <>
              <div className="flex items-center gap-3">
                <span aria-hidden="true" className="flex size-14 shrink-0 items-center justify-center rounded-full bg-avatar font-heading text-lg font-semibold text-avatar-ink">
                  {data.agent?.initials ?? <Clock className="size-6" />}
                </span>
                <div className="min-w-0 flex-1">
                  <h1 className="font-heading text-lg font-semibold text-ink">
                    {data.agent ? `${data.agent.first_name} is ${data.status === "out_for_delivery" ? "on the way" : "shopping"}` : unpaid ? "Payment not live yet" : finding ? "Finding your agent" : data.label}
                  </h1>
                  <p className="text-sm text-muted">
                    {data.items_bought} of {data.items_total} items bought{data.vehicle ? ` · ${data.vehicle}` : ""} · {data.code}
                  </p>
                  {data.agent && data.street ? (
                    <p className="text-sm font-medium text-primary">
                      {data.agent.first_name} is on {data.street}
                    </p>
                  ) : null}
                </div>
                {data.eta_minutes ? (
                  <div className="text-right">
                    <p className="font-heading text-2xl font-semibold text-ink">~{data.eta_minutes} min</p>
                    <p className="text-sm text-muted">to your gate</p>
                  </div>
                ) : null}
              </div>
              {data.delivery?.landmark ? (
                <p className="rounded-2xl bg-ground px-4 py-2.5 text-sm text-ink">
                  <strong className="block">{data.delivery.landmark}</strong>
                  {data.delivery.address_text ? <span className="text-muted">{data.delivery.address_text}</span> : null}
                </p>
              ) : null}
              <Progress done={data.steps_done} />
              {unpaid ? (
                <div className="flex flex-col gap-2 rounded-2xl bg-warning-bg p-3 text-sm text-warning">
                  <p>{message ?? "Payment is not live yet. We'll message you when it is."}</p>
                  <button type="button" className={ctaClass} onClick={() => pay.mutate()} disabled={pay.isPending}>
                    Pay {formatNaira(data.total_kobo)}
                  </button>
                </div>
              ) : null}
              <div className="grid grid-cols-3 gap-2">
                <Link
                  href={`/o/${token}/chat`}
                  className="relative flex min-h-[72px] flex-col items-center justify-center gap-1 rounded-[20px] border border-line-strong bg-card font-semibold text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                  aria-label={data.unread ? `Chat, ${data.unread} unread` : "Chat"}
                >
                  <MessageCircle aria-hidden="true" className="size-6" />
                  Chat
                  {data.unread ? (
                    <span aria-hidden="true" className="absolute top-2 right-6 flex size-6 items-center justify-center rounded-full bg-bright text-xs font-bold text-ink">
                      {data.unread}
                    </span>
                  ) : null}
                </Link>
                {data.can_call ? (
                  <a
                    href={callUrl(token)}
                    className="flex min-h-[72px] flex-col items-center justify-center gap-1 rounded-[20px] border border-line-strong bg-card font-semibold text-ink"
                    onClick={() => haptics.tap()}
                  >
                    <Phone aria-hidden="true" className="size-6" />
                    Call agent
                  </a>
                ) : (
                  <button
                    type="button"
                    disabled
                    aria-describedby="call-note"
                    className="flex min-h-[72px] flex-col items-center justify-center gap-1 rounded-[20px] border border-line bg-card font-semibold text-muted"
                  >
                    <Phone aria-hidden="true" className="size-6" />
                    Call agent
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setItemsOpen(true)}
                  className="flex min-h-[72px] flex-col items-center justify-center gap-1 rounded-[20px] border border-line-strong bg-card font-semibold text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                >
                  <ShoppingBag aria-hidden="true" className="size-6" />
                  Items {data.items_bought}/{data.items_total}
                </button>
              </div>
              {!data.can_call ? (
                <p id="call-note" className="-mt-2 text-xs text-muted">
                  Calling opens when your agent starts shopping.
                </p>
              ) : null}
              <div className="flex items-center justify-between rounded-2xl bg-ground px-4 py-3 text-[15px]">
                <span className="text-ink">
                  Held safe {formatNaira(data.held_kobo ?? 0)} · released {formatNaira(data.released_kobo)}
                </span>
                <span className="text-sm text-muted">PIN at delivery</span>
              </div>
              {approval ? (
                <div className="flex gap-2">
                  <button type="button" className={cn(ctaClass, "min-h-12")} onClick={() => decide.mutate({ id: approval.id, decision: "approve" })}>
                    <Check aria-hidden="true" className="size-5" /> Approve +{formatNaira(approval.delta_kobo)}
                  </button>
                  <button type="button" className={cn(ghostClass, "flex-1")} onClick={() => decide.mutate({ id: approval.id, decision: "decline" })}>
                    <X aria-hidden="true" className="size-5" /> Skip
                  </button>
                </div>
              ) : null}
              {unpaid ? (
                <button type="button" className="min-h-11 text-sm font-semibold text-critical underline" onClick={() => cancel.mutate()} disabled={cancel.isPending}>
                  Cancel this order
                </button>
              ) : null}
              {data.is_sample ? <p className="text-xs text-muted">Sample prices and agents until launch.</p> : null}
            </>
          )}
        </main>
      </BottomSheet>
      {itemsOpen && data ? <ItemsSheet data={data} onClose={() => setItemsOpen(false)} /> : null}
    </div>
  );
}
