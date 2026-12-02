"use client";

import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { parseText, settleParse } from "@/lib/order/api";
import { fromRow, setDraft } from "@/lib/order/draft";

const EXAMPLE = "Garri 2 paint\nUgwu 1000\nFresh pepper 1500\nCrayfish 2 mudu";

/** The order box in the hero: type a list, get prices. No sign-up. */
export function QuickList() {
  const router = useRouter();
  const [text, setText] = useState("");
  const start = useMutation({
    mutationFn: async () => settleParse(await parseText(text, "nearest")),
    onSuccess: (result) => {
      setDraft((d) => ({ items: [...d.items, ...result.rows.map(fromRow)] }));
      router.push("/order");
    },
  });

  return (
    <form
      className="rounded-2xl bg-cream p-5 text-ink shadow-xl ring-1 ring-black/5 sm:p-6"
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) start.mutate();
        else router.push("/order");
      }}
    >
      <label htmlFor="quick-list" className="block font-heading text-lg font-semibold">
        What do you need from the market?
      </label>
      <p id="quick-list-help" className="mt-1 text-sm text-muted">
        One item per line. Write an amount to set what to spend, or a number for how many.
      </p>
      <textarea
        id="quick-list"
        aria-describedby="quick-list-help"
        rows={5}
        maxLength={6000}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={EXAMPLE}
        className="mt-3 w-full resize-none rounded-xl border border-line bg-card p-3 text-base leading-relaxed text-ink placeholder:text-muted/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
      />
      <div className="mt-2 flex flex-wrap gap-2 text-xs">
        <span className="rounded-full bg-primary px-2.5 py-1 font-medium text-primary-foreground">Pepper 1500 = spend up to ₦1,500</span>
        <span className="rounded-full bg-tint px-2.5 py-1 font-medium text-primary">Garri 2 paint = 2 paint buckets</span>
      </div>
      <button
        type="submit"
        disabled={start.isPending}
        className="mt-4 flex h-12 w-full items-center justify-center rounded-full bg-amber text-base font-semibold text-ink transition-colors hover:bg-amber-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink disabled:opacity-70"
      >
        {start.isPending ? "Working out your prices…" : text.trim() ? "Get my prices" : "Start my market run"}
      </button>
      {start.isError ? (
        <p role="alert" className="mt-2 text-sm text-critical">
          We couldn&apos;t read that just now.{" "}
          <Link href="/order" className="underline">
            Add your items one by one
          </Link>
          .
        </p>
      ) : (
        <p className="mt-3 text-center text-xs text-muted">No sign-up · see every fee before you pay</p>
      )}
    </form>
  );
}
