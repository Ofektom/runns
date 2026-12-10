"use client";

import { useEffect, useState } from "react";

import { ghostBtn, primaryBtn } from "@/components/agent/ui";
import { call, TRANSPORT, type Offer } from "@/lib/agent/api";
import { getFix } from "@/lib/agent/location";
import { api } from "@/lib/api/client";
import { formatKm, formatNaira } from "@/lib/money";

const WHEN: Record<Offer["deliver"], string> = { now: "Now", today: "Later today", scheduled: "Booked ahead" };

/** agent-offer: what you earn, the list size, where it goes, and a countdown. */
export function OfferSheet({
  offer,
  onAccepted,
  onClose,
  onError,
}: {
  offer: Offer;
  onAccepted: (orderId: string) => void;
  onClose: () => void;
  onError: (e: unknown) => void;
}) {
  const [left, setLeft] = useState(offer.seconds_left);
  const [busy, setBusy] = useState(false);
  const total = Math.max(offer.seconds_left, 1);

  useEffect(() => {
    const end = Date.now() + offer.seconds_left * 1000;
    const timer = window.setInterval(() => {
      const s = Math.max(0, Math.round((end - Date.now()) / 1000));
      setLeft(s);
      if (s === 0) {
        window.clearInterval(timer);
        onClose();
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [offer.id, offer.seconds_left, onClose]);

  const act = async (accept: boolean) => {
    setBusy(true);
    try {
      if (accept) {
        // A fresh location with Accept: the agent may have been found on an old one (screen locked).
        const fix = await getFix(8_000).catch(() => null);
        const out = await call(api.POST("/v1/agent/offers/{offer_id}/accept", { params: { path: { offer_id: offer.id } }, body: { fix } }));
        onAccepted(out.order_id);
      } else {
        await call(api.POST("/v1/agent/offers/{offer_id}/decline", { params: { path: { offer_id: offer.id } } }));
        onClose();
      }
    } catch (e) {
      onError(e);
      onClose();
    } finally {
      setBusy(false);
    }
  };

  const r = 30;
  const circumference = 2 * Math.PI * r;
  return (
    <div className="fixed inset-0 z-40 flex flex-col justify-end bg-ink/40" role="dialog" aria-modal="true" aria-labelledby="offer-title">
      <div className="safe-bottom mx-auto w-full max-w-md rounded-t-[28px] bg-card px-4 pt-4 pb-5">
        <p className="inline-flex rounded-full bg-ink px-3 py-1 text-sm font-semibold text-white">
          New order · {TRANSPORT[offer.vehicle] ?? offer.vehicle} · {WHEN[offer.deliver]}
        </p>
        {offer.kind !== "shop_deliver" ? (
          <p className="mt-1 inline-block rounded-full bg-mint px-3 py-1 text-sm font-semibold text-primary-dark">
            {offer.kind === "shop" ? "Shopping only · a rider delivers" : "Delivery only · items already bought"}
          </p>
        ) : null}
        <div className="mt-3 flex items-center justify-between">
          <div>
            <p className="text-muted">You earn</p>
            <p id="offer-title" className="font-heading text-[36px] font-semibold leading-tight text-ink">
              {formatNaira(offer.earn_kobo)}
            </p>
          </div>
          <svg width="76" height="76" viewBox="0 0 76 76" role="timer" aria-label={`${left} seconds left`}>
            <circle cx="38" cy="38" r={r} fill="none" stroke="var(--line)" strokeWidth="6" />
            <circle
              cx="38"
              cy="38"
              r={r}
              fill="none"
              stroke="var(--bright)"
              strokeWidth="6"
              strokeLinecap="round"
              strokeDasharray={circumference}
              strokeDashoffset={circumference * (1 - left / total)}
              transform="rotate(-90 38 38)"
            />
            <text x="38" y="44" textAnchor="middle" className="fill-ink text-lg font-semibold">
              {left}
            </text>
          </svg>
        </div>
        <div className="mt-3 grid grid-cols-2 gap-2">
          {offer.kind === "deliver" ? (
            <div className="rounded-2xl bg-ground p-3">
              <p className="text-sm text-muted">Pick up</p>
              <p className="font-semibold text-ink">From the shopper</p>
            </div>
          ) : (
            <div className="rounded-2xl bg-ground p-3">
              <p className="text-sm text-muted">List</p>
              <p className="font-semibold text-ink">
                {offer.item_count} items · budget {formatNaira(offer.budget_kobo)}
              </p>
            </div>
          )}
          <div className="rounded-2xl bg-ground p-3">
            <p className="text-sm text-muted">{offer.kind === "shop" ? "Customer in" : "Deliver to"}</p>
            <p className="font-semibold text-ink">
              {offer.area}
              {offer.distance_m !== null ? ` · ${formatKm(offer.distance_m)}` : ""}
            </p>
          </div>
        </div>
        {offer.buy_from ? (
          <p className="mt-3 rounded-2xl bg-mint p-3 text-sm font-semibold text-ink">Customer wants it from {offer.buy_from}</p>
        ) : null}
        {offer.note ? <p className="mt-3 rounded-2xl bg-mint p-3 text-sm text-ink">Customer note: {offer.note}</p> : null}
        {offer.note_voice_url ? (
          <audio controls src={offer.note_voice_url} className="mt-3 w-full" aria-label="Customer voice note">
            <track kind="captions" />
          </audio>
        ) : null}
        <div className="mt-4 grid grid-cols-[1fr_2fr] gap-2">
          <button type="button" className={ghostBtn} disabled={busy} onClick={() => void act(false)}>
            Decline
          </button>
          <button type="button" className={primaryBtn} disabled={busy || left === 0} onClick={() => void act(true)}>
            Accept
          </button>
        </div>
        <p className="mt-3 text-center text-sm text-muted">
          {offer.kind === "deliver"
            ? "Collect the bags with the shopper's 4-digit code. No answer in time and we offer it to the next rider."
            : offer.buy_from
              ? `Buy at ${offer.buy_from}. No answer in time and we offer it to the next agent.`
              : "Buy anywhere that fits the list, the budget and the customer's note. No answer in time and we offer it to the next agent."}
        </p>
      </div>
    </div>
  );
}
