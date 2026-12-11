"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { statusLabel } from "@/components/agent/home";
import { Badge, Card, ErrorLine, ghostBtn, primaryBtn, Screen } from "@/components/agent/ui";
import { call, TRANSPORT } from "@/lib/agent/api";
import { enablePush } from "@/lib/push";
import { useAgent } from "@/lib/agent/session";
import { api } from "@/lib/api/client";
import { formatNaira } from "@/lib/money";
import { cn } from "@/lib/utils";

function when(iso: string): string {
  return new Date(iso).toLocaleString("en-NG", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: "Africa/Lagos" });
}

const KIND: Record<string, string> = {
  agent_fees: "Fees for an order",
  tranche: "Money for goods",
  float_netting: "Goods money settled",
  payout: "Paid to your bank",
  withdrawal: "Withdrawal",
  message_charges: "WhatsApp messages",
  reserve: "Held for disputes",
};

/** agent-wallet: what you can withdraw, money for goods you're holding, payouts and history. */
export function AgentWallet() {
  const client = useQueryClient();
  const [tab, setTab] = useState<"wallet" | "float">("wallet");
  const [confirm, setConfirm] = useState(false);
  const wallet = useQuery({ queryKey: ["agent", "wallet"], queryFn: () => call(api.GET("/v1/agent/wallet")) });
  const txns = useQuery({
    queryKey: ["agent", "txns", tab],
    queryFn: () => call(api.GET("/v1/agent/wallet/transactions", { params: { query: { account: tab } } })),
  });
  const preview = useQuery({
    queryKey: ["agent", "withdraw-preview"],
    queryFn: () => call(api.POST("/v1/agent/withdrawals", { params: { query: { preview: true } } })),
    enabled: confirm,
  });
  const withdraw = useMutation({
    mutationFn: () => call(api.POST("/v1/agent/withdrawals", { params: { query: { preview: false } } })),
    onSuccess: () => {
      setConfirm(false);
      void client.invalidateQueries({ queryKey: ["agent"] });
    },
  });
  const w = wallet.data;
  return (
    <Screen nav>
      <h1 className="font-heading text-[26px] font-semibold text-ink">Wallet</h1>
      <section className="rounded-[24px] bg-primary p-5 text-white">
        <p className="text-sm font-medium uppercase tracking-wide text-tint">You can withdraw</p>
        <p className="mt-1 font-heading text-[40px] font-semibold leading-none">{formatNaira(w?.available_kobo ?? 0)}</p>
        <p className="mt-2 text-sm text-white/85">
          Paid automatically at {w?.payout_time ?? "--:--"} to {w?.bank_name ?? "your bank"}
          {w?.account_last4 ? ` •••• ${w.account_last4}` : ""}
        </p>
        <button
          type="button"
          className="mt-4 inline-flex min-h-12 items-center rounded-2xl bg-bright px-5 font-semibold text-primary-dark disabled:opacity-60"
          disabled={!w?.available_kobo}
          onClick={() => setConfirm(true)}
        >
          Withdraw now
        </button>
      </section>
      {confirm ? (
        <Card className="flex flex-col gap-2">
          <h2 className="font-semibold text-ink">Withdraw now</h2>
          {preview.data ? (
            <dl className="grid grid-cols-[1fr_auto] gap-1 text-sm">
              <dt className="text-muted">In your wallet</dt>
              <dd className="text-right text-ink">{formatNaira(preview.data.gross_kobo)}</dd>
              {preview.data.reserve_kobo ? (
                <>
                  <dt className="text-muted">Held for disputes</dt>
                  <dd className="text-right text-ink">−{formatNaira(preview.data.reserve_kobo)}</dd>
                </>
              ) : null}
              <dt className="text-muted">Transfer fee</dt>
              <dd className="text-right text-ink">−{formatNaira(preview.data.fee_kobo)}</dd>
              <dt className="font-semibold text-ink">You get</dt>
              <dd className="text-right font-semibold text-ink">{formatNaira(preview.data.net_kobo)}</dd>
            </dl>
          ) : (
            <p className="text-sm text-muted">Working out the fee…</p>
          )}
          <p className="text-sm text-muted">The evening payout has no fee. Withdrawing now costs the transfer fee.</p>
          <ErrorLine message={withdraw.error?.message} />
          <div className="grid grid-cols-2 gap-2">
            <button type="button" className={ghostBtn} onClick={() => setConfirm(false)}>
              Not now
            </button>
            <button type="button" className={primaryBtn} disabled={!preview.data?.net_kobo || withdraw.isPending} onClick={() => withdraw.mutate()}>
              Withdraw
            </button>
          </div>
        </Card>
      ) : null}
      {withdraw.data ? <p className="rounded-xl bg-mint px-3 py-2 text-sm text-ink">{formatNaira(withdraw.data.net_kobo)} is on its way to your bank.</p> : null}
      <Card>
        <p className="text-sm text-muted">Money for goods you&apos;re holding</p>
        <p className="font-heading text-2xl font-semibold text-ink">{formatNaira(w?.goods_money_kobo ?? 0)}</p>
        <p className="text-sm text-muted">Released for shopping. It isn&apos;t yours to withdraw; item photos prove how it was spent.</p>
      </Card>
      {w?.owed_kobo ? (
        <Card>
          <p className="text-sm text-muted">You owe Runns</p>
          <p className="font-heading text-2xl font-semibold text-ink">{formatNaira(w.owed_kobo)}</p>
          <p className="text-sm text-muted">
            A refund for a problem found to be your mistake. {w.owed_share_bp / 100}% of what you earn on each new order goes to it until it&apos;s paid. Your
            wallet isn&apos;t touched.
          </p>
        </Card>
      ) : null}
      <div className="flex gap-2" role="tablist" aria-label="History">
        {(
          [
            ["wallet", "Earnings"],
            ["float", "Money for goods"],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            onClick={() => setTab(key)}
            className="min-h-11 flex-1 rounded-2xl border border-line-strong text-sm font-semibold aria-selected:border-primary aria-selected:bg-mint"
          >
            {label}
          </button>
        ))}
      </div>
      <Card className="p-0">
        <ul className="divide-y divide-line">
          {txns.data?.items.length ? (
            txns.data.items.map((t) => (
              <li key={t.id} className="flex items-center justify-between gap-3 px-4 py-3">
                <span>
                  <span className="block text-ink">{KIND[t.kind] ?? t.memo ?? t.kind.replace(/_/g, " ")}</span>
                  <span className="text-sm text-muted">{when(t.at)}</span>
                </span>
                <span className={cn("font-semibold", t.amount_kobo >= 0 ? "text-primary" : "text-ink")}>
                  {t.amount_kobo >= 0 ? "+" : ""}
                  {formatNaira(t.amount_kobo)}
                </span>
              </li>
            ))
          ) : (
            <li className="px-4 py-6 text-center text-sm text-muted">{txns.isLoading ? "Loading…" : "Nothing yet."}</li>
          )}
        </ul>
      </Card>
      {w?.payouts.length ? (
        <Card>
          <h2 className="font-semibold text-ink">Payouts</h2>
          <ul className="mt-2 flex flex-col gap-2">
            {w.payouts.map((p) => (
              <li key={p.id} className="flex justify-between text-sm">
                <span className="flex flex-col text-ink">
                  <span>
                    {when(p.at)} {p.instant ? "· withdrawal" : ""}
                  </span>
                  {p.messages_kobo ? (
                    <span className="text-xs text-muted">WhatsApp messages −{formatNaira(p.messages_kobo)}</span>
                  ) : null}
                </span>
                <span className="flex items-center gap-2">
                  <span className="font-semibold text-ink">{formatNaira(p.net_kobo)}</span>
                  <Badge tone={p.status === "paid" ? "mint" : p.status === "failed" ? "red" : "grey"}>{p.status}</Badge>
                </span>
              </li>
            ))}
          </ul>
        </Card>
      ) : null}
    </Screen>
  );
}

/** agent-runs: past and current orders. */
export function AgentOrders() {
  const history = useQuery({ queryKey: ["agent", "orders"], queryFn: () => call(api.GET("/v1/agent/orders")) });
  return (
    <Screen nav>
      <h1 className="font-heading text-[26px] font-semibold text-ink">Orders</h1>
      <Card className="p-0">
        <ul className="divide-y divide-line">
          {history.data?.items.length ? (
            history.data.items.map((o) => (
              <li key={o.id}>
                <Link href={`/agent/orders/${o.id}`} className="flex min-h-14 items-center justify-between px-4 py-3">
                  <span>
                    <span className="block font-semibold text-ink">{o.code}</span>
                    <span className="text-sm text-muted">{o.completed_at ? when(o.completed_at) : statusLabel(o.status)}</span>
                  </span>
                  <span className="font-semibold text-ink">{o.earned_kobo !== null ? `+${formatNaira(o.earned_kobo)}` : ""}</span>
                </Link>
              </li>
            ))
          ) : (
            <li className="px-4 py-6 text-center text-sm text-muted">{history.isLoading ? "Loading…" : "Your orders show here."}</li>
          )}
        </ul>
      </Card>
    </Screen>
  );
}

/** agent-profile: details on file, job alerts, transport change, sign out. */
export function AgentProfile() {
  const client = useQueryClient();
  const { signOut } = useAgent();
  const [pushState, setPushState] = useState<string | null>(null);
  const profile = useQuery({ queryKey: ["agent", "profile"], queryFn: () => call(api.GET("/v1/agent/profile")) });
  const patch = useMutation({
    mutationFn: (body: {
      job_alerts?: "push" | "push_sms";
      transport_mode?: "walker" | "bicycle" | "motorbike";
      channel?: "pwa" | "whatsapp";
    }) =>
      call(api.PATCH("/v1/agent/profile", { body })),
    onSuccess: (p) => client.setQueryData(["agent", "profile"], p),
  });
  const p = profile.data;
  return (
    <Screen nav>
      <h1 className="font-heading text-[26px] font-semibold text-ink">
        {p?.first_name} {p?.last_name}
      </h1>
      <Card>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
          <dt className="text-muted">Phone</dt>
          <dd className="text-right text-ink">•••• {p?.phone_last4}</dd>
          <dt className="text-muted">Tier</dt>
          <dd className="text-right text-ink">{p?.tier}</dd>
          <dt className="text-muted">NIN</dt>
          <dd className="text-right text-ink">{p?.nin_verified ? "Checked" : "Not checked"}</dd>
          <dt className="text-muted">Bank</dt>
          <dd className="text-right text-ink">
            {p?.bank_name} •••• {p?.account_last4}
          </dd>
          <dt className="text-muted">Guarantor</dt>
          <dd className="text-right text-ink">{p?.guarantor_confirmed ? "Confirmed" : "Not confirmed"}</dd>
        </dl>
      </Card>
      <Card className="flex flex-col gap-2">
        <h2 className="font-semibold text-ink">How you move</h2>
        <div role="radiogroup" aria-label="How you move" className="grid grid-cols-3 gap-2">
          {Object.entries(TRANSPORT).map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="radio"
              aria-checked={(p?.transport_change_pending ?? p?.transport_mode) === key}
              disabled={patch.isPending}
              onClick={() => patch.mutate({ transport_mode: key as "walker" })}
              className="min-h-12 rounded-2xl border-2 border-line-strong text-sm font-semibold aria-checked:border-primary aria-checked:bg-mint"
            >
              {label}
            </button>
          ))}
        </div>
        {p?.transport_change_pending ? (
          <p className="text-sm text-warning">Change to {TRANSPORT[p.transport_change_pending]} is waiting for Runns to check.</p>
        ) : null}
      </Card>
      {p?.whatsapp_mode_available || p?.channel === "whatsapp" ? (
        <Card className="flex flex-col gap-2">
          <h2 className="font-semibold text-ink">How you take orders</h2>
          <div role="radiogroup" aria-label="How you take orders" className="grid grid-cols-2 gap-2">
            {(
              [
                ["pwa", "App"],
                ["whatsapp", "WhatsApp"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                role="radio"
                aria-checked={p?.channel === key}
                disabled={patch.isPending || !p?.whatsapp_mode_available}
                onClick={() => patch.mutate({ channel: key })}
                className="min-h-12 rounded-2xl border-2 border-line-strong text-sm font-semibold aria-checked:border-primary aria-checked:bg-mint"
              >
                {label}
              </button>
            ))}
          </div>
          <p className="text-sm text-muted">
            {p?.channel === "whatsapp"
              ? `Orders come to you in WhatsApp. Each message from Runns costs ${formatNaira(p.whatsapp_reply_cost_kobo)}, taken from your payout, and you take orders up to tier T1. Send ONLINE to Runns on WhatsApp to start.`
              : "The app is free. In WhatsApp each message from Runns is taken from your payout, and you take orders up to tier T1."}
          </p>
        </Card>
      ) : null}
      <Card className="flex flex-col gap-2">
        <h2 className="font-semibold text-ink">New order alerts</h2>
        <p className="text-sm text-muted">
          New orders show in the app and as a notification on this phone. Keep Runns open while you&apos;re online.
        </p>
        <button
          type="button"
          className={ghostBtn}
          onClick={() => void enablePush({ keyPath: "agent" }).then((ok) => setPushState(ok ? "Notifications are on for this phone." : "This browser can't show notifications. On iPhone, add Runns to your Home Screen first."))}
        >
          Turn on notifications on this phone
        </button>
        {pushState ? <p className="text-sm text-muted">{pushState}</p> : null}
      </Card>
      <ErrorLine message={patch.error?.message} />
      <button type="button" className={ghostBtn} onClick={() => void signOut()}>
        Sign out
      </button>
    </Screen>
  );
}
