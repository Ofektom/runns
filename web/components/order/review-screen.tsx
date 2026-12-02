"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { CostCard, HELD_SAFE, Notice, Section, StepHeader, StickyFooter, selectedOption } from "@/components/order/parts";
import { useCurrentOrder } from "@/components/order/use-current-order";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { InputOTP, InputOTPGroup, InputOTPSlot } from "@/components/ui/input-otp";
import { Label } from "@/components/ui/label";
import type { Order } from "@/lib/api/types";
import { formatNaira } from "@/lib/money";
import { ApiError, checkout, getConfig, payOrder, sendCode } from "@/lib/order/api";
import { clearDraft } from "@/lib/order/draft";

function useCountdown() {
  const [left, setLeft] = useState(0);
  useEffect(() => {
    if (left <= 0) return;
    const t = setTimeout(() => setLeft((s) => s - 1), 1000);
    return () => clearTimeout(t);
  }, [left]);
  return [left, setLeft] as const;
}

export function ReviewScreen() {
  const router = useRouter();
  const order = useCurrentOrder();
  const config = useQuery({ queryKey: ["config"], queryFn: getConfig });
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [consent, setConsent] = useState(false);
  const [codeSentTo, setCodeSentTo] = useState<string | null>(null);
  const [resendIn, setResendIn] = useCountdown();
  const [refreshed, setRefreshed] = useState(false);

  const send = useMutation({
    mutationFn: () => sendCode(phone, "checkout"),
    onSuccess: (sent) => {
      setCodeSentTo(sent.phone_last4);
      setResendIn(sent.resend_after_seconds);
    },
    onError: (error) => {
      if (error instanceof ApiError && typeof error.problem.retry_after_seconds === "number") {
        setResendIn(error.problem.retry_after_seconds);
      }
    },
  });

  const pay = useMutation({
    mutationFn: async () => {
      const done = await checkout({
        name,
        phone,
        code,
        consent_version: config.data?.privacy_version ?? "",
        vehicle: order.data?.vehicle ?? undefined,
      });
      const started = await payOrder(done.token);
      return { token: done.token, status: started.status };
    },
    onSuccess: ({ token, status }) => {
      clearDraft();
      router.push(`/o/${token}${status === "not_live" ? "?payment=not_live" : ""}`);
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === "quote_refreshed" && error.problem.order) {
        order.set(error.problem.order as Order);
        setRefreshed(true);
      }
    },
  });

  const data = order.data;
  if (!data) return <RunnsLoader size={28} />;
  const option = selectedOption(data);
  const slot = config.data?.slots.find((s) => s.key === data.slot.key);
  const canPay = Boolean(option && name.trim() && codeSentTo && code.length === 6 && consent && !pay.isPending);

  return (
    <>
      <StepHeader step={4} title="Check and pay" />

      <Section>
        <dl className="space-y-2 rounded-card border border-line bg-card p-4 text-sm">
          <Summary label="Market" value={data.market ?? "Nearest"} />
          <Summary
            label="Delivery"
            value={`${slot?.label ?? "Tomorrow"}${data.landmark ? `, ${data.landmark}` : ""}`}
          />
          <Summary
            label="Run"
            value={`${option?.label ?? "Choose an option"} · ${(data.agent_preference as { kind: string }).kind === "agent" ? "Your pick" : "Best match"}`}
            href="/order/choose"
          />
          <Summary label="List" value={`${data.items.length} items`} href="/order/list" />
        </dl>
      </Section>

      <Section title="Cost">
        {refreshed ? (
          <div className="mb-3">
            <Notice tone="warning">Your quote had expired, so we worked out fresh prices. Check the new total.</Notice>
          </div>
        ) : null}
        <div aria-live="polite">
          <CostCard order={data} option={option} />
        </div>
        <p className="mt-3 text-sm text-ink">{HELD_SAFE}</p>
      </Section>

      <Section title="Your details">
        <div className="space-y-4">
          <div>
            <Label htmlFor="name">Name</Label>
            <Input id="name" className="mt-1 h-11" autoComplete="name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
          </div>
          <div>
            <Label htmlFor="phone">Phone number</Label>
            <div className="mt-1 flex gap-2">
              <Input
                id="phone"
                className="h-11"
                inputMode="tel"
                autoComplete="tel"
                placeholder="0803 123 4567"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
              />
              <Button
                type="button"
                variant="outline"
                className="h-11 shrink-0"
                disabled={phone.replace(/\D/g, "").length < 10 || send.isPending || resendIn > 0}
                onClick={() => send.mutate()}
              >
                {codeSentTo ? "Resend" : "Send code"}
              </Button>
            </div>
            {send.isError ? (
              <p role="alert" className="mt-1 text-xs text-critical">
                {send.error.message}
              </p>
            ) : null}
          </div>
          {codeSentTo ? (
            <div>
              <Label htmlFor="code">Enter the 6-digit code we sent to the number ending {codeSentTo}</Label>
              <InputOTP
                id="code"
                maxLength={6}
                value={code}
                onChange={setCode}
                inputMode="numeric"
                autoComplete="one-time-code"
                aria-label="6-digit code"
                containerClassName="mt-2"
              >
                <InputOTPGroup>
                  {[0, 1, 2, 3, 4, 5].map((i) => (
                    <InputOTPSlot key={i} index={i} />
                  ))}
                </InputOTPGroup>
              </InputOTP>
              <p className="mt-2 text-xs text-muted" aria-live="polite">
                {resendIn > 0
                  ? `Didn't get it? Resend in ${Math.floor(resendIn / 60)}:${String(resendIn % 60).padStart(2, "0")}.`
                  : "Didn't get it? Tap Resend."}{" "}
                No account or password needed.
              </p>
            </div>
          ) : null}
          <label className="flex items-start gap-2 text-sm text-ink">
            <input type="checkbox" className="mt-1 size-4" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            <span>
              I agree to the{" "}
              <Link href="/privacy" className="underline">
                privacy notice
              </Link>
              . Runns uses my number and address only for this order and its delivery.
            </span>
          </label>
        </div>
      </Section>

      {pay.isError && !refreshed ? (
        <Notice tone="critical">{pay.error instanceof ApiError ? pay.error.message : "Please try again."}</Notice>
      ) : null}

      <StickyFooter amount={option?.total_kobo} caption="Card, bank transfer or USSD, when payments go live.">
        <Button className="h-11 px-6" disabled={!canPay} onClick={() => pay.mutate()}>
          {pay.isPending ? "Confirming…" : `Pay ${formatNaira(option?.total_kobo)}`}
        </Button>
      </StickyFooter>
    </>
  );
}

function Summary({ label, value, href }: { label: string; value: string; href?: string }) {
  return (
    <div className="flex justify-between gap-4">
      <dt className="text-muted">{label}</dt>
      <dd className="text-right text-ink">
        {value}
        {href ? (
          <>
            {" · "}
            <Link href={href} className="text-primary underline">
              Edit
            </Link>
          </>
        ) : null}
      </dd>
    </div>
  );
}
