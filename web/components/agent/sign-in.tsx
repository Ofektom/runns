"use client";

import Link from "next/link";
import { useState } from "react";

import { ErrorLine, fieldClass, primaryBtn, Screen } from "@/components/agent/ui";
import { Wordmark } from "@/components/brand/wordmark";
import { InputOTP, InputOTPGroup, InputOTPSlot } from "@/components/ui/input-otp";
import { AgentApiError } from "@/lib/agent/api";
import { useAgent } from "@/lib/agent/session";

/** Sign in or start joining with a phone number and an SMS code. */
export function SignIn() {
  const { sendCode, verify } = useAgent();
  const [phone, setPhone] = useState("");
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [consent, setConsent] = useState(false);
  const [needsConsent, setNeedsConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (task: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await task();
    } catch (e) {
      if (e instanceof AgentApiError && e.code === "consent_required") setNeedsConsent(true);
      setError(e instanceof Error ? e.message : "Something went wrong. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Screen>
      <div className="pt-6">
        <Wordmark size={28} />
      </div>
      <h1 className="font-heading text-[28px] font-semibold leading-tight text-ink">Shop and deliver with Runns</h1>
      <p className="text-muted">Earn shopping and delivery fees in your city. Use your phone number to sign in or to join.</p>

      {sentTo === null ? (
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            void run(async () => setSentTo(await sendCode(phone)));
          }}
        >
          <label htmlFor="agent-phone" className="text-sm font-medium text-ink">
            Phone number
          </label>
          <input id="agent-phone" className={fieldClass} inputMode="tel" autoComplete="tel" placeholder="0803 123 4567" value={phone} onChange={(e) => setPhone(e.target.value)} />
          <ErrorLine message={error} />
          <button type="submit" className={primaryBtn} disabled={busy || phone.replace(/\D/g, "").length < 10}>
            Send code
          </button>
        </form>
      ) : (
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            void run(() => verify(phone, code, consent));
          }}
        >
          <p className="text-sm text-ink">Enter the 6-digit code we sent to the number ending {sentTo}.</p>
          <InputOTP maxLength={6} value={code} onChange={setCode} autoFocus aria-label="SMS code">
            <InputOTPGroup>
              {[0, 1, 2, 3, 4, 5].map((i) => (
                <InputOTPSlot key={i} index={i} />
              ))}
            </InputOTPGroup>
          </InputOTP>
          {needsConsent ? (
            <label className="flex items-start gap-3 rounded-xl bg-card p-3 text-sm text-ink">
              <input type="checkbox" className="mt-1 size-5 accent-[var(--primary)]" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
              <span>
                I agree to how Runns uses my details to check who I am and pay me (NIN, selfie, bank account and guarantor).{" "}
                <Link href="/privacy" className="font-semibold text-primary underline">
                  Privacy notice
                </Link>
              </span>
            </label>
          ) : null}
          <ErrorLine message={error} />
          <button type="submit" className={primaryBtn} disabled={busy || code.length !== 6 || (needsConsent && !consent)}>
            {needsConsent ? "Agree and continue" : "Continue"}
          </button>
          <button type="button" className="min-h-11 text-sm font-semibold text-primary" onClick={() => setSentTo(null)}>
            Use another number
          </button>
        </form>
      )}
    </Screen>
  );
}
