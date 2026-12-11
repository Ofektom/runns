"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { canActOnAgents, canActOnFinance } from "@/lib/admin/roles";
import { api, problemMessage } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-context";
import { formatNaira, parseNairaInput } from "@/lib/money";
import { cn } from "@/lib/utils";

async function data<T>(call: Promise<{ data?: T; error?: unknown }>): Promise<T> {
  const { data: d, error } = await call;
  if (error !== undefined || d === undefined) throw new Error(problemMessage(error));
  return d;
}

const naira = (kobo: number | null | undefined) => (kobo === null || kobo === undefined ? "—" : formatNaira(kobo));
const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString("en-NG", { timeZone: "Africa/Lagos", dateStyle: "medium", timeStyle: "short" }) : "—";

function useCanAct(): boolean {
  return canActOnFinance(useAuth().admin?.role);
}

function ErrorLine({ error }: { error: Error | null }) {
  return error ? (
    <p role="alert" className="text-sm text-critical">
      {error.message}
    </p>
  ) : null;
}

const TABS = [
  { href: "/admin/finance", label: "Reconciliation" },
  { href: "/admin/finance/payouts", label: "Payouts" },
  { href: "/admin/finance/refunds", label: "Refunds" },
];

export function FinanceTabs() {
  const pathname = usePathname();
  return (
    <nav aria-label="Finance" className="mb-6 flex gap-2">
      {TABS.map((t) => (
        <Link
          key={t.href}
          href={t.href}
          aria-current={pathname === t.href ? "page" : undefined}
          className="rounded-full border border-line px-4 py-2 text-sm aria-[current=page]:bg-primary aria-[current=page]:text-white"
        >
          {t.label}
        </Link>
      ))}
    </nav>
  );
}

// ---- reconciliation and alerts ----

function ResolveForm({ issueId, onDone }: { issueId: string; onDone: () => void }) {
  const [note, setNote] = useState("");
  const resolve = useMutation({
    mutationFn: () =>
      data(api.POST("/v1/admin/finance/recon/issues/{issue_id}/resolve", { params: { path: { issue_id: issueId } }, body: { note } })),
    onSuccess: onDone,
  });
  return (
    <form
      className="flex items-center gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        resolve.mutate();
      }}
    >
      <input
        aria-label="Resolution note"
        placeholder="What happened?"
        value={note}
        onChange={(e) => setNote(e.target.value)}
        className="h-9 flex-1 rounded-md border border-line px-2 text-sm"
      />
      <Button type="submit" size="sm" disabled={note.trim().length < 3 || resolve.isPending}>
        Resolve
      </Button>
      <ErrorLine error={resolve.error} />
    </form>
  );
}

export function ReconPanel() {
  const client = useQueryClient();
  const canAct = useCanAct();
  const recon = useQuery({ queryKey: ["admin", "recon"], queryFn: () => data(api.GET("/v1/admin/finance/recon")) });
  const refresh = () => void client.invalidateQueries({ queryKey: ["admin", "recon"] });
  return (
    <div className="flex flex-col gap-6">
      <section>
        <h2 className="mb-2 text-lg font-semibold text-ink">Nightly checks</h2>
        <table className="w-full text-left text-sm">
          <thead className="text-muted">
            <tr>
              <th className="py-1 font-normal">Day</th>
              <th className="font-normal">Status</th>
              <th className="font-normal">Checked</th>
              <th className="font-normal">Issues</th>
            </tr>
          </thead>
          <tbody>
            {recon.data?.runs.map((r) => (
              <tr key={r.day} className="border-t border-line">
                <td className="py-2">{r.day}</td>
                <td className={cn(r.status === "clean" ? "text-primary" : "text-critical")}>{r.status}</td>
                <td>{r.checked}</td>
                <td>{r.issues}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {recon.data && !recon.data.runs.length ? <p className="text-sm text-muted">Nothing checked yet. The first check is at 02:00.</p> : null}
      </section>
      {recon.data ? (
        <section className="flex flex-col gap-1">
          <h2 className="text-lg font-semibold text-ink">Dispute losses</h2>
          <p className="text-sm text-ink">
            Agents owe {formatNaira(recon.data.dispute_open_recovery_kobo ?? 0)} (kept from their later earnings) · Runns carries{" "}
            {formatNaira(recon.data.dispute_losses_kobo ?? 0)}
          </p>
        </section>
      ) : null}
      <section className="flex flex-col gap-2">
        <h2 className="text-lg font-semibold text-ink">Open issues</h2>
        {recon.data?.issues.map((i) => (
          <Card key={i.id} className="flex flex-col gap-2 text-sm">
            <div className="flex flex-wrap justify-between gap-2">
              <span className="font-semibold text-ink">
                {i.kind.replaceAll("_", " ")} · {i.ref}
              </span>
              <span className="text-muted">
                {i.day} · expected {naira(i.expected_kobo)} · Paystack {naira(i.actual_kobo)}
              </span>
            </div>
            {i.status === "open" && canAct ? <ResolveForm issueId={i.id} onDone={refresh} /> : null}
            {i.note ? <p className="text-muted">Resolved: {i.note}</p> : null}
          </Card>
        ))}
        {recon.data && !recon.data.issues.length ? <p className="text-sm text-muted">No open issues.</p> : null}
      </section>
      <ErrorLine error={recon.error} />
      <AlertsPanel />
    </div>
  );
}

export function AlertsPanel() {
  const client = useQueryClient();
  const alerts = useQuery({ queryKey: ["admin", "alerts"], queryFn: () => data(api.GET("/v1/admin/alerts")) });
  const ack = useMutation({
    mutationFn: (id: string) => data(api.POST("/v1/admin/alerts/{alert_id}/ack", { params: { path: { alert_id: id } } })),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["admin", "alerts"] }),
  });
  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-lg font-semibold text-ink">Alerts</h2>
      {alerts.data?.map((a) => (
        <Card key={a.id} className="flex items-center justify-between gap-3 text-sm">
          <span>
            <span className={cn("mr-2 font-semibold", a.severity === "critical" ? "text-critical" : "text-warning")}>{a.kind.replaceAll("_", " ")}</span>
            {a.message}
            <span className="block text-xs text-muted">{when(a.created_at)}</span>
          </span>
          <Button size="sm" variant="outline" onClick={() => ack.mutate(a.id)} disabled={ack.isPending}>
            Acknowledge
          </Button>
        </Card>
      ))}
      {alerts.data && !alerts.data.length ? <p className="text-sm text-muted">No open alerts.</p> : null}
      <ErrorLine error={alerts.error ?? ack.error} />
    </section>
  );
}

// ---- payouts ----

export function PayoutsPanel() {
  const client = useQueryClient();
  const canAct = useCanAct();
  const batches = useQuery({ queryKey: ["admin", "payouts"], queryFn: () => data(api.GET("/v1/admin/finance/payouts")) });
  const approve = useMutation({
    mutationFn: (id: string) => data(api.POST("/v1/admin/finance/payouts/{batch_id}/approve", { params: { path: { batch_id: id } } })),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["admin", "payouts"] }),
  });
  return (
    <div className="flex flex-col gap-3">
      {batches.data?.map((b) => (
        <Card key={b.id} className="flex flex-col gap-3 text-sm">
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-ink">
              {b.day} · {b.lines.length} {b.lines.length === 1 ? "payout" : "payouts"} · {naira(b.total_net_kobo)}
            </span>
            {b.status === "pending_approval" && canAct ? (
              <Button size="sm" onClick={() => approve.mutate(b.id)} disabled={approve.isPending}>
                Approve and send
              </Button>
            ) : (
              <span className="text-muted">{b.status.replaceAll("_", " ")}</span>
            )}
          </div>
          {b.lines.length ? (
            <table className="w-full text-left">
              <thead className="text-muted">
                <tr>
                  <th className="font-normal">Who</th>
                  <th className="font-normal">Earned</th>
                  <th className="font-normal">Messages</th>
                  <th className="font-normal">Reserve</th>
                  <th className="font-normal">Fee</th>
                  <th className="font-normal">Sent</th>
                  <th className="font-normal">Status</th>
                </tr>
              </thead>
              <tbody>
                {b.lines.map((l) => (
                  <tr key={l.id} className="border-t border-line">
                    <td className="py-1.5">
                      {l.owner_type} {l.owner_id.slice(-6)}
                    </td>
                    <td>{naira(l.gross_kobo)}</td>
                    <td>{naira(l.messages_kobo)}</td>
                    <td>{naira(l.reserve_kobo)}</td>
                    <td>{naira(l.fee_kobo)}</td>
                    <td className="font-semibold">{naira(l.net_kobo)}</td>
                    <td>{l.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : null}
        </Card>
      ))}
      {batches.data && !batches.data.length ? <p className="text-sm text-muted">No payout batches yet. One is made at 18:00.</p> : null}
      <ErrorLine error={batches.error ?? approve.error} />
    </div>
  );
}

// ---- refunds ----

const REFUND_FILTERS = [
  { value: undefined, label: "Open" },
  { value: "needs_attention", label: "Needs account" },
  { value: "failed", label: "Failed" },
  { value: "processed", label: "Done" },
] as const;

export function RefundsPanel() {
  const client = useQueryClient();
  const canAct = useCanAct();
  const [status, setStatus] = useState<string | undefined>(undefined);
  const refunds = useQuery({
    queryKey: ["admin", "refunds", status],
    queryFn: () => data(api.GET("/v1/admin/finance/refunds", { params: { query: { status } } })),
  });
  const refresh = () => void client.invalidateQueries({ queryKey: ["admin", "refunds"] });
  const retry = useMutation({
    mutationFn: ({ id, toTransfer }: { id: string; toTransfer: boolean }) =>
      data(api.POST("/v1/admin/finance/refunds/{refund_id}/retry", { params: { path: { refund_id: id } }, body: { to_transfer: toTransfer } })),
    onSuccess: refresh,
  });
  const approve = useMutation({
    mutationFn: (id: string) => data(api.POST("/v1/admin/finance/refunds/{refund_id}/approve", { params: { path: { refund_id: id } } })),
    onSuccess: refresh,
  });
  return (
    <div className="flex flex-col gap-3">
      <div role="tablist" aria-label="Refund status" className="flex gap-2">
        {REFUND_FILTERS.map((f) => (
          <button
            key={f.label}
            role="tab"
            type="button"
            aria-selected={status === f.value}
            onClick={() => setStatus(f.value)}
            className="rounded-full border border-line px-4 py-2 text-sm aria-selected:bg-primary aria-selected:text-white"
          >
            {f.label}
          </button>
        ))}
      </div>
      {refunds.data?.map((r) => (
        <Card key={r.id} className="flex flex-wrap items-center justify-between gap-3 text-sm">
          <span>
            <span className="font-semibold text-ink">
              {naira(r.amount_kobo)} · {r.reason}
            </span>
            <span className="block text-muted">
              {r.order_id ? (
                <Link className="underline" href={`/admin/orders/${r.order_id}`}>
                  {r.order_code}
                </Link>
              ) : (
                "No order"
              )}{" "}
              · {r.method === "transfer" ? "bank transfer" : "back to the payment"} · {r.status.replaceAll("_", " ")}
              {r.account_last4 ? ` · account …${r.account_last4}` : ""}
              {r.failure_reason ? ` · ${r.failure_reason}` : ""}
            </span>
          </span>
          {canAct ? (
            <span className="flex gap-2">
              {r.status === "awaiting_approval" ? (
                <Button size="sm" onClick={() => approve.mutate(r.id)} disabled={approve.isPending}>
                  Approve
                </Button>
              ) : null}
              {r.status === "failed" || r.status === "needs_attention" ? (
                <>
                  <Button size="sm" variant="outline" onClick={() => retry.mutate({ id: r.id, toTransfer: false })} disabled={retry.isPending}>
                    Retry
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => retry.mutate({ id: r.id, toTransfer: true })} disabled={retry.isPending}>
                    Send by transfer
                  </Button>
                </>
              ) : null}
            </span>
          ) : null}
        </Card>
      ))}
      {refunds.data && !refunds.data.length ? <p className="text-sm text-muted">Nothing here.</p> : null}
      <ErrorLine error={refunds.error ?? retry.error ?? approve.error} />
    </div>
  );
}

// ---- one order's money ----

function PurchaseRow({ orderId, purchase, canFix }: { orderId: string; purchase: Record<string, unknown>; canFix: boolean }) {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [price, setPrice] = useState("");
  const [qty, setQty] = useState("");
  const [reason, setReason] = useState("");
  const kobo = parseNairaInput(price);
  const fix = useMutation({
    mutationFn: () =>
      data(
        api.POST("/v1/admin/orders/{order_id}/purchases/{purchase_id}/correct", {
          params: { path: { order_id: orderId, purchase_id: String(purchase.id) } },
          body: { price_kobo: kobo ?? 0, quantity_milli: qty ? Math.round(Number(qty) * 1000) : null, reason },
        }),
      ),
    onSuccess: () => {
      setOpen(false);
      void client.invalidateQueries({ queryKey: ["admin", "order-ledger", orderId] });
    },
  });
  const qtyText = purchase.quantity_milli ? ` · ${Number(purchase.quantity_milli) / 1000}${purchase.unit ? ` ${String(purchase.unit)}` : ""}` : "";
  const field = "rounded-lg border border-line px-2 py-1";
  return (
    <div className="flex flex-col gap-1 py-1">
      <p className="flex items-center gap-3">
        {String(purchase.item)} · {naira(Number(purchase.price_kobo))}
        {qtyText} <span className="text-muted">(limit {naira(Number(purchase.limit_kobo ?? 0))})</span>
        {canFix && !open ? (
          <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
            Correct
          </Button>
        ) : null}
      </p>
      {open ? (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            fix.mutate();
          }}
        >
          <input aria-label="Correct price in naira" placeholder="₦ price" inputMode="numeric" className={field} value={price} onChange={(e) => setPrice(e.target.value)} />
          <input aria-label="Correct quantity" placeholder="quantity" inputMode="decimal" className={field} value={qty} onChange={(e) => setQty(e.target.value)} />
          <input aria-label="Reason" placeholder="reason" className={field} value={reason} onChange={(e) => setReason(e.target.value)} />
          <Button type="submit" size="sm" disabled={!kobo || reason.trim().length < 3 || fix.isPending}>
            Save
          </Button>
          <Button type="button" size="sm" variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <ErrorLine error={fix.error} />
        </form>
      ) : null}
    </div>
  );
}

export function OrderLedger({ orderId }: { orderId: string }) {
  const client = useQueryClient();
  const canAct = useCanAct();
  const canFixPurchases = canActOnAgents(useAuth().admin?.role);
  const order = useQuery({
    queryKey: ["admin", "order-ledger", orderId],
    queryFn: () => data(api.GET("/v1/admin/orders/{order_id}/ledger", { params: { path: { order_id: orderId } } })),
  });
  const retry = useMutation({
    mutationFn: (id: string) => data(api.POST("/v1/admin/finance/tranches/{tranche_id}/retry", { params: { path: { tranche_id: id } } }).then((r) => ({ ...r, data: r.data ?? {} }))),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["admin", "order-ledger", orderId] }),
  });
  const o = order.data;
  if (!o) return <ErrorLine error={order.error} />;
  return (
    <div className="flex flex-col gap-6 text-sm">
      <div>
        <h1 className="text-[28px] font-semibold text-ink">{o.code}</h1>
        <p className="text-muted">
          {o.status.replaceAll("_", " ")} · total {naira(o.total_kobo)} · paid {when(o.paid_at)} · settled {when(o.settled_at)}
        </p>
        {o.status === "completed" && o.settle_blockers.length ? (
          <p className="mt-1 text-warning">Not settled yet: {o.settle_blockers.join("; ")}</p>
        ) : null}
      </div>
      <section>
        <h2 className="mb-2 text-lg font-semibold text-ink">Payments</h2>
        {o.payments.map((p) => (
          <p key={String(p.reference)}>
            {String(p.reference)} · {String(p.status)} · {naira(Number(p.paid_kobo ?? 0))} paid · fee {naira(Number(p.fee_kobo ?? 0))}
            {p.channel ? ` · ${String(p.channel)}` : ""}
          </p>
        ))}
      </section>
      <section>
        <h2 className="mb-2 text-lg font-semibold text-ink">Money to the agent</h2>
        {o.tranches.map((t) => (
          <p key={String(t.id)} className="flex items-center gap-3">
            #{String(t.seq)} {String(t.milestone)} · {naira(Number(t.amount_kobo))} · {String(t.status)}
            {t.status === "failed" && canAct ? (
              <Button size="sm" variant="outline" onClick={() => retry.mutate(String(t.id))} disabled={retry.isPending}>
                Retry
              </Button>
            ) : null}
          </p>
        ))}
        {!o.tranches.length ? <p className="text-muted">None yet.</p> : null}
      </section>
      <section>
        <h2 className="mb-2 text-lg font-semibold text-ink">Purchases</h2>
        {o.purchases.map((pu) => (
          <PurchaseRow key={String(pu.id)} orderId={orderId} purchase={pu} canFix={canFixPurchases && o.status !== "settled"} />
        ))}
        {!o.purchases.length ? <p className="text-muted">None yet.</p> : null}
      </section>
      <section>
        <h2 className="mb-2 text-lg font-semibold text-ink">Ledger</h2>
        <table className="w-full text-left">
          <thead className="text-muted">
            <tr>
              <th className="font-normal">Journal</th>
              <th className="font-normal">Account</th>
              <th className="text-right font-normal">Debit</th>
              <th className="text-right font-normal">Credit</th>
            </tr>
          </thead>
          <tbody>
            {o.journals.flatMap((j) =>
              j.entries.map((e, n) => (
                <tr key={`${j.key}-${n}`} className={cn(n === 0 && "border-t border-line")}>
                  <td className="py-1">{n === 0 ? `${j.kind}${j.memo ? ` · ${j.memo}` : ""}` : ""}</td>
                  <td className="font-mono text-xs">{e.account}</td>
                  <td className="text-right">{e.debit_kobo ? naira(e.debit_kobo) : ""}</td>
                  <td className="text-right">{e.credit_kobo ? naira(e.credit_kobo) : ""}</td>
                </tr>
              )),
            )}
          </tbody>
        </table>
      </section>
      <section>
        <h2 className="mb-2 text-lg font-semibold text-ink">Events</h2>
        <ol className="flex flex-col gap-1">
          {o.events.map((e, n) => (
            <li key={n} className="text-muted">
              {when(String(e.at))} · {String(e.event)} {e.to ? `→ ${String(e.to)}` : ""} ({String(e.actor)})
            </li>
          ))}
        </ol>
      </section>
      <ErrorLine error={retry.error} />
    </div>
  );
}
