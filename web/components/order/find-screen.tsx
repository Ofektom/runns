"use client";

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { Notice, StepHeader } from "@/components/order/parts";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { InputOTP, InputOTPGroup, InputOTPSlot } from "@/components/ui/input-otp";
import { Label } from "@/components/ui/label";
import { findOrders, sendCode } from "@/lib/order/api";

/** Lost your link? Phone -> SMS code -> fresh order links by SMS. */
export function FindScreen() {
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const send = useMutation({ mutationFn: () => sendCode(phone, "find_order") });
  const find = useMutation({ mutationFn: () => findOrders(phone, code) });

  if (find.isSuccess) {
    return (
      <>
        <StepHeader title="Check your messages" />
        <Notice>If this number has open orders, we&apos;ve texted you a link to each one.</Notice>
      </>
    );
  }
  return (
    <>
      <StepHeader title="Find my order" intro="We'll text a link to your open orders. No account needed." />
      <div className="space-y-4">
        <div>
          <Label htmlFor="find-phone">Phone number you ordered with</Label>
          <div className="mt-1 flex gap-2">
            <Input id="find-phone" className="h-11" inputMode="tel" autoComplete="tel" value={phone} onChange={(e) => setPhone(e.target.value)} />
            <Button variant="outline" className="h-11 shrink-0" disabled={phone.replace(/\D/g, "").length < 10 || send.isPending} onClick={() => send.mutate()}>
              {send.isSuccess ? "Resend" : "Send code"}
            </Button>
          </div>
          {send.isError ? <p role="alert" className="mt-1 text-xs text-critical">{send.error.message}</p> : null}
        </div>
        {send.isSuccess ? (
          <div>
            <Label htmlFor="find-code">Enter the 6-digit code we sent to the number ending {send.data.phone_last4}</Label>
            <InputOTP id="find-code" maxLength={6} value={code} onChange={setCode} inputMode="numeric" autoComplete="one-time-code" aria-label="6-digit code" containerClassName="mt-2">
              <InputOTPGroup>
                {[0, 1, 2, 3, 4, 5].map((i) => (
                  <InputOTPSlot key={i} index={i} />
                ))}
              </InputOTPGroup>
            </InputOTP>
          </div>
        ) : null}
        {find.isError ? <Notice tone="critical">{find.error.message}</Notice> : null}
        <Button className="h-11 w-full" disabled={code.length !== 6 || find.isPending} onClick={() => find.mutate()}>
          Text me my order links
        </Button>
      </div>
    </>
  );
}
