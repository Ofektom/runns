/**
 * Order-page cards from the customer-order wireframe that Phase 4 makes live. Built now,
 * shown only when their feature flags are on (all off in Phase 2), rendered from fixtures
 * in tests. Presentational only: no data fetching here.
 */
import { formatNaira } from "@/lib/money";

export type Approval = { item: string; detail: string; amountKobo: number; overKobo: number; reason: string };
export type Purchase = { item: string; amountKobo: number; note: string };
export type Money = { paidKobo: number; releasedKobo: number };
export type ChatMessage = { from: "agent" | "you"; text: string; at: string; seen?: boolean };

export function NeedsYourOk({ approval, minutes }: { approval: Approval; minutes: number }) {
  return (
    <section className="rounded-card border border-warning bg-warning-bg p-4" aria-labelledby="needs-ok">
      <h2 id="needs-ok" className="text-xs font-semibold tracking-wide text-warning uppercase">
        Needs your OK
      </h2>
      <p className="mt-1 font-medium text-ink">
        {approval.item} · {approval.detail} · {formatNaira(approval.amountKobo)}
      </p>
      <p className="text-sm text-ink">
        {formatNaira(approval.overKobo)} over the estimate. {approval.reason}
      </p>
      <div className="mt-3 flex gap-2">
        <button type="button" className="h-11 flex-1 rounded-lg bg-primary text-sm font-medium text-primary-foreground">
          Approve +{formatNaira(approval.overKobo)}
        </button>
        <button type="button" className="h-11 flex-1 rounded-lg border border-line bg-card text-sm font-medium text-ink">
          Skip item
        </button>
      </div>
      <p className="mt-2 text-xs text-muted">
        No answer in {minutes} minutes and the agent skips it. Your money stays with you.
      </p>
    </section>
  );
}

export function BoughtSoFar({ purchases }: { purchases: Purchase[] }) {
  return (
    <section aria-labelledby="bought">
      <h2 id="bought" className="mb-2 text-base font-semibold text-ink">
        Bought so far
      </h2>
      <ul className="divide-y divide-line rounded-card border border-line bg-card">
        {purchases.map((p) => (
          <li key={p.item} className="flex justify-between px-4 py-3 text-sm">
            <span className="text-ink">
              {p.item}
              <span className="block text-xs text-muted">{p.note}</span>
            </span>
            <span className="tabular-nums text-ink">{formatNaira(p.amountKobo)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function YourMoney({ money }: { money: Money }) {
  return (
    <section aria-labelledby="money" className="rounded-card border border-line bg-card p-4 text-sm">
      <h2 id="money" className="mb-2 text-base font-semibold text-ink">
        Your money
      </h2>
      <dl className="space-y-1">
        <div className="flex justify-between">
          <dt className="text-muted">Paid and held safe</dt>
          <dd className="tabular-nums">{formatNaira(money.paidKobo)}</dd>
        </div>
        <div className="flex justify-between">
          <dt className="text-muted">Released for items you can see</dt>
          <dd className="tabular-nums">{formatNaira(money.releasedKobo)}</dd>
        </div>
        <div className="flex justify-between font-semibold">
          <dt>Still held</dt>
          <dd className="tabular-nums">{formatNaira(money.paidKobo - money.releasedKobo)}</dd>
        </div>
      </dl>
    </section>
  );
}

export function MessageAgent({ agent, messages }: { agent: string; messages: ChatMessage[] }) {
  return (
    <section aria-labelledby="chat" className="rounded-card border border-line bg-card p-4">
      <h2 id="chat" className="text-base font-semibold text-ink">
        Message {agent}
      </h2>
      <ul className="my-3 space-y-2 text-sm">
        {messages.map((m) => (
          <li key={m.at + m.text} className={m.from === "you" ? "ml-8 rounded-lg bg-tint p-2" : "mr-8 rounded-lg bg-ground p-2"}>
            {m.text}
            <span className="block text-[11px] text-muted">
              {m.from === "you" ? "You" : agent} · {m.at}
              {m.seen ? " · seen" : ""}
            </span>
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted">
        Your agent never sees your phone number. The rider can call you only while your order is on the way.
      </p>
    </section>
  );
}

export function LiveMap() {
  return (
    <section aria-label="Live map" className="flex h-40 items-center justify-center rounded-card border border-line bg-card text-sm text-muted">
      The live map appears here while your order is on the way.
    </section>
  );
}

export function DeliveryPin({ pin }: { pin: string | null }) {
  return (
    <section aria-labelledby="pin" className="rounded-card border border-primary bg-card p-4 text-center">
      <h2 id="pin" className="text-xs font-semibold tracking-wide text-primary uppercase">
        Your delivery PIN
      </h2>
      {pin ? (
        <p className="my-2 font-heading text-3xl tracking-[0.3em] text-ink">{pin}</p>
      ) : (
        <p className="my-2 text-sm text-muted">Shows here when your order leaves the market.</p>
      )}
      <p className="text-xs text-muted">Give it to the rider only after you&apos;ve checked your items.</p>
    </section>
  );
}
