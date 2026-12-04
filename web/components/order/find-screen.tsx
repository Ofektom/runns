"use client";

import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Notice, StepHeader } from "@/components/order/parts";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { InputOTP, InputOTPGroup, InputOTPSlot } from "@/components/ui/input-otp";
import { Label } from "@/components/ui/label";
import type { FoundOrder } from "@/lib/api/types";
import { go } from "@/lib/app/transitions";
import { formatNaira } from "@/lib/money";
import { findOrders, sendCode } from "@/lib/order/api";
import { clearDraft, fromPastItem, setDraft } from "@/lib/order/draft";

const DATE = new Intl.DateTimeFormat("en-NG", { timeZone: "Africa/Lagos", day: "numeric", month: "short", year: "numeric" });

function OrderCard({ order, onAgain }: { order: FoundOrder; onAgain: () => void }) {
  const names = order.items.map((i) => i.name);
  const preview = names.slice(0, 3).join(", ") + (names.length > 3 ? ` and ${names.length - 3} more` : "");
  return (
    <li className="rounded-[20px] border border-line-strong bg-card p-4">
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-semibold text-ink">{order.code}</span>
        <span className="text-sm text-muted">{DATE.format(new Date(order.created_at))}</span>
      </div>
      <p className="mt-1 text-sm font-medium text-ink">
        {order.label}
        {order.total_kobo ? ` · ${formatNaira(order.total_kobo)}` : ""}
      </p>
      {preview ? <p className="mt-1 text-sm text-muted">{preview}</p> : null}
      <div className="mt-3 grid grid-cols-2 gap-2">
        <Link
          href={`/o/${order.token}`}
          className="flex min-h-11 items-center justify-center rounded-full border border-line-strong font-semibold text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        >
          View order
        </Link>
        <Button className="h-11 rounded-full" disabled={!order.items.length} onClick={onAgain}>
          Order this again
        </Button>
      </div>
    </li>
  );
}

/** Your orders: phone -> SMS code -> the phone's recent orders, each with its order page. */
export function FindScreen() {
  const router = useRouter();
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const send = useMutation({ mutationFn: () => sendCode(phone, "find_order") });
  const find = useMutation({ mutationFn: () => findOrders(phone, code) });

  const again = (order: FoundOrder) => {
    clearDraft();
    setDraft({ items: order.items.map(fromPastItem) });
    go(router, "/order/items");
  };

  if (find.isSuccess) {
    const { orders } = find.data;
    return (
      <>
        <StepHeader title="Your orders" intro={orders.length ? "Newest first. Prices are worked out afresh when you order again." : undefined} />
        {orders.length ? (
          <ul className="space-y-3">
            {orders.map((order) => (
              <OrderCard key={order.code} order={order} onAgain={() => again(order)} />
            ))}
          </ul>
        ) : (
          <Notice>We couldn&apos;t find any orders for this number. Orders show here once you&apos;ve confirmed them with a code.</Notice>
        )}
      </>
    );
  }
  return (
    <>
      <StepHeader title="Your orders" intro="See the orders you placed with your phone number. No account needed." />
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
          Show my orders
        </Button>
      </div>
    </>
  );
}
