"use client";

import { Fragment } from "react";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { canActOnAgents } from "@/lib/admin/roles";
import { api, problemMessage } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { useAuth } from "@/lib/auth/auth-context";
import { formatNaira } from "@/lib/money";
import { cn } from "@/lib/utils";

type Detail = components["schemas"]["AgentDetail"];
type View = "kyc" | "all" | "online" | "suspended";
type Action =
  | "approve"
  | "reject"
  | "request-bank-fix"
  | "guarantor-confirmed"
  | "face-confirmed"
  | "unblock-sign-in"
  | "suspend"
  | "unsuspend"
  | "tier"
  | "note"
  | "transport";

async function data<T>(call: Promise<{ data?: T; error?: unknown }>): Promise<T> {
  const { data: d, error } = await call;
  if (error !== undefined || d === undefined) throw new Error(problemMessage(error));
  return d;
}

function when(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-NG", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: "Africa/Lagos" });
}

const VIEWS: { key: View; label: string }[] = [
  { key: "kyc", label: "Waiting for review" },
  { key: "online", label: "Online" },
  { key: "all", label: "All" },
  { key: "suspended", label: "Suspended" },
];

/** agents: the KYC queue first, then everyone; open one to review and act. */
export function AgentsAdmin() {
  const [view, setView] = useState<View>("kyc");
  const [q, setQ] = useState("");
  const list = useQuery({
    queryKey: ["admin", "agents", view, q],
    queryFn: () => data(api.GET("/v1/admin/agents", { params: { query: { status: view, q: q || undefined } } })),
    refetchInterval: 30_000,
  });
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        {VIEWS.map((v) => (
          <button
            key={v.key}
            type="button"
            aria-pressed={view === v.key}
            onClick={() => setView(v.key)}
            className="rounded-lg border border-line px-3 py-2 text-sm aria-pressed:border-primary aria-pressed:bg-tint aria-pressed:font-semibold"
          >
            {v.label}
            {list.data?.counts[v.key] !== undefined ? ` (${list.data.counts[v.key]})` : ""}
          </button>
        ))}
        <label className="sr-only" htmlFor="agent-search">
          Search agents
        </label>
        <input
          id="agent-search"
          className="ml-auto h-10 rounded-lg border border-line bg-card px-3 text-sm"
          placeholder="Name or last 4 of phone"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      </div>
      <Card className="overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="bg-ground text-left text-muted">
            <tr>
              <th className="px-4 py-2 font-medium">Agent</th>
              <th className="px-4 py-2 font-medium">Status</th>
              <th className="px-4 py-2 font-medium">Tier</th>
              <th className="px-4 py-2 font-medium">Moves by</th>
              <th className="px-4 py-2 font-medium">Bank name</th>
              <th className="px-4 py-2 font-medium">Guarantor</th>
              <th className="px-4 py-2 font-medium">Now</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {list.data?.items.map((a) => (
              <tr key={a.id} className="hover:bg-ground">
                <td className="px-4 py-2">
                  <Link href={`/admin/agents/${a.id}`} className="font-semibold text-primary underline">
                    {a.name}
                  </Link>
                  <span className="block text-xs text-muted">•••• {a.phone_last4}</span>
                </td>
                <td className="px-4 py-2">{a.status.replace(/_/g, " ")}</td>
                <td className="px-4 py-2">{a.tier}</td>
                <td className="px-4 py-2">{a.transport_mode}</td>
                <td className="px-4 py-2">{a.bank_name_matches === null ? "—" : a.bank_name_matches ? "Matches" : "Mismatch"}</td>
                <td className="px-4 py-2">{a.guarantor_confirmed ? "Confirmed" : "Not yet"}</td>
                <td className="px-4 py-2">{a.on_order ?? (a.online ? "Online" : `Seen ${when(a.last_seen_at)}`)}</td>
              </tr>
            ))}
            {list.data && list.data.items.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center text-muted">
                  No agents here.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </Card>
      {list.isError ? <p className="text-sm text-critical">{list.error.message}</p> : null}
    </div>
  );
}

const CHECK_TONE = { pass: "text-primary", mismatch: "text-critical", pending: "text-warning", missing: "text-muted" } as const;

/** One agent: checks, documents (audited), events and the review actions. */
export function AgentReview({ agentId }: { agentId: string }) {
  const client = useQueryClient();
  const { admin } = useAuth();
  const act = canActOnAgents(admin?.role);
  const [reason, setReason] = useState("");
  const [media, setMedia] = useState<{ selfie?: string; document?: string }>({});
  const [nin, setNin] = useState<string | null>(null);
  const key = ["admin", "agent", agentId];
  const detail = useQuery({ queryKey: key, queryFn: () => data(api.GET("/v1/admin/agents/{agent_id}", { params: { path: { agent_id: agentId } } })) });
  const run = useMutation({
    mutationFn: ({ action, body }: { action: Action; body?: Record<string, unknown> }) =>
      data(api.POST("/v1/admin/agents/{agent_id}/{action}", { params: { path: { agent_id: agentId, action } }, body: body ?? null })),
    onSuccess: (d: Detail) => {
      client.setQueryData(key, d);
      setReason("");
      void client.invalidateQueries({ queryKey: ["admin", "agents"] });
    },
  });
  const show = async (what: "selfie" | "document") => {
    const out = await data(api.GET("/v1/admin/agents/{agent_id}/media/{what}", { params: { path: { agent_id: agentId, what } } }));
    setMedia((m) => ({ ...m, [what]: out.url }));
  };
  const reveal = async () => setNin((await data(api.POST("/v1/admin/agents/{agent_id}/reveal-nin", { params: { path: { agent_id: agentId } } }))).nin);

  const a = detail.data;
  if (detail.isError) return <p className="text-sm text-critical">{detail.error.message}</p>;
  if (!a) return <p className="text-sm text-muted">Loading…</p>;
  const needsReason = reason.trim().length >= 3;
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_360px]">
      <div className="flex flex-col gap-4">
        <Card className="p-5">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h1 className="text-2xl font-semibold text-ink">{a.name}</h1>
            <span className="rounded-full bg-tint px-3 py-1 text-sm font-semibold text-primary-dark">{a.status.replace(/_/g, " ")}</span>
          </div>
          <p className="text-sm text-muted">
            •••• {a.phone_last4} · {a.transport_mode} · Tier {a.tier}
            {a.tranche_cap_kobo ? ` (money for goods up to ${formatNaira(a.tranche_cap_kobo)})` : ""} · submitted {when(a.submitted_at)}
          </p>
          {a.reject_reason ? <p className="mt-2 text-sm text-warning">Rejected: {a.reject_reason}</p> : null}
          {a.suspend_reason ? <p className="mt-2 text-sm text-warning">Suspended: {a.suspend_reason}</p> : null}
        </Card>
        <Card className="p-5">
          <h2 className="mb-2 font-semibold text-ink">Checks</h2>
          <ul className="flex flex-col gap-1.5 text-sm">
            {a.checks.map((c) => (
              <li key={c.label} className="flex justify-between gap-3">
                <span className="text-ink">{c.label}</span>
                <span className={cn("text-right font-medium", CHECK_TONE[c.state])}>
                  {c.state}
                  {c.detail ? ` · ${c.detail}` : ""}
                </span>
              </li>
            ))}
          </ul>
          <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="text-muted">NIN name</dt>
            <dd>{a.nin_name ?? "—"}</dd>
            <dt className="text-muted">NIN</dt>
            <dd>
              {nin ?? `•••• ${a.nin_last4 ?? "—"}`}{" "}
              {a.can_see_documents && !nin && a.nin_last4 ? (
                <button type="button" className="text-primary underline" onClick={() => void reveal()}>
                  Reveal (logged)
                </button>
              ) : null}
            </dd>
            <dt className="text-muted">Bank</dt>
            <dd>
              {a.bank_name ?? "—"} •••• {a.account_last4 ?? "—"} · {a.account_name ?? "—"}
              {a.name_match_bp !== null ? ` · ${Math.round(a.name_match_bp / 100)}% name match` : ""}
            </dd>
            <dt className="text-muted">Guarantor</dt>
            <dd>
              {a.guarantor_name ?? "—"} ({a.guarantor_relationship ?? "—"}) •••• {a.guarantor_phone_last4 ?? "—"}
            </dd>
            <dt className="text-muted">Consent</dt>
            <dd>
              {a.consent_version ?? "—"} · {when(a.consent_at)}
            </dd>
          </dl>
        </Card>
        {a.can_see_documents ? (
          <Card className="p-5">
            <h2 className="mb-2 font-semibold text-ink">Selfie and ID (each view is logged; links last 5 minutes)</h2>
            <div className="grid gap-3 sm:grid-cols-2">
              {(["selfie", "document"] as const).map((what) => (
                <div key={what} className="flex flex-col gap-2">
                  {media[what] ? (
                    // eslint-disable-next-line @next/next/no-img-element -- a short-lived signed URL
                    <img src={media[what]} alt={what === "selfie" ? "Agent selfie" : "Agent ID document"} className="max-h-72 rounded-lg object-contain" />
                  ) : (
                    <Button variant="outline" disabled={what === "selfie" ? !a.has_selfie : !a.has_document} onClick={() => void show(what)}>
                      Show {what === "selfie" ? "selfie" : "ID document"}
                    </Button>
                  )}
                </div>
              ))}
            </div>
          </Card>
        ) : null}
        <Card className="p-5">
          <h2 className="mb-2 font-semibold text-ink">History</h2>
          <ul className="flex flex-col gap-1 text-sm">
            {a.events.map((e, i) => (
              <li key={i} className="flex justify-between gap-3">
                <span>{String(e.kind ?? "").replace(/_/g, " ")}</span>
                <span className="text-muted">{when(e.at as string)}</span>
              </li>
            ))}
          </ul>
        </Card>
      </div>
      {act ? (
        <Card className="flex h-fit flex-col gap-3 p-5">
          <h2 className="font-semibold text-ink">Actions</h2>
          {a.blocker_messages.length ? (
            <ul className="list-disc pl-5 text-sm text-warning">
              {a.blocker_messages.map((b) => (
                <li key={b}>{b}</li>
              ))}
            </ul>
          ) : null}
          <Button disabled={run.isPending || a.blockers.length > 0 || a.status !== "in_review"} onClick={() => run.mutate({ action: "approve" })}>
            Approve
          </Button>
          {!a.face_confirmed && a.has_selfie && a.has_document ? (
            <Button variant="outline" disabled={run.isPending} onClick={() => run.mutate({ action: "face-confirmed" })}>
              Face matches the ID
            </Button>
          ) : null}
          {!a.guarantor_confirmed ? (
            <Button variant="outline" disabled={run.isPending} onClick={() => run.mutate({ action: "guarantor-confirmed" })}>
              Guarantor called and confirmed
            </Button>
          ) : null}
          <label className="text-sm text-muted" htmlFor="review-reason">
            Reason (sent to the agent for reject and bank fix)
          </label>
          <textarea id="review-reason" className="min-h-20 rounded-lg border border-line p-2 text-sm" value={reason} onChange={(e) => setReason(e.target.value)} />
          <div className="grid grid-cols-2 gap-2">
            <Button variant="outline" disabled={run.isPending || !needsReason} onClick={() => run.mutate({ action: "reject", body: { reason } })}>
              Reject
            </Button>
            <Button variant="outline" disabled={run.isPending || !needsReason} onClick={() => run.mutate({ action: "request-bank-fix", body: { reason } })}>
              Ask for bank fix
            </Button>
            {a.status === "suspended" ? (
              <Button variant="outline" disabled={run.isPending} onClick={() => run.mutate({ action: "unsuspend" })}>
                Unsuspend
              </Button>
            ) : (
              <Button variant="outline" disabled={run.isPending || !needsReason || a.status !== "active"} onClick={() => run.mutate({ action: "suspend", body: { reason } })}>
                Suspend
              </Button>
            )}
            <Button variant="outline" disabled={run.isPending || !reason.trim()} onClick={() => run.mutate({ action: "note", body: { note: reason } })}>
              Save as note
            </Button>
          </div>
          <div className="flex items-center gap-2">
            <span className="text-sm text-muted">Tier</span>
            {(["T0", "T1", "T2"] as const).map((t) => (
              <Button key={t} size="sm" variant={a.tier === t ? "default" : "outline"} disabled={run.isPending || a.tier === t} onClick={() => run.mutate({ action: "tier", body: { tier: t, note: reason } })}>
                {t}
              </Button>
            ))}
          </div>
          {a.events.some((e) => e.kind === "transport_change_requested") ? (
            <Button variant="outline" disabled={run.isPending} onClick={() => run.mutate({ action: "transport" })}>
              Approve transport change
            </Button>
          ) : null}
          <Button variant="outline" size="sm" disabled={run.isPending} onClick={() => run.mutate({ action: "unblock-sign-in" })}>
            Unblock sign-in
          </Button>
          <p className="-mt-2 text-xs text-muted">Clears the sign-in code limit for this agent&apos;s phone (after too many codes).</p>
          {a.admin_note ? <p className="rounded-lg bg-ground p-2 text-sm">Note: {a.admin_note}</p> : null}
          {run.isError ? <p className="text-sm text-critical">{run.error.message}</p> : null}
        </Card>
      ) : null}
    </div>
  );
}

/** live-orders: active orders with the agent's last fix age; locked PINs can be unlocked. */
/** WhatsApp-mode agents' photos whose proof code couldn't be read (4B Part D). Accepting a
 * check-in starts shopping; accepting an item photo makes it proof. */
function PhotosToCheck({ canAct }: { canAct: boolean }) {
  const client = useQueryClient();
  const photos = useQuery({
    queryKey: ["admin", "live", "photos"],
    queryFn: () => data(api.GET("/v1/admin/live/photos")),
    refetchInterval: 10_000,
  });
  const decide = useMutation({
    mutationFn: ({ kind, id, accepted }: { kind: string; id: string; accepted: boolean }) =>
      data(api.POST("/v1/admin/live/photos/{kind}/{photo_id}", { params: { path: { kind, photo_id: id } }, body: { accepted } })),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["admin", "live"] }),
  });
  const items = photos.data?.items ?? [];
  if (!items.length) return null;
  return (
    <Card className="flex flex-col gap-3">
      <h2 className="font-semibold text-ink">Photos to check</h2>
      <p className="text-sm text-muted">The code card should show the order&apos;s proof code.</p>
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {items.map((p) => (
          <li key={`${p.kind}-${p.id}`} className="flex flex-col gap-2 rounded-xl border border-line p-3 text-sm">
            {p.photo_url ? (
              // eslint-disable-next-line @next/next/no-img-element -- short-lived signed URL
              <img src={p.photo_url} alt={p.kind === "check_in" ? "Check-in selfie" : `Photo of ${p.item}`} className="aspect-square w-full rounded-lg object-cover" />
            ) : null}
            <span className="text-ink">
              {p.order_code} · {p.kind === "check_in" ? `check-in${p.agent ? ` by ${p.agent}` : ""}` : `${p.item} ${p.price_kobo ? formatNaira(p.price_kobo) : ""}`}
            </span>
            <span className="text-muted">
              Code to look for: <strong className="text-ink">{p.proof_code}</strong>
            </span>
            {canAct ? (
              <div className="flex gap-2">
                <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate({ kind: p.kind, id: p.id, accepted: true })}>
                  Code is right
                </Button>
                <Button size="sm" variant="outline" disabled={decide.isPending} onClick={() => decide.mutate({ kind: p.kind, id: p.id, accepted: false })}>
                  Reject
                </Button>
              </div>
            ) : null}
          </li>
        ))}
      </ul>
      {decide.error ? <p className="text-sm text-critical">{problemMessage(decide.error)}</p> : null}
    </Card>
  );
}

export function LiveOrders() {
  const client = useQueryClient();
  const { admin } = useAuth();
  const live = useQuery({ queryKey: ["admin", "live"], queryFn: () => data(api.GET("/v1/admin/live")), refetchInterval: 10_000 });
  const unlock = useMutation({
    mutationFn: (orderId: string) => data(api.POST("/v1/admin/orders/{order_id}/unlock-pin", { params: { path: { order_id: orderId } } })),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["admin", "live"] }),
  });
  const legAction = useMutation({
    mutationFn: ({ orderId, legId, action }: { orderId: string; legId: string; action: "reoffer" | "unlock-handoff" | "assign-to-shopper" }) => {
      const params = { params: { path: { order_id: orderId, leg_id: legId } } };
      if (action === "reoffer") return data(api.POST("/v1/admin/orders/{order_id}/legs/{leg_id}/reoffer", params));
      if (action === "unlock-handoff") return data(api.POST("/v1/admin/orders/{order_id}/legs/{leg_id}/unlock-handoff", params));
      return data(api.POST("/v1/admin/orders/{order_id}/legs/{leg_id}/assign-to-shopper", params));
    },
    onSuccess: () => void client.invalidateQueries({ queryKey: ["admin", "live"] }),
  });
  const stale = (s: number | null) => s !== null && s > 120;
  const canAct = canActOnAgents(admin?.role);
  return (
    <div className="flex flex-col gap-4">
      <PhotosToCheck canAct={canAct} />
      <Card className="overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="bg-ground text-left text-muted">
            <tr>
              <th className="px-4 py-2 font-medium">Order</th>
              <th className="px-4 py-2 font-medium">Stage</th>
              <th className="px-4 py-2 font-medium">Agent</th>
              <th className="px-4 py-2 font-medium">Last location</th>
              <th className="px-4 py-2 font-medium">ETA</th>
              <th className="px-4 py-2 font-medium" />
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {live.data?.orders.map((o) => (
              <Fragment key={o.id}>
              <tr>
                <td className="px-4 py-2">
                  <Link href={`/admin/orders/${o.id}`} className="font-semibold text-primary underline">
                    {o.code}
                  </Link>
                </td>
                <td className="px-4 py-2">{o.label}</td>
                <td className="px-4 py-2">
                  {o.agent_id ? (
                    <Link href={`/admin/agents/${o.agent_id}`} className="underline">
                      {o.agent_name}
                    </Link>
                  ) : (
                    "Finding"
                  )}
                  {o.vehicle ? <span className="text-muted"> · {o.vehicle}</span> : null}
                </td>
                <td className={cn("px-4 py-2", stale(o.last_fix_age_s) ? "font-semibold text-critical" : "")}>
                  {o.last_fix_age_s === null ? "—" : `${Math.round(o.last_fix_age_s / 60)} min ago`}
                </td>
                <td className="px-4 py-2">{o.eta_minutes ? `${o.eta_minutes} min` : "—"}</td>
                <td className="px-4 py-2 text-right">
                  {o.pin_locked && canActOnAgents(admin?.role) ? (
                    <Button size="sm" variant="outline" disabled={unlock.isPending} onClick={() => unlock.mutate(o.id)}>
                      Unlock PIN
                    </Button>
                  ) : null}
                </td>
              </tr>
              {(o.legs ?? []).map((leg) => (
                <tr key={leg.id} className="bg-ground/50 text-sm">
                  <td className="px-4 py-1 pl-8 text-muted">{leg.kind === "shop" ? "Shopping leg" : "Delivery leg"}</td>
                  <td className="px-4 py-1">
                    {leg.status.replaceAll("_", " ")}
                    {leg.holds_bags ? <span className="ml-1 font-semibold text-primary-dark">· holds the bags</span> : null}
                    {leg.pickup_issue ? <span className="ml-1 font-semibold text-critical">· {leg.pickup_issue} bags</span> : null}
                  </td>
                  <td className="px-4 py-1">{leg.agent_name ?? "No rider yet"}</td>
                  <td className={cn("px-4 py-1", stale(leg.last_fix_age_s ?? null) ? "font-semibold text-critical" : "")}>
                    {leg.last_fix_age_s === null || leg.last_fix_age_s === undefined ? "—" : `${Math.round(leg.last_fix_age_s / 60)} min ago`}
                  </td>
                  <td />
                  <td className="flex justify-end gap-2 px-4 py-1">
                    {canAct && leg.kind === "deliver" && (leg.status === "planned" || leg.status === "offered") ? (
                      <>
                        <Button size="sm" variant="outline" disabled={legAction.isPending} onClick={() => legAction.mutate({ orderId: o.id, legId: leg.id, action: "reoffer" })}>
                          Re-offer
                        </Button>
                        <Button size="sm" variant="outline" disabled={legAction.isPending} onClick={() => legAction.mutate({ orderId: o.id, legId: leg.id, action: "assign-to-shopper" })}>
                          Shopper delivers
                        </Button>
                      </>
                    ) : null}
                    {canAct && leg.code_locked ? (
                      <Button size="sm" variant="outline" disabled={legAction.isPending} onClick={() => legAction.mutate({ orderId: o.id, legId: leg.id, action: "unlock-handoff" })}>
                        Unlock hand-off code
                      </Button>
                    ) : null}
                  </td>
                </tr>
              ))}
              </Fragment>
            ))}
            {live.data && live.data.orders.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-muted">
                  No active orders.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </Card>
      <Card className="p-5">
        <h2 className="mb-2 font-semibold text-ink">Agents online ({live.data?.agents.length ?? 0})</h2>
        <ul className="grid gap-1 text-sm sm:grid-cols-2">
          {live.data?.agents.map((a) => (
            <li key={a.id} className="flex justify-between gap-3">
              <Link href={`/admin/agents/${a.id}`} className="underline">
                {a.name}
              </Link>
              <span className={cn(stale(a.age_s) ? "text-critical" : "text-muted")}>
                {a.on_order ?? "Free"} · {Math.round(a.age_s / 60)} min ago
              </span>
            </li>
          ))}
        </ul>
      </Card>
      {unlock.isError ? <p className="text-sm text-critical">{unlock.error.message}</p> : null}
    </div>
  );
}
