import Link from "next/link";
import type { ReactNode } from "react";

import { WhatsAppButton } from "@/components/brand/whatsapp-button";
import { Wordmark } from "@/components/brand/wordmark";

/** Customer page frame: wordmark, the WhatsApp button top right, the legal footer. */
export function CustomerShell({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-1 flex-col">
      <header className="flex items-center justify-between border-b border-line bg-card px-5 py-3">
        <Link href="/order" aria-label="Runns home" className="rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
          <Wordmark size={24} tone="light" />
        </Link>
        <WhatsAppButton />
      </header>
      <main className="mx-auto w-full max-w-md flex-1 px-5 pt-5 pb-28">{children}</main>
      <footer className="mx-auto w-full max-w-md px-5 pb-6 text-xs text-muted">
        <p>
          <Link href="/privacy" className="underline underline-offset-2">
            Privacy notice
          </Link>{" "}
          ·{" "}
          <Link href="/order/find" className="underline underline-offset-2">
            Find my order
          </Link>
        </p>
        <p className="mt-1">Runns is a product of [COMPANY LEGAL NAME].</p>
      </footer>
    </div>
  );
}
