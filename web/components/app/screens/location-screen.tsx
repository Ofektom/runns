"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Briefcase, ChevronLeft, Home, LocateFixed, MapPin, Pencil, Plus, Search } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { BottomSheet } from "@/components/app/bottom-sheet";
import { IconButton } from "@/components/app/icon-button";
import { locateDevice } from "@/components/app/screens/list-screen";
import { StepDots } from "@/components/app/step-dots";
import { chipClass, ctaClass, ghostClass } from "@/components/app/sticky-cta";
import { WhatsAppButton } from "@/components/brand/whatsapp-button";
import { CentrePinPicker } from "@/components/map/centre-pin-picker";
import { GooglePinPicker } from "@/components/map/google-pin-picker";
import { GoogleSearchBox } from "@/components/app/screens/google-search";
import { useMapProvider } from "@/lib/maps/provider";
import type { Place, SavedPlace } from "@/lib/api/types";
import { haptics } from "@/lib/app/haptics";
import { go } from "@/lib/app/transitions";
import { UYO_CENTRE } from "@/lib/map";
import { formatKm } from "@/lib/money";
import {
  ApiError,
  createLead,
  createOrder,
  getConfig,
  getCurrentOrder,
  nearbyAgents,
  resolveLocation,
  searchPlaces,
  updateOrder,
  uploadNoteVoice,
} from "@/lib/order/api";
import { setDraft, toDetails, useDraft, getDraft } from "@/lib/order/draft";
import { noteVoice } from "@/lib/order/note-voice";
import { savePlace, useSavedPlaces } from "@/lib/order/places";

function SearchBox({ near, onPick }: { near: { lat: number; lng: number } | null; onPick: (p: Place) => void }) {
  const [q, setQ] = useState("");
  const results = useQuery({
    queryKey: ["places", q.trim().toLowerCase()],
    queryFn: () => searchPlaces(q.trim(), near),
    enabled: q.trim().length >= 2,
    staleTime: 60_000,
  });
  return (
    <div className="relative flex-1">
      <label htmlFor="place-search" className="sr-only">
        Search street or area
      </label>
      <Search aria-hidden="true" className="pointer-events-none absolute top-1/2 left-4 size-5 -translate-y-1/2 text-muted" />
      <input
        id="place-search"
        type="search"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Search street or area"
        autoComplete="off"
        role="combobox"
        aria-expanded={Boolean(results.data?.length)}
        aria-controls="place-results"
        className="min-h-11 w-full rounded-full bg-card py-3 pr-4 pl-11 text-base shadow-[0_1px_3px_rgba(23,32,27,0.10)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
      />
      {q.trim().length >= 2 && results.data ? (
        <ul id="place-results" role="listbox" className="absolute inset-x-0 top-full z-40 mt-2 max-h-[40dvh] overflow-y-auto rounded-2xl bg-card shadow-lg">
          {results.data.length ? (
            results.data.map((p) => (
              <li key={`${p.name}-${p.lat}`} role="option" aria-selected={false}>
                <button
                  type="button"
                  className="flex min-h-11 w-full items-center gap-2 px-4 py-2 text-left text-sm hover:bg-ground"
                  onClick={() => {
                    setQ("");
                    onPick(p);
                  }}
                >
                  <MapPin aria-hidden="true" className="size-4 text-primary" />
                  <span className="flex-1">{p.name}</span>
                  {p.distance_m !== null && p.distance_m !== undefined ? <span className="text-xs text-muted">{formatKm(p.distance_m)}</span> : null}
                </button>
              </li>
            ))
          ) : (
            <li className="px-4 py-3 text-sm text-muted">No match. Drag the map to your gate and add a landmark.</li>
          )}
        </ul>
      ) : null}
    </div>
  );
}

function OutsideZone({ point, onClose }: { point: { lat: number; lng: number }; onClose: () => void }) {
  const [phone, setPhone] = useState("");
  const [consent, setConsent] = useState(false);
  const lead = useMutation({ mutationFn: () => createLead({ lat: point.lat, lng: point.lng, phone, consent }) });
  return (
    <BottomSheet modal title="We don't deliver there yet" onClose={onClose}>
      <h2 className="font-heading text-xl font-semibold">We don&apos;t deliver there yet</h2>
      {lead.isSuccess ? (
        <p role="status" className="text-sm text-ink">
          Thanks. We&apos;ll text you when Runns reaches you.
        </p>
      ) : (
        <>
          <p className="text-sm text-muted">Leave your number and we&apos;ll text you when we reach you.</p>
          <label htmlFor="lead-phone" className="text-sm font-semibold">
            Your phone number
          </label>
          <input id="lead-phone" inputMode="tel" autoComplete="tel" value={phone} onChange={(e) => setPhone(e.target.value)} className="min-h-12 rounded-[14px] border border-line-strong px-3.5" />
          <label className="flex min-h-11 items-center gap-2 text-sm">
            <input type="checkbox" className="size-5 accent-[#075e54]" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            Text me when Runns delivers here
          </label>
          {lead.isError ? <p role="alert" className="text-sm text-critical">{lead.error.message}</p> : null}
          <button type="button" className={ctaClass} disabled={!phone || !consent || lead.isPending} onClick={() => lead.mutate()}>
            Notify me
          </button>
        </>
      )}
      <button type="button" className={ghostClass} onClick={onClose}>
        Move the pin
      </button>
    </BottomSheet>
  );
}

type SlotChoice = { key: string; label: string; kind: "now" | "today" | "scheduled" };

/**
 * Delivery time, in two groups. Today: "As soon as possible" (the default whenever it can be
 * ordered) and any later-today slots. Book ahead: future dates only. When ordering for today
 * is closed (after hours, or the float check says no), only Book ahead shows.
 */
export function DeliveryTime({
  slots,
  value,
  opensAt,
  onChange,
}: {
  slots: SlotChoice[];
  value: string | null;
  opensAt: string | null;
  onChange: (key: string) => void;
}) {
  const now = slots.find((s) => s.kind === "now");
  const today = slots.filter((s) => s.kind === "today");
  const ahead = slots.filter((s) => s.kind === "scheduled");
  const hasToday = Boolean(now) || today.length > 0;
  const [booking, setBooking] = useState(!hasToday || ahead.some((s) => s.key === value));
  return (
    <div className="flex flex-col gap-2" role="radiogroup" aria-label="Delivery time">
      {hasToday ? (
        <div className="flex items-center gap-2" role="tablist" aria-label="When">
          <button
            type="button"
            role="tab"
            aria-selected={!booking}
            onClick={() => setBooking(false)}
            className="min-h-11 flex-1 rounded-2xl border border-line-strong px-4 text-sm font-semibold aria-selected:border-primary aria-selected:bg-mint aria-selected:text-primary-dark"
          >
            Today
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={booking}
            onClick={() => setBooking(true)}
            className="min-h-11 flex-1 rounded-2xl border border-line-strong px-4 text-sm font-semibold aria-selected:border-primary aria-selected:bg-mint aria-selected:text-primary-dark"
          >
            Book ahead
          </button>
        </div>
      ) : opensAt ? (
        <p className="text-sm text-muted">Ordering for today opens at {opensAt}. Book ahead for another day.</p>
      ) : null}
      {!booking ? (
        <>
          {now ? (
            <button
              type="button"
              role="radio"
              aria-checked={value === now.key}
              onClick={() => onChange(now.key)}
              className="flex min-h-12 items-center gap-2 rounded-2xl border-2 px-4 text-left font-semibold aria-checked:border-primary aria-checked:bg-mint aria-[checked=false]:border-line-strong"
            >
              <span aria-hidden="true" className="size-2.5 rounded-full bg-bright" />
              As soon as possible
            </button>
          ) : null}
          {today.length ? (
            <div className="flex flex-wrap gap-2" aria-label="Later today">
              {today.map((s) => (
                <button key={s.key} type="button" role="radio" aria-checked={value === s.key} className={chipClass} onClick={() => onChange(s.key)}>
                  {s.label}
                </button>
              ))}
            </div>
          ) : null}
        </>
      ) : (
        <div className="flex flex-wrap gap-2">
          {ahead.map((s) => (
            <button key={s.key} type="button" role="radio" aria-checked={value === s.key} className={chipClass} onClick={() => onChange(s.key)}>
              {s.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Create the order on the server (or update it) from the draft, then send the note for the agent. */
async function saveOrder(): Promise<void> {
  const draft = getDraft();
  const details = toDetails(draft);
  let exists = true;
  try {
    await getCurrentOrder();
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) exists = false;
    else throw error;
  }
  if (exists) await updateOrder({ details, agent_note: draft.note });
  else {
    await createOrder(details);
    if (draft.note) await updateOrder({ agent_note: draft.note });
  }
  const voice = noteVoice();
  if (voice) await uploadNoteVoice(voice.audio).catch(() => undefined);
}

/** customer-location: step 2, the delivery spot (map pin, saved places, landmark, time). */
export function LocationScreen() {
  const router = useRouter();
  const client = useQueryClient();
  const params = useSearchParams();
  const backTo = params.get("back") === "/order" ? "/order" : "/order/items";
  const draft = useDraft();
  const places = useSavedPlaces();
  const config = useQuery({ queryKey: ["config"], queryFn: getConfig, staleTime: 300_000 });
  const [point, setPoint] = useState(draft.delivery ? { lat: draft.delivery.lat, lng: draft.delivery.lng } : null);
  const [flyTo, setFlyTo] = useState<{ lat: number; lng: number; key: number } | null>(null);
  const [noMap, setNoMap] = useState(false);
  const [outside, setOutside] = useState(false);
  const [naming, setNaming] = useState<string | null>(null);
  const [pickedName, setPickedName] = useState<string | null>(null);
  // Ask once per order: deliver to a saved place, or use another address.
  const promptDone = draft.savedAsked;
  const setPromptDone = (done: boolean) => setDraft({ savedAsked: done });
  const [confirmSave, setConfirmSave] = useState<{ label: string; update: boolean } | null>(null);
  const [landmark, setLandmark] = useState(draft.delivery?.landmark ?? "");
  // Maps provider for this screen session (maps.provider; OpenStreetMap after any Google failure).
  const maps = useMapProvider("location", "location");
  const google = maps.provider === "google";
  const [googleAddress, setGoogleAddress] = useState<string | null>(null);
  const [address, setAddress] = useState(draft.delivery?.address_text ?? "");
  const [addressEdited, setAddressEdited] = useState(Boolean(draft.delivery?.address_text));
  const [placeId, setPlaceId] = useState<string | null>(draft.delivery?.place_id ?? null);

  const spot = point ?? (draft.delivery ? { lat: draft.delivery.lat, lng: draft.delivery.lng } : null);
  const where = useQuery({
    queryKey: ["where", spot?.lat.toFixed(4), spot?.lng.toFixed(4)],
    queryFn: () => resolveLocation(spot!.lat, spot!.lng),
    enabled: Boolean(spot),
  });
  const nearby = useQuery({
    queryKey: ["nearby", spot?.lat.toFixed(3), spot?.lng.toFixed(3)],
    queryFn: () => nearbyAgents(spot!.lat, spot!.lng),
    enabled: Boolean(spot) && where.data?.in_zone !== false,
  });

  // The address suggestion (Google reverse geocode, or our own place list); the customer's
  // own edit always wins and is what gets stored.
  const suggestion = google ? googleAddress : (where.data?.place ?? null);
  const shownAddress = addressEdited ? address : (suggestion ?? "");
  const minLandmark = config.data?.maps.landmark_min_chars ?? 5;
  const landmarkOk = landmark.trim().length >= minLandmark;

  // Same-day first only when the float check passes (Phase 3); next-day otherwise.
  const slots = config.data?.slots ?? [];
  const slot = draft.slot && slots.some((s) => s.key === draft.slot) ? draft.slot : (slots[0]?.key ?? null);

  const onMove = useCallback((lat: number, lng: number) => setPoint({ lat, lng }), []);
  useEffect(() => {
    if (!spot) void locateDevice().then((at) => setFlyTo({ ...at, key: Date.now() })).catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, on arrival
  }, []);

  const proceed = useMutation({
    mutationFn: async () => {
      if (!spot) throw new Error("Place the pin on your gate first.");
      if (where.data?.in_zone === false) {
        setOutside(true);
        throw new Error("outside");
      }
      setDraft({
        delivery: {
          ...spot,
          landmark: landmark.trim(),
          label: where.data?.place ?? draft.delivery?.label ?? null,
          address_text: shownAddress.trim() || null,
          place_id: placeId,
        },
        deliveryFrom: draft.deliveryFrom === "saved" ? "saved" : "map",
        slot,
      });
      await saveOrder();
    },
    onSuccess: () => {
      haptics.success();
      // The order was re-priced for this spot: the agent step must not show the old options.
      client.removeQueries({ queryKey: ["order", "current"] });
      client.removeQueries({ queryKey: ["agents"] });
      go(router, "/order/agent");
    },
    onError: () => haptics.warn(),
  });

  const pickSaved = (p: SavedPlace) => {
    haptics.tap();
    setPoint({ lat: p.lat, lng: p.lng });
    setFlyTo((prev) => ({ lat: p.lat, lng: p.lng, key: (prev?.key ?? 0) + 1 }));
    setLandmark(p.landmark ?? "");
    setPickedName(p.address_text ?? null);
    setAddress(p.address_text ?? "");
    setAddressEdited(Boolean(p.address_text));
    setPlaceId(p.place_id ?? null);
    setPromptDone(true);
    setDraft({ deliveryFrom: "saved" });
  };
  /** Save (or overwrite) a favourite at the current pin, with its place name and landmark. */
  const saveHere = (label: string) => {
    if (!spot) return;
    savePlace({
      label,
      address_text: shownAddress.trim() || pickedName,
      place_id: placeId,
      lat: spot.lat,
      lng: spot.lng,
      landmark: landmark.trim() || null,
    });
    setPromptDone(true); // don't ask right after saving
    haptics.success();
  };
  const placeLine = (p: SavedPlace) => p.address_text || p.landmark || "Saved spot";
  const home = places.find((p) => p.label.toLowerCase() === "home");
  const office = places.find((p) => p.label.toLowerCase() === "office");
  const others = places.filter((p) => !["home", "office"].includes(p.label.toLowerCase()));
  // Until real agents join (Phase 4), matching runs on sample agents: say so.
  const sample = config.data ? !config.data.features.order_real_agents : false;
  const outsideError = proceed.error instanceof Error && proceed.error.message === "outside";

  return (
    <div className="relative h-dvh overflow-hidden">
      {/* The map fills the top of the screen; the sheet below never covers the pin. */}
      <div className="absolute inset-x-0 top-0 bottom-[38dvh] bg-[#e6efe9]">
        {google ? (
          <GooglePinPicker
            point={spot}
            flyTo={flyTo}
            onChange={onMove}
            onAddress={setGoogleAddress}
            onFail={maps.fail}
          />
        ) : noMap ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 p-8 pt-28 text-center text-sm text-muted">
            <MapPin aria-hidden="true" className="size-8 text-primary" />
            The map isn&apos;t available on this phone. Use your location, then add a landmark so your agent finds your gate.
          </div>
        ) : (
          <CentrePinPicker point={spot} onChange={onMove} onUnavailable={() => setNoMap(true)} flyTo={flyTo} />
        )}
      </div>
      <header className="safe-top pointer-events-none absolute inset-x-0 top-0 z-30 flex flex-col gap-2 px-4 pt-2.5">
        <div className="pointer-events-auto flex items-center gap-2">
          <IconButton label="Back" onClick={() => go(router, backTo, "back")}>
            <ChevronLeft aria-hidden="true" className="size-6" />
          </IconButton>
          {google && maps.maps ? (
            <GoogleSearchBox
              near={spot}
              biasM={maps.maps.search_bias_m}
              debounceMs={maps.maps.search_debounce_ms}
              minChars={maps.maps.search_min_chars}
              onFail={maps.fail}
              onPick={(p) => {
                setPoint({ lat: p.lat, lng: p.lng });
                setFlyTo({ lat: p.lat, lng: p.lng, key: Date.now() });
                setGoogleAddress(p.address);
                setAddressEdited(false);
                setPlaceId(p.placeId);
              }}
            />
          ) : (
            <SearchBox
              near={spot}
              onPick={(p) => {
                setPoint({ lat: p.lat, lng: p.lng });
                setFlyTo({ lat: p.lat, lng: p.lng, key: Date.now() });
                setPlaceId(null);
              }}
            />
          )}
          <WhatsAppButton size={26} />
        </div>
        <span className="pl-1">
          <StepDots step={2} />
        </span>
      </header>
      <div className="pointer-events-none absolute inset-x-0 bottom-0 z-20 flex flex-col">
        <div className="pointer-events-auto flex justify-end self-end px-4 pb-3">
          <IconButton
            label="Use my location"
            className="size-14"
            onClick={() =>
              void locateDevice(0)
                .then((at) => {
                  setPoint(at);
                  setFlyTo({ ...at, key: Date.now() });
                })
                .catch(() => undefined)
            }
          >
            <LocateFixed aria-hidden="true" className="size-6 text-primary" />
          </IconButton>
        </div>
        <div className="pointer-events-auto">
          <BottomSheet title="Delivery spot" className="max-h-[46dvh]">
            <main id="app-main" className="flex flex-col gap-3">
              <div>
                <h1 className="font-heading text-[22px] font-semibold text-ink">
                  {where.data?.place ?? pickedName ?? (spot ? "Deliver here" : "Place the pin on your gate")}
                </h1>
                <p className="text-sm text-muted" aria-live="polite">
                  {where.data?.in_zone === false
                    ? "We don't deliver here yet."
                    : nearby.data
                      ? nearby.data.count
                        ? `${nearby.data.count} ${sample ? "sample " : ""}agent${nearby.data.count === 1 ? "" : "s"} near this spot · nearest ${formatKm(nearby.data.nearest_m)} away`
                        : "No agent near this spot yet"
                      : spot
                        ? "Checking agents near this spot…"
                        : "Drag the map, search, or use your location."}
                </p>
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="landmark" className="text-[15px] font-semibold text-ink">
                  Landmark or directions <span className="font-normal text-muted">(required)</span>
                </label>
                <input
                  id="landmark"
                  value={landmark}
                  maxLength={200}
                  onChange={(e) => setLandmark(e.target.value)}
                  placeholder="Blue gate, opposite the pharmacy"
                  aria-describedby="landmark-hint"
                  aria-invalid={landmark.length > 0 && !landmarkOk}
                  className="min-h-12 rounded-2xl border border-line-strong px-4 text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                />
                {!landmarkOk ? (
                  <p id="landmark-hint" className="text-xs text-muted">
                    Add a landmark (at least {minLandmark} characters) so your agent finds your gate.
                  </p>
                ) : null}
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="address" className="text-[15px] font-semibold text-ink">
                  Address <span className="font-normal text-muted">(check or edit)</span>
                </label>
                <input
                  id="address"
                  value={shownAddress}
                  maxLength={200}
                  onChange={(e) => {
                    setAddress(e.target.value);
                    setAddressEdited(true);
                  }}
                  placeholder="Street, area"
                  autoComplete="street-address"
                  className="min-h-12 rounded-2xl border border-line-strong px-4 text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                />
              </div>
              <DeliveryTime
                slots={slots}
                value={slot}
                opensAt={config.data?.same_day_enabled ? config.data.now_hours.open : null}
                onChange={(key) => {
                  haptics.tap();
                  setDraft({ slot: key });
                }}
              />
              {proceed.isError && !outsideError ? (
                <p role="alert" className="text-sm text-critical">
                  {proceed.error.message}
                </p>
              ) : null}
              <button type="button" className={ctaClass} disabled={!spot || !landmarkOk || proceed.isPending} onClick={() => proceed.mutate()}>
                {proceed.isPending ? "Saving your order…" : "Choose your agent"}
              </button>
              <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1" role="group" aria-label="Saved places">
                {(
                  [
                    ["Home", home, Home],
                    ["Office", office, Briefcase],
                  ] as const
                ).map(([label, saved, Icon]) =>
                  saved ? (
                    <span key={label} className="flex shrink-0 items-center">
                      <button
                        type="button"
                        className={chipClass}
                        aria-pressed={Boolean(spot && saved.lat === spot.lat && saved.lng === spot.lng)}
                        onClick={() => pickSaved(saved)}
                      >
                        <Icon aria-hidden="true" className="size-4" /> {label} · <span className="max-w-32 truncate">{placeLine(saved)}</span>
                      </button>
                      <button
                        type="button"
                        aria-label={`Update ${label} to this spot`}
                        disabled={!spot}
                        onClick={() => setConfirmSave({ label, update: true })}
                        className="ml-1 flex size-11 items-center justify-center rounded-full text-primary disabled:opacity-40"
                      >
                        <Pencil aria-hidden="true" className="size-4" />
                      </button>
                    </span>
                  ) : (
                    <button key={label} type="button" className={chipClass} disabled={!spot} onClick={() => setConfirmSave({ label, update: false })}>
                      <Icon aria-hidden="true" className="size-4" /> Set {label}
                    </button>
                  ),
                )}
                {others.map((p) => (
                  <button key={p.label} type="button" className={chipClass} onClick={() => pickSaved(p)}>
                    <MapPin aria-hidden="true" className="size-4" /> {p.label}
                  </button>
                ))}
                <button type="button" className={chipClass} disabled={!spot} onClick={() => setNaming("")}>
                  <Plus aria-hidden="true" className="size-4" /> Save place
                </button>
              </div>
              {naming !== null && spot ? (
                <form
                  className="flex gap-2"
                  onSubmit={(e) => {
                    e.preventDefault();
                    const label = naming.trim();
                    if (!label) return;
                    saveHere(label);
                    setNaming(null);
                  }}
                >
                  <label htmlFor="place-name" className="sr-only">
                    Name this place
                  </label>
                  <input id="place-name" autoFocus value={naming} onChange={(e) => setNaming(e.target.value)} placeholder="Name, e.g. Mum's house" maxLength={40} className="min-h-12 flex-1 rounded-[14px] border border-line-strong px-3.5" />
                  <button type="submit" className={ghostClass}>
                    Save
                  </button>
                </form>
              ) : null}
            </main>
          </BottomSheet>
        </div>
      </div>
      {outside && spot ? <OutsideZone point={spot} onClose={() => setOutside(false)} /> : null}
      {!promptDone && places.length > 0 && draft.deliveryFrom !== "saved" ? (
        <BottomSheet modal title="Deliver to a saved place?" onClose={() => setPromptDone(true)}>
          <h2 className="font-heading text-xl font-semibold text-ink">Deliver to a saved place?</h2>
          <ul className="flex flex-col gap-2">
            {places.map((p) => (
              <li key={p.label}>
                <button
                  type="button"
                  onClick={() => pickSaved(p)}
                  className="flex min-h-14 w-full items-center gap-3 rounded-2xl border border-line-strong bg-card px-4 text-left"
                >
                  {p.label.toLowerCase() === "home" ? <Home aria-hidden="true" className="size-5 text-primary" /> : p.label.toLowerCase() === "office" ? <Briefcase aria-hidden="true" className="size-5 text-primary" /> : <MapPin aria-hidden="true" className="size-5 text-primary" />}
                  <span className="min-w-0 flex-1">
                    <span className="block font-semibold text-ink">{p.label}</span>
                    <span className="block truncate text-sm text-muted">{[p.address_text, p.landmark].filter(Boolean).join(" · ") || "Saved spot"}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <button type="button" className={ghostClass} onClick={() => setPromptDone(true)}>
            Use a different address
          </button>
        </BottomSheet>
      ) : null}
      {confirmSave && spot ? (
        <BottomSheet modal title={`${confirmSave.update ? "Update" : "Set"} ${confirmSave.label}`} onClose={() => setConfirmSave(null)}>
          <h2 className="font-heading text-xl font-semibold text-ink">
            {confirmSave.update ? `Update ${confirmSave.label} to this spot?` : `Save this spot as ${confirmSave.label}?`}
          </h2>
          <p className="rounded-2xl bg-ground px-4 py-3 text-[15px] text-ink">
            <strong className="block">{where.data?.place ?? pickedName ?? "This pinned spot"}</strong>
            {landmark.trim() ? <span className="text-muted">{landmark.trim()}</span> : <span className="text-muted">Add a landmark first so your agent finds your gate.</span>}
          </p>
          <button
            type="button"
            className={ctaClass}
            onClick={() => {
              saveHere(confirmSave.label);
              setConfirmSave(null);
            }}
          >
            {confirmSave.update ? `Update ${confirmSave.label}` : `Save as ${confirmSave.label}`}
          </button>
          <button type="button" className={ghostClass} onClick={() => setConfirmSave(null)}>
            Cancel
          </button>
        </BottomSheet>
      ) : null}
      {!spot && !noMap ? <span className="sr-only">{`Map centred on Uyo (${UYO_CENTRE.lat}, ${UYO_CENTRE.lng})`}</span> : null}
    </div>
  );
}
