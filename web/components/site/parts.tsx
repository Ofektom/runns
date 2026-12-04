import Link from "next/link";
import type { ReactNode } from "react";

import { appHref } from "@/lib/hosts";
import { cn } from "@/lib/utils";

export function Eyebrow({ children }: { children: ReactNode }) {
  return <p className="text-sm font-semibold tracking-[0.12em] text-primary uppercase">{children}</p>;
}

export function PageTitle({ eyebrow, title, intro }: { eyebrow: string; title: ReactNode; intro?: ReactNode }) {
  return (
    <div className="flex flex-col gap-3">
      <Eyebrow>{eyebrow}</Eyebrow>
      <h1 className="font-heading text-[34px] leading-[1.1] font-semibold tracking-tight text-ink sm:text-5xl">{title}</h1>
      {intro ? <p className="text-lg leading-relaxed text-muted">{intro}</p> : null}
    </div>
  );
}

export function NumberedSteps({ steps }: { steps: Array<{ title: string; body: ReactNode }> }) {
  return (
    <ol className="flex flex-col gap-5">
      {steps.map((s, i) => (
        <li key={s.title} className="flex gap-4">
          <span aria-hidden="true" className="flex size-10 shrink-0 items-center justify-center rounded-full bg-primary font-heading text-lg font-semibold text-white">
            {i + 1}
          </span>
          <span>
            <span className="block text-lg font-semibold text-ink">{s.title}</span>
            <span className="block text-base leading-relaxed text-muted">{s.body}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}

export function StartCta({ className, label = "Start an order" }: { className?: string; label?: string }) {
  return (
    <Link
      href={appHref()}
      className={cn(
        "flex min-h-14 items-center justify-center rounded-2xl bg-primary px-6 text-lg font-semibold text-white hover:bg-primary-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2",
        className,
      )}
    >
      {label}
    </Link>
  );
}

export function Faq({ items }: { items: Array<{ q: string; a: ReactNode }> }) {
  return (
    <div className="flex flex-col gap-3">
      {items.map(({ q, a }) => (
        <details key={q} className="group rounded-[20px] border border-line-strong bg-card p-5">
          <summary className="cursor-pointer list-none text-lg font-semibold text-ink marker:hidden">
            <span aria-hidden="true" className="mr-2 inline-block transition-transform group-open:rotate-90">
              ▸
            </span>
            {q}
          </summary>
          <p className="mt-3 text-base leading-relaxed text-muted">{a}</p>
        </details>
      ))}
    </div>
  );
}

export const HELD_SAFE_SITE =
  "You pay Runns, not the agent. The agent gets money in parts as they shop, each part backed by a photo and price you can see, and anything not spent comes back to you.";
