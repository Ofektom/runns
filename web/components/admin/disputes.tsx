"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { canActOnDisputes, canRecoverDisputes } from "@/lib/admin/roles";
import { api, problemMessage } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { useAuth } from "@/lib/auth/auth-context";
import { formatNaira } from "@/lib/money";
import { cn } from "@/lib/utils";

type Detail = components["schemas"]["DisputeDetail"];
type Row = components["schemas"]["DisputeRow"];
type Outcome = "upheld" | "partial" | "rejected";
type View = "open" | "decided";

/** The board's fault choices (4B §3.9) and what each records. */
export const FAULTS = [
  { key: "rider_handling", label: "Rider handling", fault: "rider", cause: "handling" },
  { key: "agent_selection", label: "Agent selection", fault: "shopping_agent", cause: "selection" },
  { key: "agent_handling", label: "Agent handling", fault: "shopping_agent", cause: "handling" },
  { key: "trader", label: "Trader", fault: "none", cause: "trader" },
  { key: "no_fault", label: "No fault (produce)", fault: "none", cause: "produce" },
] as const;

const REASON: Record<string, string> = { spoiled: "Spoiled", wrong_item: "Wrong item", short_quantity: "Short quantity" };

async function data<T>(call: Promise<{ data?: T; error?: unknown }>): Promise<T> {
  const { data: d, error } = await call;
  if (error !== undefined || d === undefined) throw new Error(problemMessage(error));
  return d;
}

function when(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-NG", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: "Africa/Lagos" });
}

function left(row: Row): { text: string; late: boolean } {
  if (row.status !== "open") return { text: row.status, late: false };
  return row.minutes_left < 0 ? { text: `${-row.minutes_left} min late`, late: true } : { text: `${row.minutes_left} min left`, late: row.minutes_left < 10 };
}

/** disputes: the open queue by deadline, one dispute's evidence, and the decision. */
export function DisputesAdmin() {
  const [view, setView] = useState<View>("open");
  const [picked, setPicked] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ["admin", "disputes", view],
    queryFn: () => data(api.GET("/v1/admin/disputes", { params: { query: { status: view } } })),
    refetchInterval: 30_000,
  });
  const rows = list.data?.items ?? [];
  const selected = picked ?? rows[0]?.id ?? null;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex gap-2" role="tablist" aria-label="Disputes">
        {(["open", "decided"] as const).map((v) => (
          <Button key={v} role="tab" aria-selected={view === v} variant={view === v ? "default" : "outline"} onClick={() => (setView(v), setPicked(null))}>
            {v === "open" ? `Open ${list.data?.open_count ?? ""}` : "Decided"}
          </Button>
        ))}
      </div>
      {list.isError ? <p className="text-sm text-critical">{list.error.message}</p> : null}
      <div className="grid gap-4 lg:grid-cols-[280px_1fr]">
        <ul className="flex flex-col gap-2">
          {rows.length === 0 && !list.isLoading ? <li className="text-sm text-muted">Nothing here.</li> : null}
          {rows.map((r) => {
            const l = left(r);
            return (
              <li key={r.id}>
                <button
                  type="button"
                  onClick={() => setPicked(r.id)}
                  className={cn("w-full rounded-xl border bg-card p-3 text-left", selected === r.id ? "border-2 border-primary" : "border-line")}
                >
                  <span className="flex justify-between gap-2 text-sm font-semibold text-ink">
                    {r.order_code} · {r.code}
                    <span className={l.late ? "text-critical" : "text-warning"}>{l.text}</span>
                  </span>
                  <span className="block text-sm text-ink">
                    {r.items} item{r.items === 1 ? "" : "s"} · {formatNaira(r.claimed_kobo)}
                  </span>
                  <span className="block text-xs text-muted">
                    {r.stage === "at_gate" ? "At the gate" : "After delivery"} · {when(r.created_at)}
                    {r.escalated ? " · escalated" : ""}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
        {selected ? <DisputeCard key={selected} id={selected} /> : null}
      </div>
    </div>
  );
}

function DisputeCard({ id }: { id: string }) {
  const { admin } = useAuth();
  const client = useQueryClient();
  const detail = useQuery({ queryKey: ["admin", "dispute", id], queryFn: () => data(api.GET("/v1/admin/disputes/{dispute_id}", { params: { path: { dispute_id: id } } })) });
  const [outcome, setOutcome] = useState<Outcome>("upheld");
  const [faultKey, setFaultKey] = useState<string>("no_fault");
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [recover, setRecover] = useState("");
  const [recoverNote, setRecoverNote] = useState("");
  const done = (d: Detail) => {
    client.setQueryData(["admin", "dispute", id], d);
    void client.invalidateQueries({ queryKey: ["admin", "disputes"] });
  };
  const decide = useMutation({
    mutationFn: () => {
      const f = FAULTS.find((x) => x.key === faultKey) ?? FAULTS[4];
      return data(
        api.POST("/v1/admin/disputes/{dispute_id}/decide", {
          params: { path: { dispute_id: id } },
          body: {
            outcome: f.fault === "none" ? "rejected" : outcome,
            fault: f.fault,
            fault_cause: f.cause,
            refund_kobo: f.fault !== "none" && outcome === "partial" ? Math.round(Number(amount) * 100) : null,
            note_to_customer: note.trim() || null,
          },
        }),
      );
    },
    onSuccess: done,
  });
  const escalate = useMutation({
    mutationFn: () => data(api.POST("/v1/admin/disputes/{dispute_id}/escalate", { params: { path: { dispute_id: id } } })),
    onSuccess: done,
  });
  const recovery = useMutation({
    mutationFn: () =>
      data(
        api.POST("/v1/admin/disputes/{dispute_id}/guarantor-recovery", {
          params: { path: { dispute_id: id } },
          body: { amount_kobo: Math.round(Number(recover) * 100), note: recoverNote },
        }),
      ),
    onSuccess: (d) => (done(d), setRecover(""), setRecoverNote("")),
  });
  const d = detail.data;
  if (detail.isError) return <p className="text-sm text-critical">{detail.error.message}</p>;
  if (!d) return <Card className="h-64 animate-pulse p-5" aria-busy="true" />;
  const row = d.row;
  const open = row.status === "open";
  const canAct = canActOnDisputes(admin?.role) && (!row.escalated || admin?.role === "owner");
  const noFault = (FAULTS.find((x) => x.key === faultKey) ?? FAULTS[4]).fault === "none";
  const chosen: Outcome = noFault ? "rejected" : outcome;
  const max = d.rule_check.max_refund_kobo;
  const evidence = d.evidence as {
    items?: Array<{ item_id: string; purchases: Array<{ purchase_id: string; price_kobo: number; at: string; place: string | null; tranche: number | null }>; chat: Array<{ role: string; text: string }> }>;
    agents?: Record<string, { at_fault_30d: number }>;
    customer_history?: Record<string, number>;
    delivered_at?: string | null;
    photos_at?: string[];
  };
  const history = evidence.customer_history ?? {};
  return (
    <Card className="flex flex-col gap-4 p-5">
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-xl font-semibold text-ink">
            {row.order_code} · {d.items.map((i) => `${String(i.name)} ${REASON[String(i.reason)]?.toLowerCase() ?? ""}`).join(", ")}
          </h2>
          <p className="text-sm text-muted">
            Raised {when(row.created_at)} · {row.stage === "at_gate" ? "at the gate" : `after delivery (${when(evidence.delivered_at)})`} ·{" "}
            {d.replies.length ? "the agent has replied" : "no reply yet"}
          </p>
        </div>
        <span className={cn("rounded-full px-3 py-1 text-sm font-semibold", left(row).late ? "bg-critical/10 text-critical" : "bg-warning-bg text-warning")}>
          {open ? `SLA ${left(row).text}` : row.status}
        </span>
      </header>

      <div className="grid gap-4 md:grid-cols-2">
        <section className="flex flex-col gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Agent&apos;s photos</h3>
          {(evidence.items ?? []).flatMap((item) =>
            item.purchases.map((p) => (
              <figure key={p.purchase_id} className="flex flex-col gap-1">
                {d.purchase_photo_urls[p.purchase_id] ? (
                  // eslint-disable-next-line @next/next/no-img-element -- short-lived signed URL
                  <img src={d.purchase_photo_urls[p.purchase_id]} alt="Agent's purchase photo" className="max-h-64 rounded-lg object-cover" />
                ) : (
                  <div className="flex h-32 items-center justify-center rounded-lg bg-ground text-sm text-muted">No photo</div>
                )}
                <figcaption className="text-xs text-muted">
                  {when(p.at)} · {p.place ?? "place unknown"} · {formatNaira(p.price_kobo)}
                  {p.tranche ? ` from tranche ${p.tranche}` : ""}
                </figcaption>
              </figure>
            )),
          )}
        </section>
        <section className="flex flex-col gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Customer&apos;s photos</h3>
          {d.customer_photo_urls.map((u, n) => (
            <figure key={u} className="flex flex-col gap-1">
              {/* eslint-disable-next-line @next/next/no-img-element -- short-lived signed URL */}
              <img src={u} alt={`Customer photo ${n + 1}`} className="max-h-64 rounded-lg object-cover" />
              <figcaption className="text-xs text-muted">{when(evidence.photos_at?.[n])} · in-app camera</figcaption>
            </figure>
          ))}
        </section>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <section>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Customer says</h3>
          <p className="text-ink">{d.customer_note ? `"${d.customer_note}"` : "No note."}</p>
          <p className="text-xs text-muted">
            {history.orders ?? 0} orders · {(history.upheld ?? 0) + (history.partial ?? 0)} upheld · {history.rejected ?? 0} rejected before
          </p>
        </section>
        <section>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Agent says</h3>
          {d.replies.length === 0 ? <p className="text-muted">No reply yet.</p> : null}
          {d.replies.map((r) => (
            <p key={String(r.agent_id)} className="text-ink">
              &quot;{String(r.text)}&quot; <span className="text-xs text-muted">({d.agents[String(r.role)] ?? r.role})</span>
            </p>
          ))}
          <p className="text-xs text-muted">
            {Object.entries(evidence.agents ?? {})
              .map(([role, a]) => `${d.agents[role] ?? role}: ${a.at_fault_30d} at fault in 30 days`)
              .join(" · ")}
          </p>
        </section>
      </div>

      <section className="rounded-xl bg-ground p-4 text-sm">
        <p className="font-semibold text-ink">Rule check</p>
        <ul className="text-ink">
          <li>{d.rule_check.reasons_ok ? "✓" : "✗"} Allowed reason (spoiled, wrong item, short quantity)</li>
          <li>{d.rule_check.bought_only ? "✓" : "✗"} Only bought items</li>
          <li>{d.rule_check.photo_ok ? "✓" : "✗"} In-app camera photo</li>
        </ul>
        <p className="text-muted">
          Refund only an agent&apos;s mistake, at most what the agent paid: {formatNaira(max)}. With no fault (trader, produce) reject it: Runns doesn&apos;t
          sell the goods.
        </p>
      </section>

      {open && canAct ? (
        <section className="flex flex-col gap-3">
          <fieldset className="flex flex-wrap gap-2">
            <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Decision</legend>
            {(
              [
                ["upheld", `Uphold · refund ${formatNaira(max)}`],
                ["partial", "Partial refund"],
                ["rejected", "Reject"],
              ] as const
            ).map(([v, label]) => (
              <label
                key={v}
                className={cn("flex min-h-11 items-center gap-2 rounded-full border px-4", chosen === v ? "border-primary" : "border-line", noFault && v !== "rejected" && "opacity-50")}
              >
                <input type="radio" name="outcome" checked={chosen === v} disabled={noFault && v !== "rejected"} onChange={() => setOutcome(v)} />
                {label}
              </label>
            ))}
          </fieldset>
          {chosen === "partial" ? (
            <label className="flex flex-col gap-1 text-sm">
              Refund (₦, at most {formatNaira(max)})
              <input type="number" min={1} max={max / 100} className="max-w-48 rounded-lg border border-line px-3 py-2" value={amount} onChange={(e) => setAmount(e.target.value)} />
            </label>
          ) : null}
          <label className="flex flex-col gap-1 text-sm">
            Fault (sets penalty points)
            <select className="max-w-80 rounded-lg border border-line px-3 py-2" value={faultKey} onChange={(e) => setFaultKey(e.target.value)}>
              {FAULTS.map((f) => (
                <option key={f.key} value={f.key}>
                  {f.label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-sm">
            Note to customer (on their order page, and by SMS)
            <textarea className="min-h-20 rounded-lg border border-line p-3" maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          {decide.isError ? <p className="text-sm text-critical">{decide.error.message}</p> : null}
          {escalate.isError ? <p className="text-sm text-critical">{escalate.error.message}</p> : null}
          <div className="flex flex-wrap gap-2">
            <Button disabled={decide.isPending || (chosen === "partial" && !(Number(amount) > 0))} onClick={() => decide.mutate()}>
              Resolve and notify
            </Button>
            {!row.escalated ? (
              <Button variant="outline" disabled={escalate.isPending} onClick={() => escalate.mutate()}>
                Escalate to owner
              </Button>
            ) : null}
          </div>
        </section>
      ) : open && row.escalated ? (
        <p className="text-sm text-muted">Escalated: the owner decides.</p>
      ) : !open ? (
        <section className="text-sm text-ink">
          <p>
            Decided {when(d.decided_at)}: {row.status}
            {d.refund_kobo ? ` · ${formatNaira(d.refund_kobo)} to ${d.refund_to === "credit" ? "Runns credit" : "the customer's account"}` : ""} · fault {d.fault ?? "—"} ({d.fault_cause ?? "—"})
          </p>
          {d.note_to_customer ? <p className="text-muted">&quot;{d.note_to_customer}&quot;</p> : null}
        </section>
      ) : null}

      {!open && d.recoverable_kobo > 0 && canRecoverDisputes(admin?.role) ? (
        <section className="flex flex-col gap-2 rounded-xl border border-line p-4">
          <p className="font-semibold text-ink">The agent still owes {formatNaira(d.recoverable_kobo)}</p>
          <p className="text-sm text-muted">Kept from their later earnings. Record a payment here only if their guarantor paid.</p>
          <div className="flex flex-wrap items-end gap-2">
            <label className="flex flex-col gap-1 text-sm">
              Received (₦)
              <input type="number" min={1} className="w-36 rounded-lg border border-line px-3 py-2" value={recover} onChange={(e) => setRecover(e.target.value)} />
            </label>
            <label className="flex flex-1 flex-col gap-1 text-sm">
              Note
              <input className="rounded-lg border border-line px-3 py-2" value={recoverNote} onChange={(e) => setRecoverNote(e.target.value)} />
            </label>
            <Button disabled={recovery.isPending || !(Number(recover) > 0) || recoverNote.trim().length < 3} onClick={() => recovery.mutate()}>
              Record
            </Button>
          </div>
          {recovery.isError ? <p className="text-sm text-critical">{recovery.error.message}</p> : null}
        </section>
      ) : null}
    </Card>
  );
}
