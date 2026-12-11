"use client";

import { useQuery } from "@tanstack/react-query";
import { MapPin, Search, Store, X } from "lucide-react";
import { useState } from "react";

import { searchPlaces } from "@/lib/order/api";
import { setDraft, useDraft } from "@/lib/order/draft";

/** Optional: "Buy from a specific place?" (4B §3.17). Without it the agent buys anywhere the
 * list and budget are met. With it, the agent is told and delivery is priced from that place. */
export function BuyFrom() {
  const draft = useDraft();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const near = draft.delivery ? { lat: draft.delivery.lat, lng: draft.delivery.lng } : null;
  const results = useQuery({
    queryKey: ["places", "buy-from", q.trim().toLowerCase()],
    queryFn: () => searchPlaces(q.trim(), near),
    enabled: open && q.trim().length >= 2,
    staleTime: 60_000,
  });

  if (draft.buyFrom) {
    return (
      <div className="flex items-center gap-2 rounded-[14px] border border-mint-line bg-mint px-3 py-2 text-sm text-ink">
        <Store aria-hidden="true" className="size-4 text-primary" />
        <span className="flex-1">
          Buy from <strong>{draft.buyFrom.label}</strong>
        </span>
        <button
          type="button"
          aria-label="Let the agent buy anywhere"
          onClick={() => setDraft({ buyFrom: null })}
          className="flex size-11 items-center justify-center rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        >
          <X aria-hidden="true" className="size-4" />
        </button>
      </div>
    );
  }

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="flex min-h-11 items-center gap-2 text-left text-sm font-medium text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
      >
        <Store aria-hidden="true" className="size-4" />
        Buy from a specific place? (optional)
      </button>
    );
  }

  return (
    <div className="relative flex flex-col gap-1">
      <label htmlFor="buy-from-search" className="text-[13px] font-medium text-muted">
        Shop, market or street to buy from
      </label>
      <div className="relative">
        <Search aria-hidden="true" className="pointer-events-none absolute top-1/2 left-4 size-5 -translate-y-1/2 text-muted" />
        <input
          id="buy-from-search"
          type="search"
          autoFocus
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="e.g. Akpan Andem Market"
          autoComplete="off"
          role="combobox"
          aria-expanded={Boolean(results.data?.length)}
          aria-controls="buy-from-results"
          className="min-h-11 w-full rounded-full bg-card py-3 pr-4 pl-11 text-base shadow-[0_1px_3px_rgba(23,32,27,0.10)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        />
      </div>
      {q.trim().length >= 2 && results.data ? (
        <ul id="buy-from-results" role="listbox" className="z-40 max-h-[40dvh] overflow-y-auto rounded-2xl bg-card shadow-lg">
          {results.data.length ? (
            results.data.map((p) => (
              <li key={`${p.name}-${p.lat}`} role="option" aria-selected={false}>
                <button
                  type="button"
                  className="flex min-h-11 w-full items-center gap-2 px-4 py-2 text-left text-sm hover:bg-ground"
                  onClick={() => {
                    setDraft({ buyFrom: { label: p.name.slice(0, 120), lat: p.lat, lng: p.lng, place_id: null } });
                    setQ("");
                    setOpen(false);
                  }}
                >
                  <MapPin aria-hidden="true" className="size-4 text-primary" />
                  <span className="flex-1">{p.name}</span>
                </button>
              </li>
            ))
          ) : (
            <li className="px-4 py-3 text-sm text-muted">No match. Leave it out and your agent buys where the price is right.</li>
          )}
        </ul>
      ) : null}
      <button type="button" onClick={() => setOpen(false)} className="self-start text-sm text-muted min-h-11">
        Never mind, buy anywhere
      </button>
    </div>
  );
}
