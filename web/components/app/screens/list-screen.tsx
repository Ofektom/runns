"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LocateFixed, MapPin, Paperclip, Plus, ScanLine } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ConfirmButton } from "@/components/app/confirm-button";
import { BuyFrom } from "@/components/app/screens/buy-from";
import { ctaClass, chipClass } from "@/components/app/sticky-cta";
import { useReadList, readProblem } from "@/components/app/screens/use-read-list";
import { VoiceRecorder } from "@/components/app/voice-recorder";
import { Slang } from "@/components/brand/slang";
import { WhatsAppButton } from "@/components/brand/whatsapp-button";
import { Wordmark } from "@/components/brand/wordmark";
import { haptics } from "@/lib/app/haptics";
import { go } from "@/lib/app/transitions";
import { formatNaira } from "@/lib/money";
import { discardOrder, getConfig, getCurrentOrder, getPopular, resolveLocation } from "@/lib/order/api";
import { basketKobo, clearDraft, draftTouched, getDraft, hasProgress, resumePath, setDraft, useDraft } from "@/lib/order/draft";
import { setNoteVoice } from "@/lib/order/note-voice";

export const LIST_FILE_TYPES = "image/jpeg,image/png,image/webp,image/heic,image/heif,application/pdf";
export const MAX_FILE_BYTES = 10 * 1024 * 1024;

/** Ask for the device's location (only after the customer taps, or when already allowed). */
export function locateDevice(maximumAge = 60_000): Promise<{ lat: number; lng: number }> {
  return new Promise((resolve, reject) => {
    if (!("geolocation" in navigator)) return reject(new Error("unsupported"));
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lat: p.coords.latitude, lng: p.coords.longitude }),
      reject,
      { enableHighAccuracy: true, timeout: 12_000, maximumAge },
    );
  });
}

async function locationAllowed(): Promise<boolean> {
  try {
    const status = await navigator.permissions.query({ name: "geolocation" as PermissionName });
    return status.state === "granted";
  } catch {
    return false;
  }
}

/** Opening the app with an unfinished order: continue where you stopped, or start again. */
function UnfinishedOrder({ onDone }: { onDone: () => void }) {
  const router = useRouter();
  const client = useQueryClient();
  const draft = useDraft();
  const [busy, setBusy] = useState(false);
  const count = draft.items.length;
  const budget = basketKobo(draft.items);

  const resume = async () => {
    setBusy(true);
    haptics.tap();
    const open = await getCurrentOrder().then(
      () => true,
      () => false,
    );
    const path = resumePath(getDraft(), open);
    setBusy(false);
    onDone();
    if (path !== "/order") go(router, path);
  };
  const startAgain = async () => {
    setBusy(true);
    await discardOrder().catch(() => undefined); // the device copy is cleared either way
    clearDraft();
    setNoteVoice(null);
    client.removeQueries({ queryKey: ["order"] });
    setBusy(false);
    onDone();
  };

  return (
    <section aria-label="Your unfinished order" className="flex flex-col gap-3 rounded-[20px] border border-line-strong bg-card p-3.5">
      <div>
        <p className="font-semibold text-ink">You have an order you didn&apos;t finish</p>
        <p className="text-sm text-muted">
          {count ? `${count} item${count === 1 ? "" : "s"}` : "Your list"}
          {budget ? ` · shopping budget ${formatNaira(budget)}` : ""}
        </p>
      </div>
      <div className="flex items-center gap-2">
        <button type="button" className={`${ctaClass} flex-1`} disabled={busy} onClick={() => void resume()}>
          Continue where I stopped
        </button>
        <ConfirmButton confirm="Discard it?" disabled={busy} onConfirm={() => void startAgain()}>
          Start a new order
        </ConfirmButton>
      </div>
    </section>
  );
}

/** customer-home: step 1, "Your list". */
export function ListScreen() {
  const router = useRouter();
  const draft = useDraft();
  const read = useReadList();
  const file = useRef<HTMLInputElement>(null);
  const text = useRef<HTMLTextAreaElement>(null);
  const [locating, setLocating] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  // Shown when the app opens on an unfinished order (not when coming Back mid-flow).
  const [unfinished, setUnfinished] = useState(false);
  useEffect(() => {
    if (draftTouched() || !hasProgress(getDraft())) return;
    const t = setTimeout(() => setUnfinished(true), 0);
    return () => clearTimeout(t);
  }, []);
  const config = useQuery({ queryKey: ["config"], queryFn: getConfig, staleTime: 300_000 });
  const popular = useQuery({
    queryKey: ["popular", draft.delivery?.lat.toFixed(3), draft.delivery?.lng.toFixed(3)],
    queryFn: () => getPopular(draft.delivery),
    staleTime: 300_000,
  });

  async function locateMe() {
    setLocating(true);
    try {
      const at = await locateDevice();
      const where = await resolveLocation(at.lat, at.lng).catch(() => null);
      setDraft({
        delivery: { ...at, landmark: draft.delivery?.landmark ?? "", label: where?.place ?? null },
        deliveryFrom: "device",
      });
    } catch {
      // denied or unavailable: the location step lets them place the pin by hand
    } finally {
      setLocating(false);
    }
  }

  // Location comes first: when the phone already allows it, fill "Delivering to" at once.
  useEffect(() => {
    if (draft.delivery) return;
    let cancelled = false;
    void locationAllowed().then((ok) => {
      if (ok && !cancelled) void locateMe();
    });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, on arrival
  }, []);

  // "Type it instead" from the scan screen focuses the list.
  useEffect(() => {
    if (window.location.hash === "#type") text.current?.focus();
  }, []);

  const problem = read.isError ? readProblem(read.error) : null;
  const addChip = (name: string) => {
    haptics.tap();
    setDraft((d) => ({ listText: d.listText && !d.listText.endsWith("\n") ? `${d.listText}\n${name} ` : `${d.listText}${name} ` }));
    text.current?.focus();
  };

  return (
    <>
      <header className="safe-top flex min-h-[60px] items-center gap-2 px-4 py-2.5">
        <Wordmark size={28} />
        <span className="flex-1" />
        <Link
          href="/order/find"
          className="flex min-h-11 items-center rounded-full px-3 text-sm font-semibold text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        >
          Your orders
        </Link>
        <WhatsAppButton size={26} />
      </header>
      <main id="app-main" className="flex flex-1 flex-col gap-[18px] px-4 pt-1.5 pb-4">
        <div className="flex flex-col gap-1.5">
          <h1 className="font-heading text-[26px] leading-[1.15] font-semibold tracking-tight text-ink">
            Your market <Slang>runs</Slang>,<br />
            done for you
          </h1>
          <p className="text-sm leading-relaxed text-muted">Give us your list. A verified agent shops it and brings it to your gate.</p>
        </div>

        {unfinished ? <UnfinishedOrder onDone={() => setUnfinished(false)} /> : null}

        {draft.delivery ? (
          <Link
            href="/order/location?back=/order"
            className="flex items-center gap-2.5 rounded-2xl bg-card px-3.5 py-2.5 shadow-[0_1px_2px_rgba(23,32,27,0.06)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          >
            <MapPin aria-hidden="true" className="size-5 text-primary" />
            <span className="flex min-w-0 flex-1 flex-col">
              <span className="text-xs font-medium text-muted">
                Delivering to{draft.deliveryFrom === "device" ? " · from your location" : ""}
              </span>
              <strong className="truncate text-sm text-ink">{draft.delivery.label ?? "Your pinned spot"}</strong>
            </span>
            <span className="text-[13px] font-semibold text-primary">Change</span>
          </Link>
        ) : (
          <div className="flex items-center gap-2.5 rounded-2xl bg-card px-3.5 py-2.5 shadow-[0_1px_2px_rgba(23,32,27,0.06)]">
            <MapPin aria-hidden="true" className="size-5 text-primary" />
            <span className="flex-1 text-sm text-ink">Where should we deliver?</span>
            <button type="button" className="min-h-11 px-2 text-[13px] font-semibold text-primary" disabled={locating} onClick={() => void locateMe()}>
              <LocateFixed aria-hidden="true" className="mr-1 inline size-4" />
              {locating ? "Finding you…" : "Use my location"}
            </button>
          </div>
        )}

        <section className="flex flex-col gap-3 rounded-[20px] bg-card p-3.5 shadow-[0_1px_2px_rgba(23,32,27,0.06),0_6px_20px_rgba(23,32,27,0.05)]">
          <div className="flex min-h-11 items-center justify-between gap-2">
            <label htmlFor="list" className="text-[13px] font-medium text-muted">
              Type your list
            </label>
            {hasProgress(draft) ? (
              <ConfirmButton
                confirm="Clear the whole list?"
                onConfirm={() => {
                  setDraft({ listText: "", items: [], readSource: null });
                  text.current?.focus();
                }}
              >
                Clear list
              </ConfirmButton>
            ) : null}
          </div>
          <textarea
            id="list"
            ref={text}
            rows={6}
            value={draft.listText}
            onChange={(e) => setDraft({ listText: e.target.value })}
            placeholder={"2 paint garri\nugwu 1000\ntomatoes 2000"}
            className="list-paper resize-none rounded border-0 px-0.5 text-[17px] text-ink outline-none placeholder:text-[#9aa29b] focus-visible:ring-2 focus-visible:ring-primary"
          />
          <div className="grid grid-cols-3 gap-2">
            <Link
              href="/order/scan"
              className="flex min-h-[76px] flex-col items-center justify-center gap-1 rounded-[14px] border border-mint-line bg-mint text-[13px] font-semibold text-avatar-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            >
              <ScanLine aria-hidden="true" className="size-6" />
              Scan list
            </Link>
            <button
              type="button"
              onClick={() => file.current?.click()}
              disabled={read.isPending}
              className="flex min-h-[76px] flex-col items-center justify-center gap-1 rounded-[14px] border border-line-strong bg-card text-[13px] font-semibold text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-50"
            >
              <Paperclip aria-hidden="true" className="size-6" />
              Attach file
            </button>
            <VoiceRecorder
              maxSeconds={config.data?.voice_max_seconds ?? 120}
              disabled={read.isPending || config.data?.voice_enabled === false}
              onRecorded={(audio) => read.mutate({ kind: "voice", audio })}
            />
          </div>
          <input
            ref={file}
            type="file"
            accept={LIST_FILE_TYPES}
            className="sr-only"
            tabIndex={-1}
            aria-label="Attach a photo or PDF of your list"
            onChange={(e) => {
              const picked = e.target.files?.[0];
              e.target.value = "";
              if (!picked) return;
              if (picked.size > MAX_FILE_BYTES) {
                setFileError("That file is over 10 MB. Try a smaller photo.");
                return;
              }
              setFileError(null);
              read.mutate({ kind: "file", file: picked });
            }}
          />
          <span className="text-xs text-muted">Handwritten list, photo, PDF or a voice note in English. We read it for you.</span>
          <BuyFrom />
        </section>

        {popular.data?.length ? (
          <div className="flex flex-col gap-2">
            <span className="text-[13px] font-medium text-muted">Popular near you this week · tap to add</span>
            <div className="flex flex-wrap gap-2">
              {popular.data.map((p) => (
                <button key={p.item_id} type="button" className={chipClass} onClick={() => addChip(p.name)}>
                  <Plus aria-hidden="true" className="size-3.5" />
                  {p.name}
                </button>
              ))}
            </div>
          </div>
        ) : null}

        {read.isPending ? (
          <p role="status" className="rounded-xl bg-tint px-3 py-2 text-sm text-ink">
            Reading your list…
          </p>
        ) : null}
        {problem || fileError ? (
          <div role="alert" className="rounded-xl bg-warning-bg px-3 py-2 text-sm text-warning">
            <p className="font-semibold">{fileError ?? problem?.message}</p>
            {problem?.unclear ? (
              <p className="mt-1">
                <Link className="font-semibold underline" href="/order/scan">
                  Retake the photo
                </Link>{" "}
                or type your list above.
              </p>
            ) : null}
          </div>
        ) : null}

        <span className="flex-1" />
        <div className="safe-bottom sticky bottom-0 -mx-4 bg-ground px-4 pt-2 pb-3">
          <button
            type="button"
            className={ctaClass}
            disabled={!draft.listText.trim() || read.isPending}
            onClick={() => read.mutate({ kind: "text", text: draft.listText })}
          >
            {read.isPending ? "Reading your list…" : "Read my list"}
          </button>
          <p className="mt-2 text-center text-xs text-muted">No sign-up. You only add your number at checkout.</p>
        </div>
        {draft.items.length ? (
          <button type="button" className="text-sm font-semibold text-primary underline" onClick={() => go(router, "/order/items")}>
            Back to your {draft.items.length} items
          </button>
        ) : null}
      </main>
    </>
  );
}
