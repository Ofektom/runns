"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Check, ChevronLeft, Clock, MessageCircle, Phone, ShoppingBag, X } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { BottomSheet } from "@/components/app/bottom-sheet";
import { IconButton } from "@/components/app/icon-button";
import { PayPanel } from "@/components/app/pay-panel";
import { RefundCards } from "@/components/app/refund-cards";
import { Skeleton } from "@/components/app/skeleton";
import { ctaClass, ghostClass } from "@/components/app/sticky-cta";
import { WhatsAppButton } from "@/components/brand/whatsapp-button";
import { GoogleTrackingMap } from "@/components/map/google-tracking-map";
import { TrackingMap } from "@/components/map/tracking-map";
import { useMapProvider } from "@/lib/maps/provider";
import type { Tracking, TrackingItem } from "@/lib/api/types";
import { haptics } from "@/lib/app/haptics";
import { go } from "@/lib/app/transitions";
import { formatNaira, formatQuantity } from "@/lib/money";
import { enablePush } from "@/lib/push";
import { ApiError, callUrl, cancelOrder, decideApproval, getCancelPreview, getConfig, getCurrentReport, getTracking } from "@/lib/order/api";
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
            {item.paid_kobo !== null && item.paid_kobo !== undefined ? (
              // Delivered: what the agent recorded (4B 0.20).
              <span className="text-sm font-medium text-ink">
                {item.paid_quantity_milli ? `${formatQuantity(item.paid_quantity_milli)}${item.unit ? ` ${item.unit}` : ""} · ` : ""}
                {formatNaira(item.paid_kobo)}
              </span>
            ) : (
              <span className={cn("text-sm font-medium", ITEM_STATE[item.state].className)}>{ITEM_STATE[item.state].label}</span>
            )}
          </li>
        ))}
      </ul>
    </BottomSheet>
  );
}

/** Cancel, with what comes back (and any fee kept) shown before the customer confirms. */
function CancelSheet({ token, onClose }: { token: string; onClose: () => void }) {
  const client = useQueryClient();
  const preview = useQuery({ queryKey: ["cancel-preview", token], queryFn: () => getCancelPreview(token), staleTime: 0 });
  const cancel = useMutation({
    mutationFn: () => cancelOrder(token),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["tracking", token] });
      onClose();
    },
  });
  const p = preview.data;
  return (
    <BottomSheet modal title="Cancel this order" onClose={onClose}>
      <h2 className="font-heading text-xl font-semibold">Cancel this order?</h2>
      {!p ? (
        <Skeleton className="h-12" />
      ) : p.kind === "help" || p.kind === "none" ? (
        <p className="text-ink">Your agent has started shopping, so this order can&apos;t be cancelled here. Chat with us and we&apos;ll help.</p>
      ) : p.kind === "fee" ? (
        <p className="text-ink">
          An agent has already accepted. We keep {formatNaira(p.fee_kobo)} for the payment fee and refund {formatNaira(p.refund_kobo)} to you.
        </p>
      ) : p.kind === "free" ? (
        <p className="text-ink">We refund all {formatNaira(p.refund_kobo)} to you.</p>
      ) : (
        <p className="text-ink">You haven&apos;t paid, so nothing is charged.</p>
      )}
      {cancel.isError ? (
        <p role="alert" className="text-sm text-critical">
          {cancel.error.message}
        </p>
      ) : null}
      <div className="flex gap-2">
        <button type="button" className={cn(ghostClass, "flex-1")} onClick={onClose}>
          Keep order
        </button>
        {p && p.kind !== "help" && p.kind !== "none" ? (
          <button type="button" className={cn(ghostClass, "flex-1 border-critical text-critical")} disabled={cancel.isPending} onClick={() => cancel.mutate()}>
            Cancel order
          </button>
        ) : null}
      </div>
    </BottomSheet>
  );
}

const REPORT_STATUS: Record<string, string> = {
  open: "We're looking at it",
  upheld: "Refund approved",
  partial: "Part refund approved",
  rejected: "No refund this time",
};

/** The problem report on this order and what was decided (4B §3.9). */
function ReportCard({ token }: { token: string }) {
  const report = useQuery({ queryKey: ["report", token], queryFn: () => getCurrentReport(token), refetchInterval: 30_000 });
  const r = report.data;
  if (!r) return null;
  return (
    <div className="flex flex-col gap-1 rounded-2xl bg-ground px-4 py-3 text-[15px]" role="status">
      <strong className="text-ink">
        Problem reported · {REPORT_STATUS[r.status] ?? r.status}
      </strong>
      <span className="text-sm text-muted">
        {r.items.map((i) => i.name).join(", ")} · up to {formatNaira(r.claimed_kobo)}
      </span>
      {r.refund_kobo ? (
        <span className="text-ink">
          {r.refund_to === "credit" ? `${formatNaira(r.refund_kobo)} is in your Runns credit.` : `${formatNaira(r.refund_kobo)} is on its way back to you.`}
        </span>
      ) : null}
      {r.note_to_customer ? <span className="text-ink">{r.note_to_customer}</span> : null}
    </div>
  );
}

/** Ask once for notifications on this phone; the API falls back to SMS when push fails. */
function PushOptIn({ token }: { token: string }) {
  const [state, setState] = useState<"ask" | "done" | "failed">(() =>
    typeof Notification === "undefined" || Notification.permission !== "default" ? "done" : "ask",
  );
  if (state === "done") return null;
  return (
    <div className="flex items-center gap-3 rounded-2xl bg-ground px-4 py-2.5">
      <Bell aria-hidden="true" className="size-5 shrink-0 text-primary" />
      <span className="flex-1 text-sm text-ink">{state === "failed" ? "We'll text you instead." : "Get updates on this phone"}</span>
      {state === "ask" ? (
        <button
          type="button"
          className="min-h-11 rounded-xl px-3 text-sm font-semibold text-primary"
          onClick={() => void enablePush({ keyPath: "order", token }).then((ok) => setState(ok ? "done" : "failed"))}
        >
          Turn on
        </button>
      ) : null}
    </div>
  );
}

type TrackingData = NonNullable<Awaited<ReturnType<typeof getTracking>>>;

/** The card's headline follows the order's stage (4B 0.18, 0.19). */
export function headline(
  data: Pick<TrackingData, "status" | "label" | "agent"> & { start_by?: string | null },
  { unpaid, finding }: { unpaid: boolean; finding: boolean },
): string {
  const name = data.agent?.first_name;
  if (data.status === "completed" || data.status === "settled") return name ? `${name} delivered your order` : "Delivered";
  if (unpaid) return data.label;
  if (finding) return "Finding your agent";
  if (!name) return data.label;
  if (data.status === "arrived") return `${name} has arrived`;
  if (data.status === "out_for_delivery") return `${name} is on the way`;
  if (data.status === "shopping" && data.start_by) return "Your items are bought";
  if (data.status === "shopping" || data.status === "extra_approval") return `${name} is shopping`;
  return data.label;
}

function lagosTime(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-NG", { timeZone: "Africa/Lagos", hour: "2-digit", minute: "2-digit" });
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
  const [cancelling, setCancelling] = useState(false);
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
          {missing ? "Your orders" : "Try again"}
        </Link>
      </main>
    );
  }
  const data = tracking.data;
  const approval = data?.approvals[0];
  const finding = data?.status === "funded";
  const unpaid = data?.status === "awaiting_payment";
  const done = data?.status === "completed" || data?.status === "settled";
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
                    {headline(data, { unpaid, finding })}
                  </h1>
                  {data.start_by && data.status === "shopping" ? (
                    <p className="font-semibold text-ink">
                      {data.agent?.first_name ?? "Your agent"} starts the delivery by {lagosTime(data.start_by)}
                    </p>
                  ) : null}
                  <p className="text-sm text-muted">
                    {data.items_bought} of {data.items_total} items bought{data.vehicle ? ` · ${data.vehicle}` : ""} · {data.code}
                  </p>
                  {data.shopped_by ? <p className="text-sm text-muted">Shopped by {data.shopped_by}</p> : null}
                  {data.agent && data.street ? (
                    <p className="text-sm font-medium text-primary">
                      {data.agent.first_name} is on {data.street}
                    </p>
                  ) : null}
                </div>
                {data.eta_minutes ? (
                  <div className="text-right">
                    <p className="font-heading text-2xl font-semibold text-ink">~{data.eta_minutes} min</p>
                    <p className="text-sm text-muted">to you</p>
                  </div>
                ) : null}
              </div>
              {data.delivery?.landmark ? (
                <p className="rounded-2xl bg-ground px-4 py-2.5 text-sm text-ink">
                  <strong className="block">{data.delivery.landmark}</strong>
                  {data.delivery.address_text ? <span className="text-muted">{data.delivery.address_text}</span> : null}
                </p>
              ) : null}
              {data.delivery_pin ? (
                <div className="rounded-[20px] border-2 border-primary bg-mint p-4" role="status">
                  <p className="font-semibold text-ink">{data.agent?.first_name ?? "Your agent"} has arrived</p>
                  <p className="text-sm text-muted">Check your items first. When you&apos;re happy, give them this PIN:</p>
                  <p className="mt-2 font-heading text-[40px] font-semibold tracking-[0.3em] text-primary-dark" aria-label={`Delivery PIN ${data.delivery_pin.split("").join(" ")}`}>
                    {data.delivery_pin}
                  </p>
                  <p className="text-sm text-ink">Once you give the PIN, the items are yours. Runns can&apos;t refund a problem found later.</p>
                  {data.can_report ? (
                    <Link href={`/o/${token}/report`} className={cn(ghostClass, "mt-3 w-full")}>
                      Something wrong? Report it now
                    </Link>
                  ) : null}
                </div>
              ) : null}
              <Progress done={data.steps_done} />
              {unpaid ? <PayPanel token={token} totalKobo={data.total_kobo} /> : null}
              {finding ? <p className="rounded-2xl bg-tint px-4 py-2.5 text-sm text-primary-dark">Your money is held safe until you confirm delivery.</p> : null}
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
                    {data.shopped_by ? "Call rider" : "Call agent"}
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
              {!data.can_call && !done ? (
                <p id="call-note" className="-mt-2 text-xs text-muted">
                  Calling opens when your agent starts shopping.
                </p>
              ) : null}
              {done ? (
                <p className="rounded-2xl bg-mint px-4 py-3 text-[15px] font-semibold text-ink" role="status">
                  Delivered{data.delivered_at ? ` at ${lagosTime(data.delivered_at)}` : ""}. Thank you for using Runns.
                </p>
              ) : (
                <div className="flex items-center justify-between rounded-2xl bg-ground px-4 py-3 text-[15px]">
                  <span className="text-ink">
                    Held safe {formatNaira(data.held_kobo ?? 0)} · released {formatNaira(data.released_kobo)}
                  </span>
                  <span className="text-sm text-muted">PIN at delivery</span>
                </div>
              )}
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
              {data.live || finding ? <PushOptIn token={token} /> : null}
              {data.can_cancel ? (
                <button type="button" className="min-h-11 text-sm font-semibold text-critical underline" onClick={() => setCancelling(true)}>
                  Cancel this order
                </button>
              ) : null}
              {data.has_report ? <ReportCard token={token} /> : null}
              <RefundCards token={token} />
              {data.is_sample ? <p className="text-xs text-muted">Sample prices until launch.</p> : null}
            </>
          )}
        </main>
      </BottomSheet>
      {itemsOpen && data ? <ItemsSheet data={data} onClose={() => setItemsOpen(false)} /> : null}
      {cancelling ? <CancelSheet token={token} onClose={() => setCancelling(false)} /> : null}
    </div>
  );
}
