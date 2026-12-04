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
  byIndexQuantity,
  itemBudgetKobo,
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
const words = (text: string) => text.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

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

/** The item linked to a price-list entry, keeping its amounts. A typed unit picks the matching unit
 * ("custard" is the custard bucket); null when the item isn't sold in the unit typed (never converted). */
function linkTo(item: DraftItem, hit: CatalogHit, keepUnit: boolean): DraftItem | null {
  const units = unitOptions(hit);
  const typed = item.unit ? words(item.unit).replace(/s$/, "") : "";
  const unit = (typed && units.find((u) => words(u.name) === typed || words(u.name).startsWith(typed))) || null;
  if (!unit && typed && item.mode === "quantity" && !keepUnit) return null;
  const chosen = unit ?? units[0] ?? null;
  return {
    ...item,
    name: hit.name,
    text: hit.name,
    itemId: hit.id,
    units,
    unit: chosen?.name ?? null,
    unitPriceKobo: chosen?.priceKobo ?? null,
    isSample: hit.is_sample,
    estKobo: null, // estimated afresh once on the list
  };
}

const fieldClass =
  "min-h-12 w-full min-w-0 rounded-[14px] border border-line-strong bg-card px-3.5 text-base text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary";
const labelClass = "text-xs font-semibold text-muted";

/** Spend up to or Quantity, and the amounts for the way chosen. The same on every item card and in
 * the add/edit form. A quantity of something we can't price also needs the most to spend. */
function BuyFields({ id, item, onChange }: { id: string; item: DraftItem; onChange: (patch: Partial<DraftItem>) => void }) {
  const name = item.name.trim() || "this item";
  const spendField = (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={`${id}-cap`} className={labelClass}>
        Spend up to
      </label>
      <input
        id={`${id}-cap`}
        aria-label={`Most to spend on ${name}`}
        inputMode="numeric"
        placeholder="₦0"
        value={item.capKobo ? formatNaira(item.capKobo) : ""}
        onChange={(e) => onChange({ capKobo: parseNairaInput(e.target.value) })}
        className={fieldClass}
      />
    </div>
  );
  return (
    <div className="flex flex-col gap-2.5">
      <div role="radiogroup" aria-label={`How to buy ${name}`} className="flex self-start rounded-full bg-[#f1efe8] p-1">
        {(["spend", "quantity"] as const).map((mode) => (
          <button
            key={mode}
            type="button"
            role="radio"
            aria-checked={item.mode === mode}
            onClick={() => {
              haptics.tap();
              onChange({ mode, estKobo: null });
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
      {item.mode === "spend" ? (
        <div className="grid grid-cols-2 gap-2.5">
          <div className="flex min-w-0 flex-col gap-1">
            <label htmlFor={`${id}-howmuch`} className={labelClass}>
              How much <span className="font-normal">(optional)</span>
            </label>
            <input
              id={`${id}-howmuch`}
              aria-label={`How much ${name}`}
              maxLength={40}
              placeholder="e.g. 10 cups"
              value={item.howMuch ?? ""}
              onChange={(e) => onChange({ howMuch: e.target.value })}
              className={fieldClass}
            />
          </div>
          {spendField}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-2.5">
            <div className="flex min-w-0 flex-col gap-1">
              <label htmlFor={`${id}-qty`} className={labelClass}>
                How many
              </label>
              <input
                id={`${id}-qty`}
                aria-label={`How many ${name}`}
                inputMode="decimal"
                value={String(item.quantity)}
                onChange={(e) => {
                  const q = Number(e.target.value.replace(",", "."));
                  if (Number.isFinite(q) && q > 0 && q <= 1000) onChange({ quantity: q, estKobo: null });
                }}
                className={fieldClass}
              />
            </div>
            <div className="flex min-w-0 flex-col gap-1">
              <label htmlFor={`${id}-unit`} className={labelClass}>
                Unit
              </label>
              {item.itemId && item.units?.length ? (
                <select
                  id={`${id}-unit`}
                  aria-label={`Unit for ${name}`}
                  value={item.unit ?? ""}
                  onChange={(e) => {
                    const unit = item.units?.find((u) => u.name === e.target.value);
                    if (unit) onChange({ unit: unit.name, unitPriceKobo: unit.priceKobo, estKobo: null });
                  }}
                  className={fieldClass}
                >
                  {item.units.map((u) => (
                    <option key={u.name} value={u.name} disabled={!u.priceKobo}>
                      {u.name}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  id={`${id}-unit`}
                  aria-label={`Unit for ${name}`}
                  maxLength={40}
                  placeholder="e.g. cups"
                  value={item.unit ?? ""}
                  onChange={(e) => onChange({ unit: e.target.value || null })}
                  className={fieldClass}
                />
              )}
            </div>
          </div>
          {item.itemId ? null : spendField}
        </>
      )}
    </div>
  );
}

const BLANK: Omit<DraftItem, "key"> = {
  text: "",
  name: "",
  itemId: null,
  unit: null,
  unitPriceKobo: null,
  units: [],
  mode: "spend",
  capKobo: null,
  quantity: 1,
  estKobo: null,
  isSample: false,
  howMuch: "",
};

/** Add or edit an item: name it (a price-list suggestion links its prices and units), choose Spend
 * up to or Quantity, then confirm. Only then does it join the list as an ordinary item card. */
function ItemEditor({ initial, onSave, onCancel }: { initial?: DraftItem; onSave: (item: DraftItem) => void; onCancel: () => void }) {
  const [item, setItem] = useState<DraftItem>(() => initial ?? { ...BLANK, key: newItemKey() });
  const [query, setQuery] = useState(initial?.name ?? "");
  const suggestions = useSuggestions(query);
  const hits = query.trim() ? (suggestions.data?.items ?? []).slice(0, 5) : [];
  const id = `edit-${item.key}`;
  const update = (patch: Partial<DraftItem>) => setItem((i) => ({ ...i, ...patch }));

  const pick = (hit: CatalogHit) => {
    haptics.tap();
    setQuery(hit.name);
    setItem((i) => linkTo(i, hit, true) ?? i);
  };
  const save = () => {
    const name = query.trim();
    if (!name) return;
    let final: DraftItem = { ...item, name, text: item.itemId ? item.text : name };
    // "Garri" typed and not picked: the first suggestion that starts with it ("Garri, white").
    const top = hits[0];
    if (!final.itemId && top && words(top.name).startsWith(words(name))) final = linkTo(final, top, false) ?? final;
    onSave(final);
  };
  return (
    <li className="flex flex-col gap-3 rounded-[20px] bg-card p-4 ring-2 ring-primary">
      <label htmlFor={`${id}-name`} className="text-sm font-semibold text-ink">
        {initial ? "Edit item" : "Add an item"}
      </label>
      <input
        id={`${id}-name`}
        aria-label="Item name"
        autoFocus
        maxLength={160}
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          // Typing a new name unlinks the price-list item (its prices and units).
          setItem((i) => (i.itemId ? { ...i, itemId: null, units: [], unitPriceKobo: null, estKobo: null, isSample: false } : i));
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter") save();
          if (e.key === "Escape") onCancel();
        }}
        placeholder="e.g. onions"
        className={fieldClass}
      />
      {hits.length ? (
        <ul className="flex flex-wrap gap-2" aria-label="Suggestions">
          {hits.map((hit) => (
            <li key={hit.id}>
              <button
                type="button"
                aria-pressed={hit.id === item.itemId}
                className="min-h-11 rounded-full border border-line px-3 text-sm aria-pressed:border-primary aria-pressed:bg-primary aria-pressed:text-white"
                onClick={() => pick(hit)}
              >
                {hit.name}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <BuyFields id={id} item={{ ...item, name: query }} onChange={update} />
      <div className="flex gap-2">
        <button
          type="button"
          disabled={!query.trim()}
          onClick={save}
          className="flex min-h-12 flex-1 items-center justify-center gap-2 rounded-[14px] bg-primary px-4 text-[15px] font-semibold text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 disabled:bg-line-strong disabled:text-muted"
        >
          <Check aria-hidden="true" className="size-4" /> {initial ? "Save" : "Add to list"}
        </button>
        <button type="button" className={ghostClass} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </li>
  );
}

function ItemCard({ item, onChange, onDelete }: { item: DraftItem; onChange: (patch: Partial<DraftItem>) => void; onDelete: () => void }) {
  const swipe = useSwipe(onDelete);
  const [editing, setEditing] = useState(false);
  if (editing) {
    return (
      <ItemEditor
        initial={item}
        onSave={(next) => {
          onChange(next);
          setEditing(false);
          haptics.success();
        }}
        onCancel={() => setEditing(false)}
      />
    );
  }
  const fromIndex = byIndexQuantity(item);
  const wantsSpend = !fromIndex && !item.capKobo;
  const amount = itemBudgetKobo(item);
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
          wantsSpend && "border-2 border-[#f2c58a]",
        )}
      >
        <div className="flex items-center gap-2">
          <h2 className="flex-1 truncate font-heading text-lg font-semibold text-ink">{item.name}</h2>
          <span className="font-heading text-lg font-semibold text-ink tabular-nums">
            {amount ? `${fromIndex ? "≈ " : ""}${formatNaira(amount)}` : "—"}
          </span>
          <button
            type="button"
            aria-label={`Edit ${item.name}`}
            onClick={() => setEditing(true)}
            className="min-h-11 rounded-full px-2 text-sm font-semibold text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          >
            Edit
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
        <BuyFields id={`item-${item.key}`} item={item} onChange={onChange} />
        {wantsSpend ? (
          <p className="text-sm text-warning">
            {item.itemId ? "Set the most you want to spend." : "We can't price this one yet. Set the most you want to spend."}
          </p>
        ) : null}
        {fromIndex && item.estKobo === null && item.unitPriceKobo === null ? (
          <p className="text-sm text-warning">No price for this unit yet. Choose Spend up to.</p>
        ) : null}
        {item.isSample ? <p className="text-xs text-muted">Sample prices until launch.</p> : null}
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
            <ItemEditor
              onCancel={() => setAdding(false)}
              onSave={(item) => {
                setDraft((d) => ({ items: [...d.items, item] }));
                setAdding(false);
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
