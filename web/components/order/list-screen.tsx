"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { use, useEffect, useId, useRef, useState } from "react";
import { browser } from "react-dom";

import { Notice, SampleTag, Section, StepHeader, StickyFooter } from "@/components/order/parts";
import { VoiceRecorder } from "@/components/order/voice-recorder";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { ParsedRow } from "@/lib/api/types";
import { formatNaira, parseNairaInput } from "@/lib/money";
import {
  ApiError,
  createOrder,
  estimateItems,
  getConfig,
  getCurrentOrder,
  parseText,
  parseVoice,
  searchItems,
  settleParse,
  updateOrder,
} from "@/lib/order/api";
import { basketKobo, newItemKey, setDraft, toDetails, useDraft, type DraftItem } from "@/lib/order/draft";
import { cn } from "@/lib/utils";

function fromRow(row: ParsedRow): DraftItem {
  const priced = row.matched && row.unit_price_kobo !== null && row.reason === null;
  const mode = row.cap_kobo !== null || !priced ? "spend" : "quantity";
  return {
    key: newItemKey(),
    text: row.line,
    name: row.name,
    itemId: row.matched ? (row.item_id ?? null) : null,
    unit: row.unit,
    unitPriceKobo: row.unit_price_kobo,
    mode,
    capKobo: row.cap_kobo,
    quantity: row.quantity_milli ? row.quantity_milli / 1000 : 1,
    estKobo: row.est_kobo,
    isSample: row.is_sample,
  };
}

export function ListScreen() {
  use(browser("The order list is kept in this browser tab."));
  const router = useRouter();
  const draft = useDraft();
  const config = useQuery({ queryKey: ["config"], queryFn: getConfig });
  const current = useQuery({ queryKey: ["order", "current"], queryFn: getCurrentOrder, retry: false });
  const marketName =
    config.data?.markets.find((m) => m.slug === draft.market)?.name.replace(/ Market$/, "") ?? "the market";

  useEffect(() => {
    if (!draft.delivery) router.replace("/order");
  }, [draft.delivery, router]);

  useEstimates(draft.items, draft.market);

  const total = basketKobo(draft.items);
  const minimum = config.data?.min_basket_kobo ?? 500_000;
  const maxItems = config.data?.max_items ?? 40;
  const missingCap = draft.items.some((i) => i.mode === "spend" && !i.capKobo);
  const problems = [
    draft.items.length === 0 ? "Add at least one item" : null,
    missingCap ? "Set how much to spend on each item marked below" : null,
    total < minimum && draft.items.length > 0 ? `The minimum food budget is ${formatNaira(minimum)}` : null,
    draft.items.length > maxItems ? `At most ${maxItems} items per order` : null,
  ].filter(Boolean) as string[];

  const submit = useMutation({
    mutationFn: () =>
      current.data?.status === "quoted" ? updateOrder({ details: toDetails(draft) }) : createOrder(toDetails(draft), draft.runType),
    onSuccess: () => router.push("/order/choose"),
  });

  function addItems(items: DraftItem[]) {
    setDraft((d) => ({ items: [...d.items, ...items] }));
  }

  function patchItem(key: string, change: Partial<DraftItem>) {
    setDraft((d) => ({ items: d.items.map((i) => (i.key === key ? { ...i, ...change } : i)) }));
  }

  return (
    <>
      <StepHeader step={2} title={`What should we buy at ${marketName}?`} intro="Add items one by one, or paste the list you'd send a friend." />

      <AddItem market={draft.market} onAdd={(item) => addItems([item])} />

      <PasteList market={draft.market} onParsed={(rows) => addItems(rows.map(fromRow))} />

      {config.data?.voice_enabled ? (
        <VoiceNote market={draft.market} maxSeconds={config.data.voice_max_seconds} onParsed={(rows) => addItems(rows.map(fromRow))} />
      ) : null}

      <Section title={`Your list · ${draft.items.length} item${draft.items.length === 1 ? "" : "s"}`}>
        {draft.items.length === 0 ? <p className="text-sm text-muted">Nothing yet.</p> : null}
        <ul className="space-y-3">
          {draft.items.map((item) => (
            <ItemRow
              key={item.key}
              item={item}
              onChange={(change) => patchItem(item.key, change)}
              onRemove={() => setDraft((d) => ({ items: d.items.filter((i) => i.key !== item.key) }))}
            />
          ))}
        </ul>
        <details className="mt-4 rounded-card border border-line bg-card p-3 text-sm text-ink">
          <summary className="cursor-pointer font-medium">Spend up to or quantity?</summary>
          <p className="mt-2 text-muted">
            Spend up to: the agent buys the best portion for that amount. Quantity: we price it from this week&apos;s market
            prices plus a small buffer. If it costs more, we ask you first.
          </p>
        </details>
      </Section>

      {submit.isError ? (
        <div className="mb-4">
          <Notice tone="critical">{submit.error instanceof ApiError ? submit.error.message : "Please try again."}</Notice>
        </div>
      ) : null}

      <StickyFooter amount={total} caption={problems[0] ?? `Food budget · ${draft.items.length} items · minimum ${formatNaira(minimum)}`}>
        <Button className="h-11 px-6" disabled={problems.length > 0 || submit.isPending} onClick={() => submit.mutate()}>
          {submit.isPending ? "Pricing…" : "Next"}
        </Button>
      </StickyFooter>
    </>
  );
}

/** Keep each quantity item's estimate in step with its quantity (priced by the server). */
function useEstimates(items: DraftItem[], market: string) {
  const wanted = items
    .filter((i) => i.mode === "quantity" && i.itemId)
    .map((i) => ({ key: i.key, item_id: i.itemId as string, quantity_milli: Math.round(i.quantity * 1000) }));
  const signature = JSON.stringify([market, wanted.map((w) => [w.item_id, w.quantity_milli])]);
  const last = useRef("");
  useEffect(() => {
    if (wanted.length === 0 || signature === last.current) return;
    const timer = setTimeout(() => {
      last.current = signature;
      estimateItems(market, wanted.map(({ item_id, quantity_milli }) => ({ item_id, quantity_milli })))
        .then((estimates) => {
          setDraft((d) => ({
            items: d.items.map((item) => {
              const at = wanted.findIndex((w) => w.key === item.key);
              if (at < 0 || item.mode !== "quantity") return item;
              const e = estimates[at];
              return { ...item, estKobo: e?.est_kobo ?? null, unitPriceKobo: e?.unit_price_kobo ?? item.unitPriceKobo };
            }),
          }));
        })
        .catch(() => {
          last.current = "";
        });
    }, 300);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed by the signature
  }, [signature]);
}

function AddItem({ market, onAdd }: { market: string; onAdd: (item: DraftItem) => void }) {
  const id = useId();
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setDebounced(q.trim()), 200);
    return () => clearTimeout(t);
  }, [q]);
  const results = useQuery({
    queryKey: ["catalog", debounced, market],
    queryFn: () => searchItems(debounced, market),
    enabled: debounced.length >= 2,
  });

  function add(item: DraftItem) {
    onAdd(item);
    setQ("");
    setDebounced("");
  }

  return (
    <Section>
      <Label htmlFor={id}>Add an item</Label>
      <Input
        id={id}
        className="mt-1 h-11"
        placeholder="e.g. crayfish"
        value={q}
        autoComplete="off"
        onChange={(e) => setQ(e.target.value)}
        aria-controls={debounced.length >= 2 ? `${id}-results` : undefined}
      />
      {debounced.length >= 2 ? (
        <ul id={`${id}-results`} className="mt-2 divide-y divide-line rounded-card border border-line bg-card">
          {(results.data?.items ?? []).map((item) => (
            <li key={item.slug}>
              <button
                type="button"
                className="flex min-h-11 w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-ground"
                onClick={() =>
                  add({
                    key: newItemKey(),
                    text: item.name,
                    name: item.name,
                    itemId: item.id,
                    unit: item.unit,
                    unitPriceKobo: item.price_kobo,
                    mode: item.price_kobo ? "quantity" : "spend",
                    capKobo: null,
                    quantity: 1,
                    estKobo: null,
                    isSample: item.is_sample,
                  })
                }
              >
                <span className="text-ink">
                  {item.name} · {item.unit}
                </span>
                <span className="text-muted">
                  {item.price_kobo ? `about ${formatNaira(item.price_kobo)} / ${item.unit}` : "not priced"}
                </span>
              </button>
            </li>
          ))}
          <li>
            <button
              type="button"
              className="flex min-h-11 w-full items-center px-3 py-2 text-left text-sm text-primary hover:bg-ground"
              onClick={() =>
                add({
                  key: newItemKey(),
                  text: debounced,
                  name: debounced,
                  itemId: null,
                  unit: null,
                  unitPriceKobo: null,
                  mode: "spend",
                  capKobo: null,
                  quantity: 1,
                  estKobo: null,
                  isSample: false,
                })
              }
            >
              Add &ldquo;{debounced}&rdquo; with a spend limit
            </button>
          </li>
        </ul>
      ) : null}
    </Section>
  );
}

function PasteList({ market, onParsed }: { market: string; onParsed: (rows: ParsedRow[]) => void }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const parse = useMutation({
    mutationFn: async () => settleParse(await parseText(text, market)),
    onSuccess: (result) => {
      setText("");
      setOpen(false);
      onParsed(result.rows);
    },
  });
  return (
    <Section>
      {open ? (
        <div className="space-y-2">
          <Label htmlFor="paste">Paste a list</Label>
          <textarea
            id="paste"
            rows={6}
            maxLength={6000}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={"garri 2 paint\nugwu 1000\ntomatoes 2000"}
            className="w-full rounded-lg border border-input bg-card p-3 text-sm text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
          <div className="flex gap-2">
            <Button className="h-11 flex-1" disabled={!text.trim() || parse.isPending} onClick={() => parse.mutate()}>
              {parse.isPending ? "Working out your list…" : "Add these"}
            </Button>
            <Button variant="ghost" className="h-11" onClick={() => setOpen(false)}>
              Cancel
            </Button>
          </div>
          {parse.isError ? <Notice tone="critical">{parse.error.message}</Notice> : null}
        </div>
      ) : (
        <Button variant="outline" className="h-11 w-full" onClick={() => setOpen(true)}>
          Paste a list
        </Button>
      )}
    </Section>
  );
}

function VoiceNote({
  market,
  maxSeconds,
  onParsed,
}: {
  market: string;
  maxSeconds: number;
  onParsed: (rows: ParsedRow[]) => void;
}) {
  const upload = useMutation({
    mutationFn: async (audio: Blob) => settleParse(await parseVoice(audio, market)),
    onSuccess: (result) => onParsed(result.rows),
  });
  return (
    <Section>
      <VoiceRecorder maxSeconds={maxSeconds} disabled={upload.isPending} onRecorded={(audio) => upload.mutate(audio)} />
      <div aria-live="polite" className="mt-2">
        {upload.isPending ? <Notice>Listening to your note…</Notice> : null}
        {upload.isError ? (
          <Notice tone="warning">
            {upload.error instanceof ApiError && upload.error.status === 422
              ? "We couldn't use that voice note. Please type your list, one item per line."
              : "Voice notes aren't working just now. Please type your list."}
          </Notice>
        ) : null}
      </div>
    </Section>
  );
}

function ItemRow({ item, onChange, onRemove }: { item: DraftItem; onChange: (c: Partial<DraftItem>) => void; onRemove: () => void }) {
  const id = useId();
  const canQuantity = item.itemId !== null && item.unitPriceKobo !== null;
  const [capText, setCapText] = useState(item.capKobo ? String(item.capKobo / 100) : "");
  const needsCap = item.mode === "spend" && !item.capKobo;
  return (
    <li className={cn("rounded-card border bg-card p-3", needsCap ? "border-warning" : "border-line")}>
      <div className="flex items-start justify-between gap-2">
        <p className="font-medium text-ink">
          {item.name}
          {item.isSample ? <SampleTag /> : null}
        </p>
        <button type="button" onClick={onRemove} aria-label={`Remove ${item.name}`} className="-m-2 flex size-11 items-center justify-center text-muted hover:text-critical">
          ×
        </button>
      </div>
      {canQuantity ? (
        <div role="radiogroup" aria-label={`How to buy ${item.name}`} className="mt-2 inline-flex rounded-lg border border-line p-0.5 text-sm">
          {(["spend", "quantity"] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              role="radio"
              aria-checked={item.mode === mode}
              onClick={() => onChange({ mode })}
              className={cn("min-h-9 rounded-md px-3", item.mode === mode ? "bg-primary text-primary-foreground" : "text-ink")}
            >
              {mode === "spend" ? "Spend up to" : "Quantity"}
            </button>
          ))}
        </div>
      ) : null}
      {item.mode === "spend" ? (
        <div className="mt-2">
          <Label htmlFor={`${id}-cap`}>Max spend</Label>
          <div className="mt-1 flex items-center gap-2">
            <span className="text-muted">₦</span>
            <Input
              id={`${id}-cap`}
              inputMode="numeric"
              className="h-11"
              value={capText}
              aria-invalid={needsCap}
              aria-describedby={needsCap ? `${id}-hint` : undefined}
              onChange={(e) => {
                setCapText(e.target.value);
                onChange({ capKobo: parseNairaInput(e.target.value) });
              }}
            />
          </div>
          {!canQuantity ? (
            <p id={`${id}-hint`} className="mt-1 text-xs text-warning">
              {item.itemId ? "Priced by another unit at the market. " : "Not in our price list yet. "}Set the most you want to spend.
            </p>
          ) : null}
        </div>
      ) : (
        <div className="mt-2">
          <Label htmlFor={`${id}-qty`}>How many ({item.unit})</Label>
          <div className="mt-1 flex items-center gap-3">
            <Input
              id={`${id}-qty`}
              type="number"
              inputMode="decimal"
              min={0.5}
              step={0.5}
              className="h-11 w-24"
              value={item.quantity}
              onChange={(e) => onChange({ quantity: Math.max(0.5, Number(e.target.value) || 0.5), estKobo: null })}
            />
            <span className="text-sm text-ink" aria-live="polite">
              {item.estKobo !== null ? `about ${formatNaira(item.estKobo)}` : "pricing…"}
            </span>
          </div>
          {item.unitPriceKobo !== null ? (
            <p className="mt-1 text-xs text-muted">
              This week {formatNaira(item.unitPriceKobo)} / {item.unit} + a small buffer
            </p>
          ) : null}
        </div>
      )}
    </li>
  );
}
