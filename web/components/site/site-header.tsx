import Link from "next/link";

import { MenuSheet } from "@/components/site/menu-sheet";
import { WhatsAppButton } from "@/components/brand/whatsapp-button";
import { Wordmark } from "@/components/brand/wordmark";
import { appHref } from "@/lib/hosts";
import { SITE_PAGES } from "@/lib/site";
import { cn } from "@/lib/utils";

/** The same header on every website page: wordmark, "Open the app", WhatsApp, menu; then the page pills. */
export function SiteHeader({ current }: { current: string }) {
  return (
    <header className="border-b border-line bg-card">
      <div className="mx-auto flex max-w-6xl items-center gap-2 px-5 py-3">
        <Link href="/" aria-label="Runns home" className="rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
          <Wordmark size={28} />
        </Link>
        <span className="flex-1" />
        <nav aria-label="Main" className="hidden items-center gap-1 lg:flex">
          {SITE_PAGES.slice(1).map((p) => (
            <Link
              key={p.href}
              href={p.href}
              aria-current={current === p.href ? "page" : undefined}
              className="rounded-full px-3 py-2 text-sm font-medium text-ink hover:bg-ground aria-[current=page]:text-primary"
            >
              {p.label}
            </Link>
          ))}
        </nav>
        <Link
          href={appHref()}
          className="inline-flex min-h-11 items-center rounded-2xl bg-primary px-4 text-[15px] font-semibold text-white hover:bg-primary-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2"
        >
          Open the app
        </Link>
        <WhatsAppButton size={26} />
        <MenuSheet current={current} />
      </div>
      <nav aria-label="Pages" className="mx-auto max-w-6xl overflow-x-auto px-5 pb-3 lg:hidden">
        <ul className="flex gap-2">
          {SITE_PAGES.map((p) => (
            <li key={p.href}>
              <Link
                href={p.href}
                aria-current={current === p.href ? "page" : undefined}
                className={cn(
                  "inline-flex min-h-11 items-center rounded-full border px-4 text-[15px] font-medium whitespace-nowrap",
                  current === p.href ? "border-primary bg-primary text-white" : "border-line-strong bg-card text-ink",
                )}
              >
                {p.label}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
    </header>
  );
}
