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
import {
  basketKobo,
  describeQuantity,
  newItemKey,
  needsSpend,
  setDraft,
  useDraft,
  type DraftItem,
  type UnitOption,
} from "@/lib/order/draft";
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

type CatalogHit = {
  id: string;
  name: string;
  unit: string | null;
  units: Array<{ name: string; price_kobo: number | null }>;
  price_kobo: number | null;
  is_sample: boolean;
};

const unitOptions = (hit: CatalogHit): UnitOption[] => hit.units.map((u) => ({ name: u.name, priceKobo: u.price_kobo }));

function useSuggestions(query: string) {
  const draft = useDraft();
  const q = query.trim();
  return useQuery({
    queryKey: ["catalog", q.toLowerCase()],
    queryFn: () => searchItems(q, draft.delivery),
    enabled: q.length >= 2,
    staleTime: 60_000,
  });
}

/** Swap an item for another kind ("Garri, white" → "Garri, yellow"), or keep the customer's own words. */
function ChangeItem({ item, onChange, onClose }: { item: DraftItem; onChange: (patch: Partial<DraftItem>) => void; onClose: () => void }) {
  const [query, setQuery] = useState(item.name.split(",")[0] ?? item.name);
  const suggestions = useSuggestions(query);
  const hits = (suggestions.data?.items ?? []).filter((h) => h.id !== item.itemId).slice(0, 6);
  const pick = (hit: CatalogHit | null) => {
    const name = hit?.name ?? query.trim();
    if (!name) return;
    // Garri, white by the cup becomes Garri, yellow by the cup; else the new item's usual unit.
    const units = hit ? unitOptions(hit) : [];
    const unit = units.find((u) => u.name === item.unit) ?? units[0] ?? null;
    haptics.tap();
    onChange({
      name,
      text: name,
      itemId: hit?.id ?? null,
      unit: unit?.name ?? null,
      unitPriceKobo: unit?.priceKobo ?? null,
      units,
      isSample: hit?.is_sample ?? false,
      estKobo: null, // a quantity item is estimated afresh
      mode: unit?.priceKobo ? item.mode : "spend",
      // A quantity item that can't stay one ("10 cups" of something unpriced) keeps its amount in words.
      howMuch:
        item.mode === "quantity" && !unit?.priceKobo ? describeQuantity(Math.round(item.quantity * 1000), item.unit) : (item.howMuch ?? ""),
    });
    onClose();
  };
  const id = `change-${item.key}`;
  return (
    <div className="flex flex-col gap-2 rounded-[14px] bg-[#f6f5f0] p-3">
      <label htmlFor={id} className="text-xs font-semibold text-muted">
        Change {item.name} to
      </label>
      <input
        id={id}
        autoFocus
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") pick(null);
          if (e.key === "Escape") onClose();
        }}
        className={fieldClass}
      />
      {hits.length ? (
        <ul className="flex flex-wrap gap-2" aria-label={`Other kinds of ${query.trim() || "item"}`}>
          {hits.map((hit) => (
            <li key={hit.id}>
              <button type="button" className="min-h-11 rounded-full border border-line bg-card px-3 text-sm" onClick={() => pick(hit)}>
                {hit.name}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <div className="flex gap-2">
        <button type="button" className={cn(ghostClass, "flex-1")} disabled={!query.trim()} onClick={() => pick(null)}>
          Use “{query.trim() || "item"}”
        </button>
        <button type="button" className={ghostClass} onClick={onClose}>
          Cancel
        </button>
      </div>
    </div>
  );
}

const fieldClass =
  "min-h-12 w-full min-w-0 rounded-[14px] border border-line-strong bg-card px-3.5 text-base text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary";

/** How much the customer wants, in their own words, and the most to spend on it. */
function SpendFields({
  id,
  name,
  howMuch,
  capKobo,
  onChange,
}: {
  id: string;
  name: string;
  howMuch: string;
  capKobo: number | null;
  onChange: (patch: Partial<DraftItem>) => void;
}) {
  return (
    <div className="grid grid-cols-2 gap-2.5">
      <div className="flex min-w-0 flex-col gap-1">
        <label htmlFor={`${id}-qty`} className="text-xs font-semibold text-muted">
          How much <span className="font-normal">(optional)</span>
        </label>
        <input
          id={`${id}-qty`}
          aria-label={`How much ${name}`}
          maxLength={40}
          placeholder="e.g. 10 cups"
          value={howMuch}
          onChange={(e) => onChange({ howMuch: e.target.value })}
          className={fieldClass}
        />
      </div>
      <div className="flex min-w-0 flex-col gap-1">
        <label htmlFor={id} className="text-xs font-semibold text-muted">
          Spend up to
        </label>
        <input
          id={id}
          aria-label={`Most to spend on ${name}`}
          inputMode="numeric"
          placeholder="₦0"
          value={capKobo ? formatNaira(capKobo) : ""}
          onChange={(e) => onChange({ capKobo: parseNairaInput(e.target.value) })}
          className={fieldClass}
        />
      </div>
    </div>
  );
}

function ItemCard({ item, onChange, onDelete }: { item: DraftItem; onChange: (patch: Partial<DraftItem>) => void; onDelete: () => void }) {
  const swipe = useSwipe(onDelete);
  const unpriced = needsSpend(item) && item.mode === "spend" && !item.itemId;
  const canQuantity = Boolean(item.itemId && item.unitPriceKobo);
  const amount = item.mode === "spend" ? item.capKobo : item.estKobo;
  const inputId = `item-${item.key}`;
  const [changing, setChanging] = useState(false);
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
            aria-label={`Change ${item.name}`}
            aria-expanded={changing}
            onClick={() => setChanging((v) => !v)}
            className="min-h-11 rounded-full px-2 text-sm font-semibold text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          >
            Change
          </button>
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
        {changing ? <ChangeItem item={item} onChange={onChange} onClose={() => setChanging(false)} /> : null}
        {canQuantity ? (
          <div className="flex items-center gap-2.5">
            <div role="radiogroup" aria-label={`How to buy ${item.name}`} className="flex shrink-0 rounded-full bg-[#f1efe8] p-1">
              {(["spend", "quantity"] as const).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  role="radio"
                  aria-checked={item.mode === mode}
                  onClick={() => {
                    haptics.tap();
                    onChange({ mode });
                  }}
                  className={cn(
                    "min-h-11 rounded-full px-3.5 text-sm font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary",
                    item.mode === mode ? "bg-primary text-white" : "text-muted",
                  )}
                >
                  {mode === "spend" ? "Spend up to" : "Quantity"}
                </button>
              ))}
            </div>
            {item.mode === "quantity" ? (
              <>
                <label htmlFor={inputId} className="sr-only">
                  {`How many ${item.unit ?? ""} of ${item.name}`}
                </label>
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
                  {(item.units?.length ?? 0) > 1 ? (
                    <select
                      aria-label={`Unit for ${item.name}`}
                      value={item.unit ?? ""}
                      onChange={(e) => {
                        const unit = item.units?.find((u) => u.name === e.target.value);
                        if (unit) onChange({ unit: unit.name, unitPriceKobo: unit.priceKobo, estKobo: null });
                      }}
                      className="min-h-11 min-w-0 flex-1 truncate bg-transparent text-base text-ink outline-none"
                    >
                      {item.units?.map((u) => (
                        <option key={u.name} value={u.name} disabled={!u.priceKobo}>
                          {u.name}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <span className="truncate text-base text-ink">{item.unit ?? ""}</span>
                  )}
                </div>
              </>
            ) : null}
          </div>
        ) : null}
        {item.mode === "spend" ? (
          <SpendFields
            id={inputId}
            name={item.name}
            howMuch={item.howMuch ?? ""}
            capKobo={item.capKobo}
            onChange={onChange}
          />
        ) : null}
        {unpriced ? <p className="text-sm text-warning">We can&apos;t price this one yet. Set the most you want to spend.</p> : null}
        {item.isSample ? <p className="text-xs text-muted">Sample prices until launch.</p> : null}
      </div>
    </li>
  );
}

/** Name an item, say how much and the most to spend, then add it. The form stays open for the next one. */
function AddItem({ onAdd, onDone }: { onAdd: (item: DraftItem) => void; onDone: () => void }) {
  const nameRef = useRef<HTMLInputElement>(null);
  const [name, setName] = useState("");
  const [howMuch, setHowMuch] = useState("");
  const [capKobo, setCapKobo] = useState<number | null>(null);
  const [added, setAdded] = useState<string | null>(null);
  const suggestions = useSuggestions(name);
  const add = (picked?: CatalogHit) => {
    const itemName = picked?.name ?? name.trim();
    if (!itemName) return;
    // A priced catalog item is bought by quantity unless the customer already set a spend.
    const byQuantity = Boolean(picked?.price_kobo) && !capKobo;
    onAdd({
      key: newItemKey(),
      text: itemName,
      name: itemName,
      itemId: picked?.id ?? null,
      unit: picked?.unit ?? null,
      unitPriceKobo: picked?.price_kobo ?? null,
      units: picked ? unitOptions(picked) : [],
      mode: byQuantity ? "quantity" : "spend",
      capKobo: byQuantity ? null : capKobo,
      quantity: 1,
      estKobo: null,
      isSample: picked?.is_sample ?? false,
      howMuch: byQuantity ? "" : howMuch.trim(),
    });
    setAdded(itemName);
    setName("");
    setHowMuch("");
    setCapKobo(null);
    nameRef.current?.focus();
  };
  return (
    <li className="flex flex-col gap-2.5 rounded-[20px] bg-card p-4">
      <label htmlFor="new-item" className="text-sm font-semibold text-ink">
        Add an item
      </label>
      <input
        id="new-item"
        ref={nameRef}
        autoFocus
        value={name}
        onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") add();
        }}
        placeholder="e.g. onions"
        className={fieldClass}
      />
      {suggestions.data?.items.length && name.trim() ? (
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
      <SpendFields
        id="new-item-cap"
        name={name.trim() || "this item"}
        howMuch={howMuch}
        capKobo={capKobo}
        onChange={(patch) => {
          if (patch.howMuch !== undefined) setHowMuch(patch.howMuch);
          if (patch.capKobo !== undefined) setCapKobo(patch.capKobo);
        }}
      />
      <button
        type="button"
        disabled={!name.trim()}
        onClick={() => add()}
        className="flex min-h-12 w-full items-center justify-center gap-2 rounded-[14px] bg-primary px-4 text-[15px] font-semibold text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 disabled:bg-line-strong disabled:text-muted"
      >
        <Plus aria-hidden="true" className="size-4" /> Add to list
      </button>
      <div className="flex items-center justify-between gap-2">
        <p role="status" className="min-w-0 truncate text-sm text-primary">
          {added ? `Added ${added}. Add another or tap Done.` : null}
        </p>
        <button type="button" className={ghostClass} onClick={onDone}>
          {added ? "Done" : "Cancel"}
        </button>
      </div>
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
      <button type="button" className={ghostClass} onClick={onClose}>
        Cancel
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
  const pendingKey = pending.map((i) => `${i.key}:${i.quantity}:${i.unit ?? ""}`).join("|");
  useEffect(() => {
    if (!pending.length) return;
    const timer = setTimeout(() => {
      void estimateItems(
        draft.delivery,
        pending.map((i) => ({ item_id: i.itemId as string, quantity_milli: Math.round(i.quantity * 1000), unit: i.unit })),
      )
        .then((rows) => {
          // Keyed by item and unit: the same item may be on the list by the cup and by the custard bucket.
          const byKey = new Map(rows.map((r) => [`${r.item_id}:${r.unit ?? ""}`, r]));
          setDraft((d) => ({
            items: d.items.map((i) => {
              const row = byKey.get(`${i.itemId}:${i.unit ?? ""}`);
              if (i.mode !== "quantity" || !i.itemId || i.estKobo !== null || !row) return i;
              return { ...i, estKobo: row.est_kobo, unitPriceKobo: row.unit_price_kobo ?? i.unitPriceKobo };
            }),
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
              onDone={() => setAdding(false)}
              onAdd={(item) => {
                setDraft((d) => ({ items: [...d.items, item] }));
                haptics.success();
              }}
            />
          ) : null}
        </ul>
        <div className={cn("grid gap-2", adding ? "grid-cols-1" : "grid-cols-2")}>
          {adding ? null : (
            <button
              type="button"
              className="flex min-h-14 items-center justify-center gap-2 rounded-[18px] border-2 border-dashed border-line-strong text-base font-semibold text-ink"
              onClick={() => setAdding(true)}
            >
              <Plus aria-hidden="true" className="size-5" /> Add an item
            </button>
          )}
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
