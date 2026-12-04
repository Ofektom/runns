import Link from "next/link";

import { Wordmark } from "@/components/brand/wordmark";
import { appHref } from "@/lib/hosts";
import { legalName } from "@/lib/site";

export function SiteFooter() {
  return (
    <footer className="mt-auto bg-primary text-cream">
      <div className="mx-auto flex max-w-6xl flex-col gap-4 px-5 py-10">
        <Wordmark size={30} tone="dark" />
        <p className="max-w-xl text-[15px] text-cream/90">
          Market shopping and delivery in Uyo, with every purchase shown to you before your money moves.
        </p>
        <nav aria-label="Footer">
          <ul className="flex flex-wrap gap-x-5 gap-y-2 text-[15px]">
            {[
              ["/privacy", "Privacy notice"],
              ["/terms", "Terms"],
              [appHref("/order/find"), "Find my order"],
              ["/become-an-agent", "Become an agent"],
            ].map(([href, label]) => (
              <li key={href}>
                <Link href={href} className="inline-flex min-h-11 items-center underline underline-offset-4">
                  {label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
        <p className="text-sm text-cream/80">Runns is a product of {legalName()}. Uyo, Akwa Ibom.</p>
      </div>
    </footer>
  );
}
