"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { OfferSheet } from "@/components/agent/offer";
import { Badge, Card, ErrorLine, MoneyBar, primaryBtn, Screen, Stat } from "@/components/agent/ui";
import { AgentApiError, call, TRANSPORT, type Offer } from "@/lib/agent/api";
import { getFix } from "@/lib/agent/location";
import { usePresence } from "@/lib/agent/presence";
import { enablePush } from "@/lib/push";
import { useAgent } from "@/lib/agent/session";
import { api } from "@/lib/api/client";
import { formatNaira } from "@/lib/money";

const ACTION: Record<string, string> = {
  start_shopping: "Start shopping",
  add_item: "Add item photo",
  deliver: "Deliver",
  finish: "Finish delivery",
};

const STATUS: Record<string, string> = {
  agent_assigned: "Accepted",
  shopping: "Shopping",
  extra_approval: "Waiting for OK",
  out_for_delivery: "On the way",
  arrived: "Arrived",
  completed: "Delivered",
  settled: "Paid",
  disputed: "In review",
  refunded: "Refunded",
  cancelled: "Cancelled",
};

export function statusLabel(status: string): string {
  return STATUS[status] ?? status.replace(/_/g, " ");
}

function greeting(): string {
  const hour = Number(new Date().toLocaleString("en-NG", { hour: "numeric", hour12: false, timeZone: "Africa/Lagos" }));
  return hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

/** agent-home: online switch, today's earnings, the current order, the week, the road to the next tier. */
export function AgentHome() {
  const router = useRouter();
  const client = useQueryClient();
  const { me, setMe } = useAgent();
  const [error, setError] = useState<string | null>(null);
  const [pushAsked, setPushAsked] = useState(() => typeof Notification === "undefined" || Notification.permission !== "default");
  const home = useQuery({ queryKey: ["agent", "home"], queryFn: () => call(api.GET("/v1/agent/home")), refetchInterval: 30_000 });
  const online = home.data?.online ?? me?.online ?? false;
  const busy = Boolean(home.data?.current);
  usePresence(online || busy, setError);

  const offer = useQuery({
    queryKey: ["agent", "offer"],
    queryFn: async () => (await call(api.GET("/v1/agent/offers/current"))) ?? null,
    enabled: online && !busy,
    refetchInterval: 8_000,
  });

  const toggle = useMutation({
    mutationFn: async (next: boolean) => {
      // Going online is a tap, so the browser lets us ask for notifications here (0.21): offers
      // then reach the agent with the app closed. Never blocks going online.
      if (next && !pushAsked) void enablePush({ keyPath: "agent" }).finally(() => setPushAsked(true));
      const fix = next ? await getFix() : null;
      return call(api.POST("/v1/agent/online", { body: { online: next, fix } }));
    },
    onMutate: () => {
      setError(null);
      setRefused(null);
    },
    onSuccess: (out) => {
      if (me) setMe({ ...me, online: out.online });
      void client.invalidateQueries({ queryKey: ["agent", "home"] });
    },
    onError: (e) => setRefused(e instanceof Error ? e.message : "Couldn't change that"),
  });
  const [refused, setRefused] = useState<string | null>(null);

  const reports = useQuery({ queryKey: ["agent", "disputes"], queryFn: () => call(api.GET("/v1/agent/disputes")), refetchInterval: 60_000 });
  const h = home.data;
  const current = h?.current;
  return (
    <Screen nav>
      <header className="flex items-start justify-between gap-3">
        <div>
          <p className="text-sm text-muted">Runns agent</p>
          <h1 className="font-heading text-[26px] font-semibold leading-tight text-ink">
            {greeting()}, {h?.first_name ?? me?.first_name ?? ""}
          </h1>
          <p className="text-muted">
            {TRANSPORT[h?.vehicle ?? me?.transport_mode ?? ""] ?? ""} · Tier {h?.tier ?? me?.tier}
          </p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={online}
          disabled={toggle.isPending || busy}
          onClick={() => toggle.mutate(!online)}
          className="flex min-h-14 min-w-20 flex-col items-center justify-center gap-1 rounded-2xl border border-line-strong bg-card px-3 text-sm font-semibold aria-checked:border-primary aria-checked:bg-mint aria-checked:text-primary-dark disabled:opacity-60"
        >
          <span aria-hidden="true" className={online ? "size-3 rounded-full bg-bright" : "size-3 rounded-full bg-line-strong"} />
          {online ? "Online" : "Offline"}
        </button>
      </header>
      <ErrorLine message={error} />
      {reports.data?.map((d) => (
        <Link key={d.id} href={`/agent/disputes/${d.id}`} className="block">
          <Card className="flex flex-col gap-1 border-2 border-warning">
            <p className="font-semibold text-ink">A customer reported a problem · {d.order_code}</p>
            <p className="text-sm text-muted">
              {d.can_reply ? "Tell us what happened. Runns decides; you don't need to go back." : "Runns is looking at it."}
            </p>
          </Card>
        </Link>
      ))}
      {refused ? (
        <Card className="flex flex-col gap-2 border-2 border-critical">
          <p role="alert" className="font-semibold text-ink">You&apos;re still offline</p>
          <p className="text-sm text-muted">{refused.charAt(0).toUpperCase() + refused.slice(1)}.</p>
          <button type="button" className={primaryBtn} disabled={toggle.isPending} onClick={() => toggle.mutate(true)}>
            Try again
          </button>
        </Card>
      ) : null}

      {!pushAsked ? (
        <Card className="flex items-center gap-3">
          <Bell aria-hidden="true" className="size-6 shrink-0 text-primary" />
          <p className="flex-1 text-sm text-ink">Turn on notifications so new orders reach you even with the app closed.</p>
          <button
            type="button"
            className="min-h-11 rounded-xl bg-primary px-3 text-sm font-semibold text-white"
            onClick={() => void enablePush({ keyPath: "agent" }).finally(() => setPushAsked(true))}
          >
            Turn on
          </button>
        </Card>
      ) : null}

      <section className="rounded-[24px] bg-primary p-5 text-white">
        <p className="text-sm font-medium uppercase tracking-wide text-tint">Earned today</p>
        <p className="mt-1 font-heading text-[40px] font-semibold leading-none">{formatNaira(h?.earned_today_kobo ?? 0)}</p>
        <Link href="/agent/wallet" className="mt-4 inline-flex min-h-12 items-center rounded-2xl bg-bright px-5 font-semibold text-primary-dark">
          Open wallet
        </Link>
      </section>

      {current ? (
        <Card className="flex flex-col gap-3">
          <div className="flex items-center justify-between">
            <h2 className="font-heading text-lg font-semibold text-ink">Current order · {current.code}</h2>
            <Badge>{statusLabel(current.status)}</Badge>
          </div>
          {current.released_kobo > 0 ? <MoneyBar released={current.released_kobo} proven={current.proven_kobo} next={null} proveMore={0} dark={false} /> : null}
          <button type="button" className={primaryBtn} onClick={() => router.push(`/agent/orders/${current.order_id}`)}>
            {ACTION[current.action]}
          </button>
        </Card>
      ) : online ? (
        <Card>
          <p className="font-medium text-ink">You&apos;re online. New orders near you show here.</p>
          <p className="text-sm text-muted">Keep this app open, or turn on notifications.</p>
        </Card>
      ) : (
        <Card>
          <p className="font-medium text-ink">You&apos;re offline.</p>
          <p className="text-sm text-muted">Go online to get orders near you.</p>
        </Card>
      )}

      <div className="grid grid-cols-2 gap-3">
        <Stat label="Orders this week" value={h?.week_orders ?? 0} />
        <Stat label="Earned this week" value={formatNaira(h?.week_earned_kobo ?? 0)} />
        <Stat label="Customer rating" value={h?.rating_tenths ? (h.rating_tenths / 10).toFixed(1) : "New"} />
        <Stat label="Completed" value={h?.completed_orders ?? 0} />
      </div>

      {h?.next_tier && h.next_tier_orders ? (
        <Card>
          <div className="flex justify-between">
            <h2 className="font-heading text-lg font-semibold text-ink">Road to Tier {h.next_tier}</h2>
          </div>
          <div className="mt-2 flex justify-between text-sm text-ink">
            <span>Completed orders</span>
            <span>
              {h.completed_orders} / {h.next_tier_orders}
            </span>
          </div>
          <div className="mt-2 h-2 overflow-hidden rounded-full bg-line">
            <div className="h-full rounded-full bg-bright" style={{ width: `${Math.min(100, (h.completed_orders / h.next_tier_orders) * 100)}%` }} />
          </div>
        </Card>
      ) : null}

      {h?.recent.length ? (
        <Card>
          <div className="flex justify-between">
            <h2 className="font-heading text-lg font-semibold text-ink">Recent orders</h2>
            <Link href="/agent/orders" className="text-sm font-semibold text-primary">
              See all
            </Link>
          </div>
          <ul className="mt-2 flex flex-col gap-1">
            {h.recent.map((r) => (
              <li key={r.id}>
                <Link href={`/agent/orders/${r.id}`} className="flex min-h-11 items-center justify-between text-ink">
                  <span>{r.code}</span>
                  <span className="text-sm text-muted">{statusLabel(r.status)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      ) : null}

      {offer.data ? (
        <OfferSheet
          offer={offer.data as Offer}
          onClose={() => void client.invalidateQueries({ queryKey: ["agent", "offer"] })}
          onAccepted={(id) => {
            void client.invalidateQueries({ queryKey: ["agent"] });
            router.push(`/agent/orders/${id}`);
          }}
          onError={(e) => setError(e instanceof AgentApiError ? e.message : "That order has gone")}
        />
      ) : null}
    </Screen>
  );
}
