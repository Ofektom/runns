"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useEffect, useState } from "react";
import { browser } from "react-dom";

import { Slang } from "@/components/brand/slang";
import { Notice, Section, StepHeader, StickyFooter } from "@/components/order/parts";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { LocationResult } from "@/lib/api/types";
import { mapStyleUrl } from "@/lib/map";
import { formatKm } from "@/lib/money";
import { ApiError, createLead, getConfig, getCurrentOrder, resolveLocation } from "@/lib/order/api";
import { setDraft, useDraft } from "@/lib/order/draft";
import { cn } from "@/lib/utils";

const MapPicker = dynamic(() => import("@/components/order/map-picker"), { ssr: false });
const MAP_STYLE = mapStyleUrl();

function hour(hhmm: string): string {
  const [h, m] = hhmm.split(":").map(Number);
  const suffix = h < 12 ? "am" : "pm";
  const twelve = h % 12 || 12;
  return m ? `${twelve}:${String(m).padStart(2, "0")} ${suffix}` : `${twelve} ${suffix}`;
}

export function StartScreen() {
  use(browser("The order form is kept in this browser tab."));
  const router = useRouter();
  const draft = useDraft();
  const config = useQuery({ queryKey: ["config"], queryFn: getConfig });
  const current = useQuery({ queryKey: ["order", "current"], queryFn: getCurrentOrder, retry: false });
  const [location, setLocation] = useState<LocationResult | null>(null);
  const [locating, setLocating] = useState(false);
  const [geoError, setGeoError] = useState<string | null>(null);
  const [mapFailed, setMapFailed] = useState(false);
  const showMap = MAP_STYLE !== null && !mapFailed;

  const resolve = useMutation({
    mutationFn: ({ lat, lng }: { lat: number; lng: number }) => resolveLocation(lat, lng),
    onSuccess: (result) => setLocation(result),
  });

  // Re-check a pin kept from earlier in this tab.
  useEffect(() => {
    if (draft.delivery && !location && !resolve.isPending) resolve.mutate(draft.delivery);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, for a remembered pin
  }, []);

  function placePin(lat: number, lng: number) {
    setDraft((d) => ({ delivery: { lat, lng, landmark: d.delivery?.landmark ?? "" } }));
    resolve.mutate({ lat, lng });
  }

  function useMyLocation() {
    if (!("geolocation" in navigator)) {
      setGeoError("This browser can't share your location. Drag the pin or type a landmark.");
      return;
    }
    setLocating(true);
    setGeoError(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocating(false);
        placePin(pos.coords.latitude, pos.coords.longitude);
      },
      () => {
        setLocating(false);
        setGeoError("We couldn't get your location. Allow location access, or drag the pin on the map.");
      },
      { enableHighAccuracy: true, timeout: 15_000 },
    );
  }

  const slots = config.data?.slots ?? [];
  const slot = draft.slot ?? slots[0]?.key ?? null;
  const cutoff = config.data ? hour(config.data.next_day_cutoff) : "9 pm";
  const inZone = location?.in_zone === true;
  const outside = location?.in_zone === false;
  const ready = inZone && draft.delivery !== null && slot !== null;
  const runTypes = config.data?.run_types ?? [];

  return (
    <>
      <StepHeader
        title={
          <>
            Your market <Slang>runs</Slang>, done for you
          </>
        }
        intro="Tell us what to buy. A verified Runns agent shops for you, shows you every photo and price, and a rider brings it home. No sign-up."
      />

      {current.data && current.data.status === "quoted" ? (
        <div className="mb-5">
          <Notice>
            You have an order in progress ({current.data.code}).{" "}
            <Link href="/order/choose" className="font-medium underline">
              Continue your order
            </Link>
          </Notice>
        </div>
      ) : null}

      <Section title="What do you need?">
        <div className="space-y-2" role="radiogroup" aria-label="What do you need?">
          {runTypes.map((type) => (
            <label
              key={type.key}
              className={cn(
                "flex min-h-11 items-center gap-3 rounded-card border bg-card p-4",
                type.available ? "cursor-pointer" : "cursor-not-allowed opacity-60",
                draft.runType === type.key && type.available ? "border-primary ring-2 ring-primary" : "border-line",
              )}
            >
              <input
                type="radio"
                name="run_type"
                disabled={!type.available}
                checked={draft.runType === type.key && type.available}
                onChange={() => setDraft({ runType: type.key })}
                className="size-4 accent-[#075e54]"
              />
              <span className="flex-1">
                <span className="block font-medium text-ink">{type.name}</span>
                <span className="block text-sm text-muted">{type.description}</span>
              </span>
              {!type.available ? <span className="text-xs font-medium text-muted">Coming soon</span> : null}
            </label>
          ))}
        </div>
      </Section>

      <Section title="Where should we deliver?">
        {showMap ? (
          <div className="mb-3">
            <MapPicker styleUrl={MAP_STYLE} point={draft.delivery} onChange={placePin} onUnavailable={() => setMapFailed(true)} />
          </div>
        ) : null}
        <Button type="button" variant="outline" className="mb-3 h-11 w-full" onClick={useMyLocation} disabled={locating}>
          {locating ? "Finding you…" : draft.delivery ? "Update to my current location" : "Use my current location"}
        </Button>
        {geoError ? (
          <div className="mb-3">
            <Notice tone="warning">{geoError}</Notice>
          </div>
        ) : null}
        <Label htmlFor="landmark">Landmark or directions</Label>
        <Input
          id="landmark"
          className="mt-1 h-11"
          maxLength={200}
          placeholder="e.g. Ewet Housing, blue gate"
          value={draft.delivery?.landmark ?? ""}
          onChange={(e) =>
            setDraft((d) => (d.delivery ? { delivery: { ...d.delivery, landmark: e.target.value } } : {}))
          }
          disabled={!draft.delivery}
        />
        <p className="mt-2 text-xs text-muted">
          We deliver within Uyo for now.{showMap ? " Drag the pin or tap the map if it's not exactly right." : ""}
        </p>
        <div aria-live="polite" className="mt-3">
          {inZone ? <Notice>We deliver here.</Notice> : null}
          {outside && draft.delivery ? <OutsideZone lat={draft.delivery.lat} lng={draft.delivery.lng} /> : null}
          {resolve.isError ? <Notice tone="critical">We couldn&apos;t check that location. Please try again.</Notice> : null}
        </div>
      </Section>

      {inZone ? (
        <Section title="Which market?">
          <div className="space-y-2">
            {[
              ...(location?.markets ?? []).map((m) => ({ value: m.slug, label: m.name, hint: formatKm(m.distance_m) })),
              { value: "nearest", label: "Nearest", hint: "We choose" },
            ].map((m) => (
              <label
                key={m.value}
                className={cn(
                  "flex min-h-11 cursor-pointer items-center gap-3 rounded-card border bg-card px-4 py-3",
                  draft.market === m.value ? "border-primary ring-2 ring-primary" : "border-line",
                )}
              >
                <input
                  type="radio"
                  name="market"
                  checked={draft.market === m.value}
                  onChange={() => setDraft({ market: m.value })}
                  className="size-4 accent-[#075e54]"
                />
                <span className="flex-1 font-medium text-ink">{m.label}</span>
                <span className="text-sm text-muted">{m.hint}</span>
              </label>
            ))}
          </div>
        </Section>
      ) : null}

      <Section title="When?">
        <div className="space-y-2">
          {slots.map((s) => (
            <label
              key={s.key}
              className={cn(
                "flex min-h-11 cursor-pointer items-center gap-3 rounded-card border bg-card px-4 py-3",
                slot === s.key ? "border-primary ring-2 ring-primary" : "border-line",
              )}
            >
              <input
                type="radio"
                name="slot"
                checked={slot === s.key}
                onChange={() => setDraft({ slot: s.key })}
                className="size-4 accent-[#075e54]"
              />
              <span className="flex-1">
                <span className="block font-medium text-ink">{s.label}</span>
                <span className="block text-sm text-muted">
                  Delivered by {hour(s.deliver_by)}. Order by {cutoff} tonight.
                </span>
              </span>
            </label>
          ))}
          {/* Same-day runs need the float check (Phase 3): shown, but not a choice yet. */}
          <div className="flex min-h-11 items-center gap-3 rounded-card border border-dashed border-line bg-ground px-4 py-3">
            <span aria-hidden="true" className="size-4 rounded-full border border-line" />
            <span className="flex-1">
              <span className="block font-medium text-muted">Today</span>
              <span className="block text-sm text-muted">
                {config.data?.same_day_enabled ? "Same day" : "Not available right now"}
              </span>
            </span>
          </div>
        </div>
      </Section>

      <p className="text-xs text-muted">
        By continuing you agree to our{" "}
        <Link href="/privacy" className="underline">
          privacy notice
        </Link>
        .
      </p>

      <StickyFooter caption={ready ? undefined : "Add your location to continue"}>
        <Button
          className="h-11 px-6"
          disabled={!ready}
          onClick={() => {
            setDraft({ slot });
            router.push("/order/list");
          }}
        >
          Next: your list
        </Button>
      </StickyFooter>
    </>
  );
}

function OutsideZone({ lat, lng }: { lat: number; lng: number }) {
  const [phone, setPhone] = useState("");
  const [consent, setConsent] = useState(false);
  const lead = useMutation({ mutationFn: () => createLead({ lat, lng, phone: phone || undefined, consent }) });
  if (lead.isSuccess) return <Notice>Thanks. We&apos;ll tell you when Runns reaches you.</Notice>;
  return (
    <div className="space-y-3 rounded-card border border-line bg-card p-4">
      <p className="text-sm text-ink">
        Sorry, we don&apos;t deliver there yet. Leave your number and we&apos;ll tell you when we reach you.
      </p>
      <div>
        <Label htmlFor="lead-phone">Phone number (optional)</Label>
        <Input id="lead-phone" className="mt-1 h-11" inputMode="tel" autoComplete="tel" value={phone} onChange={(e) => setPhone(e.target.value)} />
      </div>
      <label className="flex items-start gap-2 text-sm text-ink">
        <input type="checkbox" className="mt-1 size-4" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
        Text me when Runns delivers here.
      </label>
      {lead.isError ? <Notice tone="critical">{lead.error instanceof ApiError ? lead.error.message : "Please try again."}</Notice> : null}
      <Button variant="outline" className="h-11 w-full" disabled={lead.isPending || (phone !== "" && !consent)} onClick={() => lead.mutate()}>
        Tell me when you reach me
      </Button>
    </div>
  );
}
