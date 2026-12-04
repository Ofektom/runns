"use client";

import { useQuery } from "@tanstack/react-query";
import { Check, Mic, Plus, Trash2, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/app/bottom-sheet";
import { ConfirmButton } from "@/components/app/confirm-button";
import { StickyCta, ctaClass, ghostClass } from "@/components/app/sticky-cta";
import { TopBar } from "@/components/app/top-bar";
import { VoiceRecorder, clock } from "@/components/app/voice-recorder";
import { haptics } from "@/lib/app/haptics";
import { go } from "@/lib/app/transitions";
import { estimateItems, getConfig, searchItems } from "@/lib/order/api";
import { basketKobo, newItemKey, needsSpend, setDraft, useDraft, type DraftItem } from "@/lib/order/draft";
import { noteVoice, setNoteVoice } from "@/lib/order/note-voice";
import { formatNaira, parseNairaInput } from "@/lib/money";
import { cn } from "@/lib/utils";

const SOURCE_WORDS = { photo: "from your photo", pdf: "from your file", voice: "from your voice note", text: "" } as const;

/** Swipe left reveals Delete; the visible × button does the same for everyone. */
function useSwipe(onDelete: () => void) {
  const start = useRef<number | null>(null);
  const [dx, setDx] = useState(0);
  return {
    dx,
    handlers: {
      onPointerDown: (e: React.PointerEvent) => {
        if (e.pointerType === "mouse") return;
        start.current = e.clientX;
      },
      onPointerMove: (e: React.PointerEvent) => {
        if (start.current !== null) setDx(Math.min(0, e.clientX - start.current));
      },
      onPointerUp: () => {
        if (start.current !== null && dx < -120) {
          haptics.warn();
          onDelete();
        }
        start.current = null;
        setDx(0);
      },
      onPointerCancel: () => {
        start.current = null;
        setDx(0);
      },
    },
  };
}

function ItemCard({ item, onChange, onDelete }: { item: DraftItem; onChange: (patch: Partial<DraftItem>) => void; onDelete: () => void }) {
  const swipe = useSwipe(onDelete);
  const unpriced = needsSpend(item) && item.mode === "spend" && !item.itemId;
  const canQuantity = Boolean(item.itemId && item.unitPriceKobo);
  const amount = item.mode === "spend" ? item.capKobo : item.estKobo;
  const inputId = `item-${item.key}`;
  return (
    <li className="relative overflow-hidden rounded-[20px]">
      <div aria-hidden="true" className="absolute inset-0 flex items-center justify-end rounded-[20px] bg-critical pr-6 text-white">
        <Trash2 className="size-6" />
      </div>
      <div
        {...swipe.handlers}
        style={{ transform: swipe.dx ? `translateX(${swipe.dx}px)` : undefined }}
        className={cn(
          "relative flex touch-pan-y flex-col gap-2.5 rounded-[20px] bg-card p-4 shadow-[0_1px_2px_rgba(23,32,27,0.06)]",
          unpriced && "border-2 border-[#f2c58a]",
        )}
      >
        <div className="flex items-center gap-2">
          <h2 className="flex-1 truncate font-heading text-lg font-semibold text-ink">{item.name}</h2>
          <span className="font-heading text-lg font-semibold text-ink tabular-nums">
            {amount ? `${item.mode === "quantity" ? "≈ " : ""}${formatNaira(amount)}` : "—"}
          </span>
          <button
            type="button"
            aria-label={`Delete ${item.name}`}
            onClick={() => {
              haptics.warn();
              onDelete();
            }}
            className="-mr-2 flex size-11 items-center justify-center rounded-full text-muted hover:text-critical focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          >
            <X aria-hidden="true" className="size-5" />
          </button>
        </div>
        <div className="flex items-center gap-2.5">
          <div role="radiogroup" aria-label={`How to buy ${item.name}`} className="flex shrink-0 rounded-full bg-[#f1efe8] p-1">
            {(["spend", "quantity"] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                role="radio"
                aria-checked={item.mode === mode}
                disabled={mode === "quantity" && !canQuantity}
                onClick={() => {
                  haptics.tap();
                  onChange({ mode });
                }}
                className={cn(
                  "min-h-11 rounded-full px-3.5 text-sm font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-40",
                  item.mode === mode ? "bg-primary text-white" : "text-muted",
                )}
              >
                {mode === "spend" ? "Spend up to" : "Quantity"}
              </button>
            ))}
          </div>
          <label htmlFor={inputId} className="sr-only">
            {item.mode === "spend" ? `Most to spend on ${item.name}` : `How many ${item.unit ?? ""} of ${item.name}`}
          </label>
          {item.mode === "spend" ? (
            <input
              id={inputId}
              inputMode="numeric"
              placeholder="₦0"
              value={item.capKobo ? formatNaira(item.capKobo) : ""}
              onChange={(e) => onChange({ capKobo: parseNairaInput(e.target.value) })}
              className="min-h-12 w-full min-w-0 rounded-[14px] border border-line-strong bg-card px-3.5 text-base text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            />
          ) : (
            <div className="flex min-h-12 w-full min-w-0 items-center rounded-[14px] border border-line-strong bg-card px-3.5 focus-within:ring-2 focus-within:ring-primary">
              <input
                id={inputId}
                inputMode="decimal"
                value={String(item.quantity)}
                onChange={(e) => {
                  const q = Number(e.target.value.replace(",", "."));
                  if (Number.isFinite(q) && q > 0 && q <= 1000) onChange({ quantity: q, estKobo: null });
                }}
                className="w-12 bg-transparent text-base text-ink outline-none"
              />
              <span className="truncate text-base text-ink">{item.unit ?? ""}</span>
            </div>
          )}
        </div>
        {unpriced ? <p className="text-sm text-warning">Not in our price list yet. Set the most you want to spend.</p> : null}
        {item.isSample ? <p className="text-xs text-muted">Sample prices until launch.</p> : null}
      </div>
    </li>
  );
}

function AddItem({ onAdd, onCancel }: { onAdd: (item: DraftItem) => void; onCancel: () => void }) {
  const draft = useDraft();
  const [name, setName] = useState("");
  const suggestions = useQuery({
    queryKey: ["catalog", name.trim().toLowerCase()],
    queryFn: () => searchItems(name.trim(), draft.delivery),
    enabled: name.trim().length >= 2,
    staleTime: 60_000,
  });
  const add = (picked?: { id: string; name: string; unit: string; price_kobo: number | null; is_sample: boolean }) => {
    onAdd({
      key: newItemKey(),
      text: picked?.name ?? name.trim(),
      name: picked?.name ?? name.trim(),
      itemId: picked?.id ?? null,
      unit: picked?.unit ?? null,
      unitPriceKobo: picked?.price_kobo ?? null,
      mode: picked?.price_kobo ? "quantity" : "spend",
      capKobo: null,
      quantity: 1,
      estKobo: null,
      isSample: picked?.is_sample ?? false,
    });
  };
  return (
    <li className="flex flex-col gap-2 rounded-[20px] bg-card p-4">
      <label htmlFor="new-item" className="text-sm font-semibold text-ink">
        Add an item
      </label>
      <div className="flex gap-2">
        <input
          id="new-item"
          autoFocus
          value={name}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && name.trim() && add()}
          placeholder="e.g. onions"
          className="min-h-12 flex-1 rounded-[14px] border border-line-strong px-3.5 text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        />
        <button type="button" className={ghostClass} onClick={onCancel}>
          Cancel
        </button>
      </div>
      {suggestions.data?.items.length ? (
        <ul className="flex flex-wrap gap-2" aria-label="Suggestions">
          {suggestions.data.items.slice(0, 5).map((s) => (
            <li key={s.id}>
              <button type="button" className="min-h-11 rounded-full border border-line px-3 text-sm" onClick={() => add(s)}>
                {s.name}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <button type="button" className={ghostClass} disabled={!name.trim()} onClick={() => add()}>
        <Check aria-hidden="true" className="size-4" /> Add “{name.trim() || "item"}”
      </button>
    </li>
  );
}

function NoteSheet({ onClose, maxSeconds }: { onClose: () => void; maxSeconds: number }) {
  const draft = useDraft();
  const [text, setText] = useState(draft.note);
  const [voice, setVoice] = useState(noteVoice());
  return (
    <BottomSheet modal title="Note for your agent" onClose={onClose}>
      <h2 className="font-heading text-xl font-semibold text-ink">Note for your agent</h2>
      <p className="text-sm text-muted">A preferred seller, the ripeness you like, anything that helps. It opens your chat with the agent.</p>
      <label htmlFor="agent-note" className="sr-only">
        Note for your agent
      </label>
      <textarea
        id="agent-note"
        rows={3}
        maxLength={500}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="e.g. Buy the tomatoes from Mama Ekaette's stall"
        className="rounded-[14px] border border-line-strong p-3 text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
      />
      {voice ? (
        <div className="flex items-center gap-2 rounded-[14px] bg-mint px-3 py-2 text-sm">
          <Mic aria-hidden="true" className="size-4 text-primary" />
          <span className="flex-1">Voice note · {clock(voice.seconds)}</span>
          <button type="button" className="min-h-11 px-2 font-semibold text-critical" onClick={() => setVoice(null)}>
            Remove
          </button>
        </div>
      ) : (
        <VoiceRecorder variant="row" label="Record a voice note" maxSeconds={maxSeconds} onRecorded={(audio, seconds) => setVoice({ audio, seconds })} />
      )}
      <button
        type="button"
        className={ctaClass}
        onClick={() => {
          setNoteVoice(voice?.audio ?? null, voice?.seconds ?? 0);
          setDraft({ note: text.trim(), noteVoice: Boolean(voice) });
          haptics.success();
          onClose();
        }}
      >
        Save note
      </button>
    </BottomSheet>
  );
}

/** customer-items: step 1, "We read your list". */
export function ItemsScreen() {
  const router = useRouter();
  const draft = useDraft();
  const [adding, setAdding] = useState(false);
  const [noteOpen, setNoteOpen] = useState(false);
  const config = useQuery({ queryKey: ["config"], queryFn: getConfig, staleTime: 300_000 });

  // Quantity items get the server's estimate (price near the delivery spot + buffer).
  const pending = draft.items.filter((i) => i.mode === "quantity" && i.itemId && i.estKobo === null);
  const pendingKey = pending.map((i) => `${i.key}:${i.quantity}`).join("|");
  useEffect(() => {
    if (!pending.length) return;
    const timer = setTimeout(() => {
      void estimateItems(
        draft.delivery,
        pending.map((i) => ({ item_id: i.itemId as string, quantity_milli: Math.round(i.quantity * 1000) })),
      )
        .then((rows) => {
          const byId = new Map(rows.map((r) => [r.item_id, r]));
          setDraft((d) => ({
            items: d.items.map((i) =>
              i.mode === "quantity" && i.itemId && i.estKobo === null && byId.has(i.itemId)
                ? { ...i, estKobo: byId.get(i.itemId)?.est_kobo ?? null, unitPriceKobo: byId.get(i.itemId)?.unit_price_kobo ?? i.unitPriceKobo }
                : i,
            ),
          }));
        })
        .catch(() => undefined);
    }, 400);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on the items that need estimates
  }, [pendingKey]);

  useEffect(() => {
    if (!draft.items.length && !adding) {
      const t = setTimeout(() => go(router, "/order", "back", true), 0);
      return () => clearTimeout(t);
    }
  }, [draft.items.length, adding, router]);

  const update = (key: string, patch: Partial<DraftItem>) =>
    setDraft((d) => ({ items: d.items.map((i) => (i.key === key ? { ...i, ...patch } : i)) }));
  const remove = (key: string) => setDraft((d) => ({ items: d.items.filter((i) => i.key !== key) }));

  const basket = basketKobo(draft.items);
  const minimum = config.data?.min_basket_kobo ?? 500_000;
  const blocked = draft.items.some(needsSpend);
  const source = SOURCE_WORDS[draft.readSource ?? "text"];

  return (
    <>
      <TopBar title="Your list" back="/order" step={1} />
      <main id="app-main" className="flex flex-1 flex-col gap-3 px-4 pb-4">
        <p role="status" className="flex items-start gap-2 rounded-[18px] bg-success-bg px-4 py-3 text-[15px] text-ink">
          <Check aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-primary" />
          <span>
            <strong className="text-primary">
              We read {draft.items.length} item{draft.items.length === 1 ? "" : "s"}
            </strong>{" "}
            {source}. Prices are from markets near you.
          </span>
        </p>
        <div className="-my-1 flex justify-end">
          <ConfirmButton confirm="Clear the whole list?" onConfirm={() => setDraft({ listText: "", items: [], readSource: null })}>
            Clear list
          </ConfirmButton>
        </div>
        <ul className="flex flex-col gap-3" aria-label="Your items">
          {draft.items.map((item) => (
            <ItemCard key={item.key} item={item} onChange={(patch) => update(item.key, patch)} onDelete={() => remove(item.key)} />
          ))}
          {adding ? (
            <AddItem
              onCancel={() => setAdding(false)}
              onAdd={(item) => {
                setDraft((d) => ({ items: [...d.items, item] }));
                setAdding(false);
                haptics.success();
              }}
            />
          ) : null}
        </ul>
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            className="flex min-h-14 items-center justify-center gap-2 rounded-[18px] border-2 border-dashed border-line-strong text-base font-semibold text-ink"
            onClick={() => setAdding(true)}
          >
            <Plus aria-hidden="true" className="size-5" /> Add an item
          </button>
          <button
            type="button"
            className="flex min-h-14 items-center justify-center gap-2 rounded-[18px] border border-mint-line bg-mint text-base font-semibold text-primary"
            onClick={() => setNoteOpen(true)}
          >
            <Mic aria-hidden="true" className="size-5" /> {draft.note || draft.noteVoice ? "Note added" : "Note for agent"}
          </button>
        </div>
      </main>
      <StickyCta
        summary={
          <div className="flex items-end justify-between gap-3">
            <div>
              <p className="text-sm text-muted">
                Shopping budget · {draft.items.length} item{draft.items.length === 1 ? "" : "s"}
              </p>
              <p className="font-heading text-[30px] leading-tight font-semibold text-ink tabular-nums" aria-live="polite">
                ≈ {formatNaira(basket)}
              </p>
            </div>
            <p className={cn("pb-1 text-sm", basket < minimum ? "font-semibold text-warning" : "text-muted")}>
              Minimum {formatNaira(minimum)}
            </p>
          </div>
        }
      >
        <button
          type="button"
          className={ctaClass}
          disabled={!draft.items.length || blocked || basket < minimum}
          onClick={() => {
            haptics.tap();
            go(router, "/order/location");
          }}
        >
          Set delivery location
        </button>
        {blocked ? <p className="mt-2 text-center text-xs text-warning">Set the most to spend on each highlighted item.</p> : null}
        {!blocked && basket < minimum ? (
          <p className="mt-2 text-center text-xs text-warning">Add {formatNaira(minimum - basket)} more to reach the minimum.</p>
        ) : null}
      </StickyCta>
      {noteOpen ? <NoteSheet maxSeconds={config.data?.note_voice_max_seconds ?? 60} onClose={() => setNoteOpen(false)} /> : null}
    </>
  );
}
