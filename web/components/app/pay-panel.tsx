"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { useEffect, useState } from "react";

import { ctaClass } from "@/components/app/sticky-cta";
import { formatNaira } from "@/lib/money";
import { ApiError, getPayment, payOrder } from "@/lib/order/api";
import { openCheckout } from "@/lib/payments/paystack";

const CONFIRM_POLL_MS = 3_000;

export type PayStage = "idle" | "opening" | "confirming" | "message";

/**
 * Pay for an awaiting-payment order. Paystack's popup opens with the access code from our API;
 * when it closes after paying, the page shows "Confirming your payment…" and asks our API
 * until Paystack's webhook (or the server's own check) has funded the order.
 */
export function PayPanel({ token, totalKobo }: { token: string; totalKobo: number | null }) {
  const client = useQueryClient();
  const [stage, setStage] = useState<PayStage>("idle");
  const [message, setMessage] = useState<string | null>(null);

  const payment = useQuery({
    queryKey: ["payment", token],
    queryFn: () => getPayment(token),
    enabled: stage === "confirming",
    refetchInterval: stage === "confirming" ? CONFIRM_POLL_MS : false,
  });
  const funded = payment.data?.funded;
  const failed = payment.data?.status === "failed";
  useEffect(() => {
    if (funded) void client.invalidateQueries({ queryKey: ["tracking", token] });
  }, [funded, client, token]);

  const pay = useMutation({
    mutationFn: () => payOrder(token),
    onMutate: () => {
      client.removeQueries({ queryKey: ["payment", token] });
      setMessage(null);
      setStage("opening");
    },
    onSuccess: async (start) => {
      if (start.status !== "checkout" || !start.access_code) {
        setMessage(start.message);
        setStage("message");
        return;
      }
      try {
        const outcome = await openCheckout(start.access_code);
        setStage(outcome === "cancelled" ? "idle" : "confirming");
      } catch {
        setMessage("We couldn't open the payment window. Check your connection and try again.");
        setStage("message");
      }
    },
    onError: (e) => {
      setMessage(e instanceof ApiError ? e.message : "We couldn't start your payment. Try again.");
      setStage("message");
    },
  });

  if (stage === "confirming" && !failed) {
    return (
      <div role="status" className="flex items-center gap-3 rounded-2xl bg-tint p-4 text-ink">
        <Loader2 aria-hidden="true" className="size-6 shrink-0 animate-spin text-primary" />
        <span>
          <strong className="block">{funded ? "Payment received" : "Confirming your payment…"}</strong>
          <span className="text-sm text-muted">
            {funded ? "We're finding your agent." : "This takes a few seconds. You can keep this page open."}
          </span>
        </span>
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-2 rounded-2xl bg-ground p-3 text-sm text-ink">
      {failed ? <p role="alert">Your payment didn&apos;t go through. No money was taken. Try again.</p> : null}
      {message ? (
        <p role="alert" className="rounded-xl border-2 border-critical bg-card px-3 py-2 font-semibold text-critical">
          {message}
        </p>
      ) : (
        <p>Your money is held safe until you confirm delivery.</p>
      )}
      <button type="button" className={ctaClass} onClick={() => pay.mutate()} disabled={stage === "opening"}>
        {stage === "opening" ? "Opening payment…" : message ? "Try again" : `Pay ${formatNaira(totalKobo ?? 0)}`}
      </button>
    </div>
  );
}
