"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { canEditSettings } from "@/lib/admin/roles";
import { api, problemMessage } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-context";
import { formatNaira, parseNairaInput } from "@/lib/money";

const SOURCE: Record<string, string> = {
  paystack: "Paystack balance",
  cache: "Paystack balance (last known; Paystack can't be reached)",
  test_mode: "Test mode: float.test_mode_balance_kobo stands in (Paystack test keys never get a balance)",
  none: "Unknown: Paystack can't be reached, so same-day stays closed",
};

/** Why ordering for today is open or closed (4B 0.9), and the owner's float top-up (0.8). */
export function SameDayPanel() {
  const client = useQueryClient();
  const owner = canEditSettings(useAuth().admin?.role);
  const gate = useQuery({
    queryKey: ["admin", "same-day"],
    queryFn: async () => {
      const { data, error } = await api.GET("/v1/admin/finance/same-day");
      if (error !== undefined || data === undefined) throw new Error(problemMessage(error));
      return data;
    },
  });
  const [amount, setAmount] = useState("");
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const kobo = parseNairaInput(amount);
  const topup = useMutation({
    mutationFn: async () => {
      const { error } = await api.POST("/v1/admin/finance/float-topups", {
        body: { amount_kobo: kobo ?? 0, reference, note },
      });
      if (error !== undefined) throw new Error(problemMessage(error));
    },
    onSuccess: () => {
      setAmount("");
      setReference("");
      setNote("");
      void client.invalidateQueries({ queryKey: ["admin", "same-day"] });
    },
  });
  const g = gate.data;
  const field = "rounded-lg border border-line bg-card px-3 py-2 text-sm";
  return (
    <section className="mb-6">
      <h2 className="mb-2 text-lg font-semibold text-ink">Ordering for today</h2>
      {gate.error ? <p className="text-sm text-critical">{gate.error.message}</p> : null}
      {g ? (
        <Card className="flex flex-col gap-2 p-4 text-sm">
          <p className={g.open ? "font-semibold text-primary-dark" : "font-semibold text-critical"}>
            {g.open ? "Open" : "Closed"} · {g.reason}
          </p>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1">
            <dt className="text-muted">Balance</dt>
            <dd>
              {formatNaira(g.available_kobo)} <span className="text-muted">({SOURCE[g.balance_source] ?? g.balance_source})</span>
            </dd>
            <dt className="text-muted">Safety margin</dt>
            <dd>{formatNaira(g.safety_margin_kobo)}</dd>
            <dt className="text-muted">Committed</dt>
            <dd>
              {formatNaira(g.committed_kobo)}{" "}
              <span className="text-muted">
                (items {formatNaira(g.committed.tranches ?? 0)} · refunds {formatNaira(g.committed.refunds ?? 0)} · payouts{" "}
                {formatNaira(g.committed.payouts ?? 0)})
              </span>
            </dd>
            <dt className="text-muted">Room left</dt>
            <dd className={g.headroom_kobo < 0 ? "text-critical" : undefined}>{formatNaira(g.headroom_kobo)}</dd>
            <dt className="text-muted">Hours</dt>
            <dd>
              {g.now_hours.open}–{g.now_hours.close} (Lagos){g.same_day_enabled ? "" : " · switched off"}
            </dd>
            <dt className="text-muted">Owner top-ups</dt>
            <dd>{formatNaira(g.owner_funding_kobo)}</dd>
          </dl>
        </Card>
      ) : null}
      {owner ? (
        <form
          className="mt-3 flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            topup.mutate();
          }}
        >
          <p className="w-full text-sm text-muted">
            Added your own money to the Paystack balance? Record it here so the nightly check matches.
          </p>
          <input aria-label="Amount in naira" placeholder="₦ amount" inputMode="numeric" className={field} value={amount} onChange={(e) => setAmount(e.target.value)} />
          <input aria-label="Paystack reference" placeholder="Paystack reference" className={field} value={reference} onChange={(e) => setReference(e.target.value)} />
          <input aria-label="Note" placeholder="Note" className={field} value={note} onChange={(e) => setNote(e.target.value)} />
          <Button type="submit" size="sm" disabled={!kobo || reference.trim().length < 3 || note.trim().length < 3 || topup.isPending}>
            Record top-up
          </Button>
          {topup.error ? <p className="w-full text-sm text-critical">{topup.error.message}</p> : null}
        </form>
      ) : null}
    </section>
  );
}
