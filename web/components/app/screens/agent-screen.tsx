"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bike, Footprints, ShieldCheck, Star } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import { BottomSheet } from "@/components/app/bottom-sheet";
import { Skeleton } from "@/components/app/skeleton";
import { StickyCta, ctaClass, ghostClass } from "@/components/app/sticky-cta";
import { TopBar } from "@/components/app/top-bar";
import { WhatsAppButton } from "@/components/brand/whatsapp-button";
import { NearbyMiniMap } from "@/components/map/nearby-mini-map";
import { CostCard, HELD_SAFE } from "@/components/order/parts";
import { InputOTP, InputOTPGroup, InputOTPSlot } from "@/components/ui/input-otp";
import type { Agent, Order, QuoteOption } from "@/lib/api/types";
import { haptics } from "@/lib/app/haptics";
import { go } from "@/lib/app/transitions";
import { formatKm, formatNaira } from "@/lib/money";
import { ApiError, checkout, createLead, getAgents, getConfig, getCurrentOrder, sendCode, updateOrder } from "@/lib/order/api";
import { clearDraft, setDraft, useDraft } from "@/lib/order/draft";
import { setNoteVoice } from "@/lib/order/note-voice";
import { mergePlaces, savedPlaces } from "@/lib/order/places";
import { siteHref } from "@/lib/hosts";
import { cn } from "@/lib/utils";

const VEHICLES: Record<string, { label: string; Icon: typeof Bike }> = {
  walker: { label: "Walker", Icon: Footprints },
  bicycle: { label: "Bicycle", Icon: Bike },
  motorbike: { label: "Motorbike", Icon: Bike },
};
const ORDER = ["walker", "bicycle", "motorbike"];

function Avatar({ initials, size = 56 }: { initials: string; size?: number }) {
  return (
    <span aria-hidden="true" className="flex shrink-0 items-center justify-center rounded-full bg-avatar font-heading font-semibold text-avatar-ink" style={{ width: size, height: size, fontSize: size / 3 }}>
      {initials}
    </span>
  );
}

function AgentCard({ agent, selected, onSelect }: { agent: Agent; selected: boolean; onSelect: () => void }) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onSelect}
      className={cn(
        "flex w-[260px] shrink-0 snap-start flex-col gap-3 rounded-[24px] bg-card p-4 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary",
        selected ? "border-2 border-primary" : "border border-transparent",
      )}
    >
      <span className="flex items-center gap-3">
        <Avatar initials={agent.initials} />
        <span className="flex min-w-0 flex-col">
          <span className="truncate font-heading text-lg font-semibold text-ink">{agent.first_name}</span>
          <span className="flex items-center gap-1 text-sm text-muted">
            <Star aria-hidden="true" className="size-3.5" /> {(agent.rating_tenths / 10).toFixed(1)} · {agent.completed_orders} orders
          </span>
        </span>
      </span>
      <span className="flex flex-wrap gap-1.5">
        {agent.badge ? <span className="rounded-full bg-success-bg px-2.5 py-1 text-xs font-semibold text-primary">{agent.badge}</span> : null}
        <span className="rounded-full bg-[#f1efe8] px-2.5 py-1 text-xs font-semibold text-ink">{formatKm(agent.distance_m)} away</span>
        {agent.is_sample ? <span className="rounded-full bg-warning-bg px-2.5 py-1 text-xs font-semibold text-warning">Sample</span> : null}
      </span>
    </button>
  );
}

function ConfirmSheet({ order, option, agentLabel, onClose }: { order: Order; option: QuoteOption; agentLabel: string; onClose: () => void }) {
  const router = useRouter();
  const client = useQueryClient();
  const draft = useDraft();
  const config = useQuery({ queryKey: ["config"], queryFn: getConfig, staleTime: 300_000 });
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [open, setOpen] = useState(false);
  const [resendIn, setResendIn] = useState(0);
  useEffect(() => {
    if (resendIn <= 0) return;
    const t = setTimeout(() => setResendIn((s) => s - 1), 1000);
    return () => clearTimeout(t);
  }, [resendIn]);
  const send = useMutation({
    mutationFn: () => sendCode(phone, "checkout"),
    onSuccess: (sent) => setResendIn(sent.resend_after_seconds),
  });
  const pay = useMutation({
    mutationFn: () =>
      checkout({
        phone,
        code,
        consent_version: config.data?.privacy_version ?? "",
        vehicle: option.vehicle,
        saved_places: savedPlaces(),
      }),
    onSuccess: (done) => {
      haptics.success();
      mergePlaces(done.saved_places ?? []);
      clearDraft();
      setNoteVoice(null);
      client.removeQueries({ queryKey: ["order", "current"] });
      go(router, `/o/${done.token}`, "forward", true);
    },
    onError: (error) => {
      haptics.warn();
      if (error instanceof ApiError && error.code === "quote_refreshed" && error.problem.order) {
        client.setQueryData(["order", "current"], error.problem.order as Order);
      }
    },
  });
  const valid = phone.replace(/\D/g, "").length >= 10;
  const shopping = order.basket_kobo;
  const fees = option.fees_kobo;
  const slot = config.data?.slots.find((s) => s.key === order.slot.key);
  return (
    <BottomSheet modal labelledBy="confirm-title" onClose={onClose}>
      <div className="flex items-center justify-between">
        <h2 id="confirm-title" className="font-heading text-[26px] font-semibold text-ink">
          Confirm your order
        </h2>
        <span aria-hidden="true" className="flex gap-1.5">
          {[1, 2, 3].map((i) => (
            <span key={i} className="size-1.5 rounded-full bg-line-strong" />
          ))}
          <span className="h-1.5 w-[22px] rounded-full bg-primary" />
        </span>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <div className="rounded-2xl bg-ground px-3 py-2.5">
          <p className="text-sm text-muted">List</p>
          <p className="font-semibold text-ink">{order.items.length} items</p>
        </div>
        <div className="rounded-2xl bg-ground px-3 py-2.5">
          <p className="text-sm text-muted">Agent</p>
          <p className="truncate font-semibold text-ink">
            {agentLabel} · {option.label}
          </p>
        </div>
        <div className="col-span-2 rounded-2xl bg-ground px-3 py-2.5">
          <p className="text-sm text-muted">Deliver to</p>
          <p className="truncate font-semibold text-ink">
            {[order.landmark, order.address_text ?? draft.delivery?.label].filter(Boolean).join(", ") || "Your pinned spot"} · {slot?.label.toLowerCase() ?? ""}
          </p>
        </div>
      </div>
      <button type="button" className="flex min-h-11 items-center justify-between text-left" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <span className="text-[15px] text-ink">
          Shopping {formatNaira(shopping)} + fees {formatNaira(fees)} <span className="text-sm text-primary underline">{open ? "Hide" : "Details"}</span>
        </span>
        <span className="font-heading text-[30px] font-semibold text-ink tabular-nums">{formatNaira(option.total_kobo)}</span>
      </button>
      {open ? <CostCard order={order} option={option} /> : null}
      <p className="flex gap-3 rounded-2xl bg-mint px-4 py-3 text-[15px] text-avatar-ink">
        <ShieldCheck aria-hidden="true" className="mt-0.5 size-5 shrink-0" />
        {HELD_SAFE}
      </p>
      <div className="flex flex-col gap-1.5">
        <label htmlFor="checkout-phone" className="text-[15px] font-semibold text-ink">
          Your phone number
        </label>
        <div className="flex gap-2">
          <span className="flex min-h-14 items-center rounded-2xl bg-ground px-4 font-semibold text-ink">+234</span>
          <input
            id="checkout-phone"
            inputMode="tel"
            autoComplete="tel-national"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            placeholder="803 412 7781"
            className="min-h-14 min-w-0 flex-1 rounded-2xl border border-line-strong px-4 text-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          />
        </div>
        <button type="button" className={ghostClass} disabled={!valid || send.isPending || resendIn > 0} onClick={() => send.mutate()}>
          {send.isSuccess ? (resendIn > 0 ? `Resend in 0:${String(resendIn).padStart(2, "0")}` : "Resend code") : "Send code by SMS"}
        </button>
        {send.isError ? (
          <p role="alert" className="text-sm text-critical">
            {send.error.message}
          </p>
        ) : null}
      </div>
      {send.isSuccess ? (
        <div className="flex flex-col gap-1.5">
          <label htmlFor="checkout-code" className="text-[15px] font-semibold text-ink">
            Code sent by SMS
          </label>
          <InputOTP id="checkout-code" maxLength={6} value={code} onChange={setCode} inputMode="numeric" autoComplete="one-time-code" aria-label="6-digit code sent by SMS" pushPasswordManagerStrategy="none">
            <InputOTPGroup className="w-full justify-between">
              {[0, 1, 2, 3, 4, 5].map((i) => (
                <InputOTPSlot key={i} index={i} className="h-14 w-12 rounded-2xl border-2 text-2xl data-[active=true]:border-primary" />
              ))}
            </InputOTPGroup>
          </InputOTP>
        </div>
      ) : null}
      <p className="text-xs text-muted">
        By paying you agree to the{" "}
        <a href={siteHref("/privacy")} className="font-semibold text-primary underline">
          privacy notice
        </a>
        .
      </p>
      {pay.isError ? (
        <p role="alert" className="text-sm text-critical">
          {pay.error.message}
        </p>
      ) : null}
      <button type="button" className={ctaClass} disabled={code.length !== 6 || pay.isPending || !config.data} onClick={() => pay.mutate()}>
        {pay.isPending ? "Confirming…" : `Pay ${formatNaira(option.total_kobo)}`}
      </button>
    </BottomSheet>
  );
}

function NotifyMe() {
  const draft = useDraft();
  const [phone, setPhone] = useState("");
  const lead = useMutation({
    mutationFn: () => createLead({ lat: draft.delivery!.lat, lng: draft.delivery!.lng, phone, consent: true, reason: "no_agent" }),
  });
  if (lead.isSuccess) return <p role="status" className="text-sm text-ink">Thanks. We&apos;ll text you when an agent is near you.</p>;
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        lead.mutate();
      }}
    >
      <label htmlFor="notify-phone" className="text-sm font-semibold">
        Text me when an agent is near
      </label>
      <div className="flex gap-2">
        <input id="notify-phone" inputMode="tel" autoComplete="tel" value={phone} onChange={(e) => setPhone(e.target.value)} className="min-h-12 min-w-0 flex-1 rounded-[14px] border border-line-strong px-3.5" />
        <button type="submit" className={ghostClass} disabled={!phone || !draft.delivery || lead.isPending}>
          Notify me
        </button>
      </div>
      {lead.isError ? <p role="alert" className="text-sm text-critical">{lead.error.message}</p> : null}
    </form>
  );
}

/** customer-agent: step 3, the nearest agents (matched automatically); ?confirm=1 is step 4. */
export function AgentScreen() {
  const router = useRouter();
  const params = useSearchParams();
  const client = useQueryClient();
  const draft = useDraft();
  const order = useQuery({ queryKey: ["order", "current"], queryFn: getCurrentOrder, retry: false });
  useEffect(() => {
    if (order.error instanceof ApiError && order.error.status === 404) go(router, "/order", "back", true);
  }, [order.error, router]);

  const options = useMemo(
    () => [...(order.data?.quote?.options ?? [])].sort((a, b) => ORDER.indexOf(a.vehicle) - ORDER.indexOf(b.vehicle)),
    [order.data],
  );
  const preferred = draft.vehicle ?? order.data?.vehicle ?? options.find((o) => o.best)?.vehicle ?? options[0]?.vehicle ?? null;
  const offered = options.some((o) => o.vehicle === preferred);
  const vehicle = offered ? preferred : null;
  // The pin rules out the chosen vehicle: offer the next allowed one (unless dismissed).
  const [dismissed, setDismissed] = useState<string | null>(null);
  const switchFrom = preferred && options.length && !offered && dismissed !== preferred ? preferred : null;
  const setSwitchFrom = (value: string | null) => setDismissed(value === null ? preferred : null);

  const match = useQuery({
    queryKey: ["agents", order.data?.code, order.data?.quote?.version, vehicle],
    queryFn: () => getAgents(vehicle ?? undefined),
    enabled: Boolean(vehicle && order.data),
  });
  // Only a walker past the usual distance is free: the customer must agree first (4B §3.17).
  const [farAsk, setFarAsk] = useState(false);
  const choose = useMutation({
    mutationFn: async (farOk: boolean = false) => {
      const updated = await updateOrder({ vehicle: vehicle!, agent: draft.agent, far_ok: farOk });
      client.setQueryData(["order", "current"], updated);
      return updated;
    },
    onSuccess: () => {
      haptics.tap();
      setFarAsk(false);
      router.replace("/order/agent?confirm=1", { scroll: false });
    },
    onError: (err) => {
      haptics.warn();
      if (err instanceof ApiError && err.code === "far_agent") setFarAsk(true);
    },
  });

  const pick = (v: string) => {
    haptics.tap();
    setDraft({ vehicle: v, agent: "best_match" });
  };
  const option = options.find((o) => o.vehicle === vehicle) ?? null;
  const agents = match.data?.agents ?? [];
  const chosenAgent = agents.find((a) => a.ref === draft.agent);
  const agentLabel = chosenAgent ? chosenAgent.first_name : "Best match";
  const confirmOpen = params.get("confirm") === "1" && order.data && option;
  const nextVehicle = options[0] ?? null;

  return (
    <>
      <TopBar title="Your agent" back="/order/location" step={3} />
      <main id="app-main" className="flex flex-1 flex-col gap-4 px-4 pb-4">
        <h2 className="font-heading text-[30px] leading-tight font-semibold text-ink">Who should shop for you?</h2>
        {order.isPending ? (
          <div className="grid grid-cols-3 gap-2">
            <Skeleton className="h-28" />
            <Skeleton className="h-28" />
            <Skeleton className="h-28" />
          </div>
        ) : (
          <div role="radiogroup" aria-label="How it gets to you" className="grid grid-cols-3 gap-2">
            {options.map((o) => {
              const { label, Icon } = VEHICLES[o.vehicle] ?? { label: o.label, Icon: Bike };
              return (
                <button
                  key={o.vehicle}
                  type="button"
                  role="radio"
                  aria-checked={vehicle === o.vehicle}
                  onClick={() => pick(o.vehicle)}
                  className={cn(
                    "flex min-h-28 flex-col items-center justify-center gap-1 rounded-[22px] border-2 bg-card px-1 text-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary",
                    vehicle === o.vehicle ? "border-primary bg-mint" : "border-line",
                  )}
                >
                  <Icon aria-hidden="true" className="size-7" />
                  <span className="font-semibold text-ink">{label}</span>
                  <span className="text-sm text-muted">from {formatNaira(o.fees_kobo)}</span>
                </button>
              );
            })}
          </div>
        )}

        {match.isPending && vehicle ? <Skeleton className="h-32" /> : null}
        {match.data ? (
          match.data.best_match ? (
            <>
              <NearbyMiniMap agents={match.data.count} />
              {match.data.best_match?.is_sample ? (
                <p className="rounded-xl bg-warning-bg px-3 py-2 text-sm text-warning">
                  These are sample agents for testing. Real agents join before launch.
                </p>
              ) : null}
              <div className="flex items-baseline justify-between">
                <h3 className="font-heading text-[22px] font-semibold text-ink">
                  {match.data.count} {match.data.best_match?.is_sample ? "sample " : ""}agent{match.data.count === 1 ? "" : "s"} near you
                </h3>
                {match.data.eta_minutes ? <span className="text-sm text-muted">~{match.data.eta_minutes} min to you</span> : null}
              </div>
              <div role="radiogroup" aria-label="Choose your agent" className="-mx-4 flex snap-x gap-3 overflow-x-auto px-4 pb-2">
                <button
                  type="button"
                  role="radio"
                  aria-checked={draft.agent === "best_match"}
                  onClick={() => {
                    haptics.tap();
                    setDraft({ agent: "best_match" });
                  }}
                  className={cn(
                    "flex w-[260px] shrink-0 snap-start flex-col gap-3 rounded-[24px] bg-card p-4 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary",
                    draft.agent === "best_match" ? "border-2 border-primary" : "border border-transparent",
                  )}
                >
                  <span className="flex items-center gap-3">
                    <span aria-hidden="true" className="flex size-14 items-center justify-center rounded-full bg-primary text-white">
                      <Star className="size-6 fill-white" />
                    </span>
                    <span className="flex flex-col">
                      <span className="font-heading text-lg font-semibold text-ink">Best match</span>
                      <span className="text-sm text-muted">We pick the nearest top-rated agent</span>
                    </span>
                  </span>
                  <span className="flex gap-1.5">
                    <span className="rounded-full bg-success-bg px-2.5 py-1 text-xs font-semibold text-primary">Recommended</span>
                    <span className="rounded-full bg-[#f1efe8] px-2.5 py-1 text-xs font-semibold text-ink">Fastest start</span>
                  </span>
                </button>
                {agents.map((a) => (
                  <AgentCard
                    key={a.ref}
                    agent={a}
                    selected={draft.agent === a.ref}
                    onSelect={() => {
                      haptics.tap();
                      setDraft({ agent: a.ref });
                    }}
                  />
                ))}
              </div>
            </>
          ) : (
            <section className="flex flex-col gap-3 rounded-[24px] bg-card p-5" aria-labelledby="no-agent">
              <h3 id="no-agent" className="font-heading text-xl font-semibold text-ink">
                No agent near you yet
              </h3>
              <p className="text-sm text-muted">We&apos;re adding agents across Uyo. Try another way to get it to you above, message us, or we&apos;ll text you.</p>
              <div className="flex items-center gap-3">
                <WhatsAppButton size={26} />
                <span className="text-sm text-ink">Message Runns on WhatsApp</span>
              </div>
              <NotifyMe />
            </section>
          )
        ) : null}
        {match.isError ? <p role="alert" className="text-sm text-critical">{match.error.message}</p> : null}
        {choose.isError ? <p role="alert" className="text-sm text-critical">{choose.error.message}</p> : null}
      </main>
      <StickyCta
        summary={
          option ? (
            <div className="flex items-center gap-3">
              <span aria-hidden="true" className="flex size-14 shrink-0 items-center justify-center rounded-full bg-primary text-white">
                <Star className="size-6 fill-white" />
              </span>
              <div>
                <p className="font-heading text-lg font-semibold text-ink">
                  {agentLabel} · {option.label} · {formatNaira(option.fees_kobo)}
                </p>
                <p className="text-sm text-muted">
                  {draft.agent === "best_match" ? "The nearest top-rated agent. They buy where your list and budget are met." : "If they can't take it, we'll give it to the best match."}
                </p>
              </div>
            </div>
          ) : undefined
        }
      >
        <button type="button" className={ctaClass} disabled={!option || !match.data?.best_match || choose.isPending}
          onClick={() => (match.data?.far ? setFarAsk(true) : choose.mutate(false))}
        >
          {choose.isPending ? "Getting your total…" : "Review and pay"}
        </button>
      </StickyCta>
      {farAsk && match.data?.best_match ? (
        <BottomSheet modal labelledBy="far-title" onClose={() => setFarAsk(false)}>
          <div className="flex flex-col gap-3 p-4">
            <h2 id="far-title" className="font-heading text-lg font-semibold text-ink">
              Use this agent?
            </h2>
            <p className="text-sm text-ink">
              The nearest free agent is {formatKm((chosenAgent ?? match.data.best_match).distance_m)} away on foot, so delivery
              takes longer{match.data.eta_minutes ? ` (about ${match.data.eta_minutes} min)` : ""}. Use this agent?
            </p>
            <button type="button" className={ctaClass} disabled={choose.isPending} onClick={() => choose.mutate(true)}>
              Yes, use this agent
            </button>
            <button type="button" className={ghostClass} onClick={() => setFarAsk(false)}>
              Not now
            </button>
          </div>
        </BottomSheet>
      ) : null}
      {switchFrom && nextVehicle ? (
        <BottomSheet modal title="Pick another way" onClose={() => setSwitchFrom(null)}>
          <h2 className="font-heading text-xl font-semibold">{VEHICLES[switchFrom]?.label ?? switchFrom} isn&apos;t available for this spot</h2>
          <p className="text-sm text-muted">
            {nextVehicle.label} can do it for {formatNaira(nextVehicle.fees_kobo)}.
          </p>
          <button
            type="button"
            className={ctaClass}
            onClick={() => {
              setDraft({ vehicle: nextVehicle.vehicle, agent: "best_match" });
              setSwitchFrom(null);
            }}
          >
            Use {nextVehicle.label.toLowerCase()}
          </button>
          <button type="button" className={ghostClass} onClick={() => go(router, "/order/location", "back")}>
            Move the pin
          </button>
        </BottomSheet>
      ) : null}
      {confirmOpen && option && order.data ? (
        <ConfirmSheet order={order.data} option={option} agentLabel={agentLabel} onClose={() => router.replace("/order/agent", { scroll: false })} />
      ) : null}
    </>
  );
}
