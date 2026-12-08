"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ctaClass, ghostClass } from "@/components/app/sticky-cta";
import type { Refund } from "@/lib/api/types";
import { formatNaira } from "@/lib/money";
import { ApiError, checkRefundAccount, confirmRefundAccount, getBanks, getRefunds } from "@/lib/order/api";
import { cn } from "@/lib/utils";

/** The tone of a refund's status line. */
export function refundTone(r: Pick<Refund, "status" | "needs_account">): "done" | "action" | "waiting" {
  if (r.status === "processed") return "done";
  if (r.needs_account) return "action";
  return "waiting";
}

/** Ten digits, the length of every Nigerian bank account number (NUBAN). */
export function validAccountNumber(raw: string): boolean {
  return /^\d{10}$/.test(raw);
}

function AccountForm({ token, refund }: { token: string; refund: Refund }) {
  const client = useQueryClient();
  const banks = useQuery({ queryKey: ["banks"], queryFn: getBanks, staleTime: 3_600_000 });
  const [bank, setBank] = useState("");
  const [number, setNumber] = useState("");
  const [name, setName] = useState<string | null>(null);
  const check = useMutation({
    mutationFn: () => checkRefundAccount(token, refund.id, bank, number),
    onSuccess: (r) => setName(r.account_name),
  });
  const confirm = useMutation({
    mutationFn: () => confirmRefundAccount(token, refund.id),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["refunds", token] }),
  });
  const error = check.error ?? confirm.error;
  if (name) {
    return (
      <div className="flex flex-col gap-2">
        <p className="text-sm text-ink">
          Send {formatNaira(refund.amount_kobo)} to <strong>{name}</strong> · account ending {number.slice(-4)}?
        </p>
        <div className="flex gap-2">
          <button type="button" className={cn(ctaClass, "min-h-12")} onClick={() => confirm.mutate()} disabled={confirm.isPending}>
            Yes, send it
          </button>
          <button type="button" className={cn(ghostClass, "flex-1")} onClick={() => setName(null)}>
            Change
          </button>
        </div>
        {error ? <p role="alert" className="text-sm text-critical">{error instanceof ApiError ? error.message : "Try again."}</p> : null}
      </div>
    );
  }
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        check.mutate();
      }}
    >
      <label className="text-sm text-muted">
        Your bank
        <select
          value={bank}
          onChange={(e) => setBank(e.target.value)}
          className="mt-1 h-12 w-full rounded-xl border border-line-strong bg-card px-3 text-ink"
          required
        >
          <option value="">{banks.isLoading ? "Loading banks…" : "Choose your bank"}</option>
          {(banks.data ?? []).map((b) => (
            <option key={b.code} value={b.code}>
              {b.name}
            </option>
          ))}
        </select>
      </label>
      <label className="text-sm text-muted">
        Account number
        <input
          inputMode="numeric"
          autoComplete="off"
          maxLength={10}
          value={number}
          onChange={(e) => setNumber(e.target.value.replace(/\D/g, ""))}
          className="mt-1 h-12 w-full rounded-xl border border-line-strong bg-card px-3 text-ink"
          required
        />
      </label>
      <button type="submit" className={cn(ctaClass, "min-h-12")} disabled={!bank || !validAccountNumber(number) || check.isPending}>
        {check.isPending ? "Checking…" : "Check account"}
      </button>
      {error ? <p role="alert" className="text-sm text-critical">{error instanceof ApiError ? error.message : "Try again."}</p> : null}
    </form>
  );
}

/** Refunds on the order page: change, skipped items, cancellations and late payments. */
export function RefundCards({ token }: { token: string }) {
  const refunds = useQuery({ queryKey: ["refunds", token], queryFn: () => getRefunds(token), refetchInterval: 30_000 });
  if (!refunds.data?.length) return null;
  return (
    <section aria-label="Refunds" className="flex flex-col gap-2">
      {refunds.data.map((r) => {
        const tone = refundTone(r);
        return (
          <article key={r.id} className="flex flex-col gap-3 rounded-2xl border border-line bg-card p-4">
            <div className="flex items-start justify-between gap-3">
              <span>
                <strong className="block text-ink">{formatNaira(r.amount_kobo)} refund</strong>
                <span className="text-sm text-muted">{r.reason}</span>
              </span>
              <span
                className={cn(
                  "rounded-full px-2.5 py-1 text-xs font-semibold",
                  tone === "done" && "bg-tint text-primary-dark",
                  tone === "action" && "bg-warning-bg text-warning",
                  tone === "waiting" && "bg-ground text-muted",
                )}
              >
                {r.status_text}
              </span>
            </div>
            {r.needs_account ? (
              <>
                <p className="text-sm text-ink">Your bank couldn&apos;t take the money back automatically. Tell us where to send it.</p>
                <AccountForm token={token} refund={r} />
              </>
            ) : null}
          </article>
        );
      })}
    </section>
  );
}
