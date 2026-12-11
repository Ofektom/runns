"use client";

import { useQuery } from "@tanstack/react-query";
import { Check, Clock } from "lucide-react";
import { useState } from "react";

import { Badge, CameraButton, Card, ErrorLine, fieldClass, ghostBtn, primaryBtn, Screen } from "@/components/agent/ui";
import { Wordmark } from "@/components/brand/wordmark";
import { type AgentMe, call, TRANSPORT, uploadPhoto } from "@/lib/agent/api";
import { useAgent } from "@/lib/agent/session";
import { api } from "@/lib/api/client";
import { cn } from "@/lib/utils";

type Step = "move" | "id" | "bank" | "guarantor" | "review";
const STEPS: { key: Exclude<Step, "review">; title: string }[] = [
  { key: "move", title: "How you move" },
  { key: "id", title: "Your NIN and a selfie" },
  { key: "bank", title: "Where we pay you" },
  { key: "guarantor", title: "A guarantor" },
];

function firstGap(me: AgentMe): Step {
  const done = me.steps_done;
  if (!done.move) return "move";
  if (!done.id) return "id";
  if (!done.bank) return "bank";
  if (!done.guarantor) return "guarantor";
  return "review";
}

/** Joining (agent-join): four steps after the phone, then review. Nothing is approved
 * automatically; Runns checks every application. */
export function JoinFlow() {
  const { me, setMe, signOut } = useAgent();
  const [step, setStep] = useState<Step>(() => (me ? firstGap(me) : "move"));
  const [fixing, setFixing] = useState(false);
  if (!me) return null;

  if (me.status === "in_review" && !fixing) {
    return <Checking me={me} onFix={() => (setFixing(true), setStep("review"))} onSignOut={() => void signOut()} />;
  }

  const index = STEPS.findIndex((s) => s.key === step);
  const next = () => setStep(index >= 0 && index < STEPS.length - 1 ? STEPS[index + 1].key : "review");

  const all = [{ key: "phone", title: "Phone number" }, ...STEPS];
  const doneKey = (k: string) => k === "phone" || Boolean(me.steps_done[k as keyof typeof me.steps_done]);
  return (
    <Screen>
      <div className="pt-2">
        <Wordmark size={22} />
      </div>
      <div>
        <h1 className="font-heading text-2xl font-semibold text-ink">Become a Runns agent</h1>
        <p className="text-sm text-muted">{step === "review" ? "Check and send" : `Step ${index + 2} of 5 · about 10 minutes`}</p>
      </div>
      {me.status === "rejected" && me.reject_reason ? (
        <p className="rounded-xl bg-warning-bg px-3 py-2 text-sm text-warning">We couldn&apos;t approve you yet: {me.reject_reason}. Fix it below and send again.</p>
      ) : null}
      {me.bank_fix_reason ? (
        <p className="rounded-xl bg-warning-bg px-3 py-2 text-sm text-warning">Please change your bank account: {me.bank_fix_reason}</p>
      ) : null}
      <ol className="flex flex-col gap-1.5" aria-label="Joining steps">
        {all.map((s, i) => {
          const current = s.key === step;
          const ok = !current && doneKey(s.key);
          return (
            <li key={s.key} className={cn("flex items-center gap-3 text-sm", current ? "font-semibold text-ink" : "text-muted")} aria-current={current ? "step" : undefined}>
              <span
                aria-hidden="true"
                className={cn(
                  "flex size-7 items-center justify-center rounded-full text-sm font-semibold",
                  ok ? "bg-primary text-white" : current ? "border-2 border-primary text-primary" : "bg-line text-muted",
                )}
              >
                {ok ? <Check className="size-4" /> : i + 1}
              </span>
              {s.title}
            </li>
          );
        })}
      </ol>
      <Card>
      {step === "move" ? <MoveStep me={me} onDone={(m) => (setMe(m), next())} /> : null}
      {step === "id" ? <IdStep onDone={(m) => (setMe(m), next())} /> : null}
      {step === "bank" ? <BankStep onDone={(m) => (setMe(m), next())} /> : null}
      {step === "guarantor" ? <GuarantorStep onDone={(m) => (setMe(m), next())} /> : null}
      {step === "review" ? <ReviewStep me={me} onEdit={setStep} onDone={(m) => (setMe(m), setFixing(false))} /> : null}
      </Card>
    </Screen>
  );
}

/** agent-checking: the five steps with their state, the ops number, and "Fix a detail" (4B Part A). */
function Checking({ me, onFix, onSignOut }: { me: AgentMe; onFix: () => void; onSignOut: () => void }) {
  const sent = me.submitted_at
    ? new Date(me.submitted_at).toLocaleString("en-NG", { timeZone: "Africa/Lagos", weekday: "short", hour: "2-digit", minute: "2-digit" })
    : null;
  const rows: { label: string; ok: boolean }[] = [
    { label: "Phone number", ok: true },
    { label: `How you move${me.transport_mode ? `: ${TRANSPORT[me.transport_mode]?.toLowerCase() ?? me.transport_mode}` : ""}`, ok: me.steps_done.move },
    { label: "ID and selfie", ok: me.steps_done.id },
    { label: `Bank account${me.bank_name_matches ? " · name matches" : ""}`, ok: me.steps_done.bank },
    { label: "Guarantor · we call them", ok: me.steps_done.guarantor },
  ];
  return (
    <Screen>
      <div className="flex items-center justify-between pt-2">
        <Wordmark size={22} />
        <span className="text-sm text-muted">Your application{sent ? ` · sent ${sent}` : ""}</span>
      </div>
      <Card className="flex flex-col items-start gap-3">
        <Clock aria-hidden="true" className="size-8 text-primary" />
        <h1 className="font-heading text-2xl font-semibold text-ink">We&apos;re checking your details</h1>
        <p className="text-muted">Runns reviews every new agent by hand. Most answers come within 24 hours. We&apos;ll send you an SMS.</p>
      </Card>
      <ol className="flex flex-col divide-y divide-line rounded-2xl border border-line bg-card" aria-label="Your application">
        {rows.map((r, i) => (
          <li key={r.label} className="flex min-h-12 items-center gap-3 px-4">
            <span
              aria-hidden="true"
              className={cn("flex size-7 items-center justify-center rounded-full text-sm font-semibold", r.ok ? "bg-primary text-white" : "bg-line text-muted")}
            >
              {r.ok ? <Check className="size-4" /> : i + 1}
            </span>
            <span className="text-ink">{r.label}</span>
            <span className="sr-only">{r.ok ? "done" : "not done"}</span>
          </li>
        ))}
      </ol>
      <p className="text-sm text-muted">
        While you wait: keep your phone on. Our team may call you or your guarantor
        {me.support_phone ? (
          <>
            {" "}from{" "}
            <a className="font-semibold text-primary underline" href={`tel:${me.support_phone.replace(/\s+/g, "")}`}>
              {me.support_phone}
            </a>
          </>
        ) : null}
        .
      </p>
      <button type="button" className={ghostBtn} onClick={onFix}>
        Fix a detail
      </button>
      <button type="button" className="min-h-11 text-sm font-semibold text-muted underline" onClick={onSignOut}>
        Sign out
      </button>
    </Screen>
  );
}

function useStep() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (task: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await task();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong. Please try again.");
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}

function MoveStep({ me, onDone }: { me: AgentMe; onDone: (me: AgentMe) => void }) {
  const [mode, setMode] = useState(me.transport_mode ?? "");
  const [first, setFirst] = useState(me.first_name ?? "");
  const [last, setLast] = useState(me.last_name ?? "");
  const { busy, error, run } = useStep();
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        void run(async () =>
          onDone(await call(api.PUT("/v1/agent/onboarding/move", { body: { transport_mode: mode as "walker", first_name: first, last_name: last } }))),
        );
      }}
    >
      <h2 className="font-heading text-xl font-semibold text-ink">How you move</h2>
      <p className="text-sm text-muted">You get orders that suit how you move. Walkers and bicycles shop close by; motorbikes go further.</p>
      <div role="radiogroup" aria-label="How you move" className="grid grid-cols-3 gap-2">
        {Object.entries(TRANSPORT).map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="radio"
            aria-checked={mode === key}
            onClick={() => setMode(key)}
            className="min-h-14 rounded-2xl border-2 border-line-strong bg-card font-semibold text-ink aria-checked:border-primary aria-checked:bg-mint"
          >
            {label}
          </button>
        ))}
      </div>
      <label className="text-sm font-medium text-ink" htmlFor="first-name">
        First name
      </label>
      <input id="first-name" className={fieldClass} autoComplete="given-name" value={first} onChange={(e) => setFirst(e.target.value)} />
      <label className="text-sm font-medium text-ink" htmlFor="last-name">
        Last name
      </label>
      <input id="last-name" className={fieldClass} autoComplete="family-name" value={last} onChange={(e) => setLast(e.target.value)} />
      <ErrorLine message={error} />
      <button type="submit" className={primaryBtn} disabled={busy || !mode || first.trim().length < 2 || last.trim().length < 2}>
        Continue
      </button>
    </form>
  );
}

function PhotoSlot({ label, facing, value, onPhoto }: { label: string; facing: "user" | "environment"; value: string | null; onPhoto: (f: File) => void }) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-2xl border border-line bg-card p-3">
      <span className="flex items-center gap-2 text-[15px] font-medium text-ink">
        {value ? <Check aria-hidden="true" className="size-5 text-accent-on-light" /> : null}
        {label}
      </span>
      <CameraButton label={value ? "Retake" : "Take photo"} facing={facing} onPhoto={onPhoto} className={cn(ghostBtn, "min-h-11 px-3 text-sm")} />
    </div>
  );
}

function IdStep({ onDone }: { onDone: (me: AgentMe) => void }) {
  const [nin, setNin] = useState("");
  const [name, setName] = useState("");
  const [selfie, setSelfie] = useState<string | null>(null);
  const [doc, setDoc] = useState<string | null>(null);
  const { busy, error, run } = useStep();
  const upload = (what: "selfie" | "document", set: (id: string) => void) => (file: File) =>
    void run(async () => set(await uploadPhoto(`/v1/agent/onboarding/media/${what}`, file)));
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        void run(async () =>
          onDone(
            await call(
              api.PUT("/v1/agent/onboarding/id", {
                body: { nin: nin.replace(/\D/g, ""), nin_name: name, selfie_media_id: selfie!, document_media_id: doc },
              }),
            ),
          ),
        );
      }}
    >
      <h2 className="font-heading text-xl font-semibold text-ink">Your NIN and a selfie</h2>
      <p className="text-sm text-muted">Runns compares your selfie with your NIN photo. Your NIN is stored encrypted and never shown to customers.</p>
      <label className="text-sm font-medium text-ink" htmlFor="nin">
        NIN (11 digits)
      </label>
      <input id="nin" className={fieldClass} inputMode="numeric" maxLength={14} value={nin} onChange={(e) => setNin(e.target.value)} />
      <label className="text-sm font-medium text-ink" htmlFor="nin-name">
        Your name as it is on your NIN
      </label>
      <input id="nin-name" className={fieldClass} value={name} onChange={(e) => setName(e.target.value)} />
      <PhotoSlot label="A selfie, now" facing="user" value={selfie} onPhoto={upload("selfie", setSelfie)} />
      <PhotoSlot label="Your NIN slip or card" facing="environment" value={doc} onPhoto={upload("document", setDoc)} />
      <ErrorLine message={error} />
      <button type="submit" className={primaryBtn} disabled={busy || nin.replace(/\D/g, "").length !== 11 || name.trim().length < 3 || !selfie || !doc}>
        Continue
      </button>
    </form>
  );
}

function BankStep({ onDone }: { onDone: (me: AgentMe) => void }) {
  const banks = useQuery({ queryKey: ["banks"], queryFn: () => call(api.GET("/v1/public/banks")), staleTime: 3_600_000 });
  const [code, setCode] = useState("");
  const [account, setAccount] = useState("");
  const [result, setResult] = useState<{ name: string; matches: boolean; me: AgentMe } | null>(null);
  const { busy, error, run } = useStep();
  const bankName = banks.data?.find((b) => b.code === code)?.name ?? "";
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (result) {
          onDone(result.me);
          return;
        }
        void run(async () => {
          const out = await call(api.PUT("/v1/agent/onboarding/bank", { body: { bank_code: code, bank_name: bankName, account_number: account } }));
          setResult({ name: out.account_name, matches: out.matches, me: out.agent });
        });
      }}
    >
      <h2 className="font-heading text-xl font-semibold text-ink">Where we pay you</h2>
      <p className="text-sm text-muted">Use an account in the same name as your NIN. Your fees are paid here every evening.</p>
      <label className="text-sm font-medium text-ink" htmlFor="bank">
        Bank
      </label>
      <select id="bank" className={fieldClass} value={code} onChange={(e) => (setCode(e.target.value), setResult(null))}>
        <option value="">{banks.isLoading ? "Loading banks…" : "Choose your bank"}</option>
        {(banks.data ?? []).map((b) => (
          <option key={b.code} value={b.code}>
            {b.name}
          </option>
        ))}
      </select>
      <label className="text-sm font-medium text-ink" htmlFor="account">
        Account number
      </label>
      <input id="account" className={fieldClass} inputMode="numeric" maxLength={10} value={account} onChange={(e) => (setAccount(e.target.value.replace(/\D/g, "")), setResult(null))} />
      {result ? (
        <Card className={result.matches ? "border-mint-line bg-mint" : "border-amber bg-warning-bg"}>
          <p className="text-sm text-muted">Account name</p>
          <p className="font-semibold text-ink">{result.name}</p>
          <p className="mt-1 text-sm">{result.matches ? "Matches your NIN name." : "This doesn't match your NIN name. Runns will check it, or use another account."}</p>
        </Card>
      ) : null}
      <ErrorLine message={error} />
      <button type="submit" className={primaryBtn} disabled={busy || !code || account.length !== 10}>
        {result ? "Continue" : "Check account"}
      </button>
    </form>
  );
}

function GuarantorStep({ onDone }: { onDone: (me: AgentMe) => void }) {
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [relationship, setRelationship] = useState("");
  const { busy, error, run } = useStep();
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        void run(async () => onDone(await call(api.PUT("/v1/agent/onboarding/guarantor", { body: { name, phone, relationship } }))));
      }}
    >
      <h2 className="font-heading text-xl font-semibold text-ink">A guarantor</h2>
      <p className="text-sm text-muted">Someone who knows you well. Runns calls them before approving you.</p>
      <label className="text-sm font-medium text-ink" htmlFor="g-name">
        Their full name
      </label>
      <input id="g-name" className={fieldClass} value={name} onChange={(e) => setName(e.target.value)} />
      <label className="text-sm font-medium text-ink" htmlFor="g-phone">
        Their phone number
      </label>
      <input id="g-phone" className={fieldClass} inputMode="tel" value={phone} onChange={(e) => setPhone(e.target.value)} />
      <label className="text-sm font-medium text-ink" htmlFor="g-rel">
        How you know them
      </label>
      <input id="g-rel" className={fieldClass} placeholder="Uncle, pastor, former boss…" value={relationship} onChange={(e) => setRelationship(e.target.value)} />
      <ErrorLine message={error} />
      <button type="submit" className={primaryBtn} disabled={busy || name.trim().length < 3 || phone.replace(/\D/g, "").length < 10 || relationship.trim().length < 2}>
        Continue
      </button>
    </form>
  );
}

function ReviewStep({ me, onEdit, onDone }: { me: AgentMe; onEdit: (s: Step) => void; onDone: (me: AgentMe) => void }) {
  const { busy, error, run } = useStep();
  const rows: { key: Exclude<Step, "review">; label: string; value: string; ok: boolean }[] = [
    { key: "move", label: "How you move", value: me.transport_mode ? TRANSPORT[me.transport_mode] : "Not set", ok: me.steps_done.move },
    { key: "id", label: "NIN and selfie", value: me.nin_last4 ? `NIN •••• ${me.nin_last4}` : "Not added", ok: me.steps_done.id },
    {
      key: "bank",
      label: "Bank",
      value: me.account_last4 ? `${me.bank_name ?? ""} •••• ${me.account_last4}` : "Not added",
      ok: me.steps_done.bank,
    },
    { key: "guarantor", label: "Guarantor", value: me.steps_done.guarantor ? "Added" : "Not added", ok: me.steps_done.guarantor },
  ];
  return (
    <div className="flex flex-col gap-3">
      <h2 className="font-heading text-xl font-semibold text-ink">Check and send</h2>
      <ul className="flex flex-col gap-2">
        {rows.map((r) => (
          <li key={r.key}>
            <button type="button" onClick={() => onEdit(r.key)} className="flex w-full items-center justify-between rounded-2xl border border-line bg-card p-3 text-left">
              <span>
                <span className="block text-sm text-muted">{r.label}</span>
                <span className="font-medium text-ink">{r.value}</span>
              </span>
              {r.ok ? <Badge>Done</Badge> : <Badge tone="amber">To do</Badge>}
            </button>
          </li>
        ))}
      </ul>
      {me.bank_name_matches === false ? (
        <p className="rounded-xl bg-warning-bg px-3 py-2 text-sm text-warning">Your bank name doesn&apos;t match your NIN name, so Runns will check it before approving you.</p>
      ) : null}
      <ErrorLine message={error} />
      <button type="button" className={primaryBtn} disabled={busy || rows.some((r) => !r.ok)} onClick={() => void run(async () => onDone(await call(api.POST("/v1/agent/onboarding/submit"))))}>
        Send for review
      </button>
    </div>
  );
}
