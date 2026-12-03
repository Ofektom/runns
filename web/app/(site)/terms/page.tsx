import type { Metadata } from "next";

import { PageTitle } from "@/components/site/parts";
import { SiteHeader } from "@/components/site/site-header";
import { legalName } from "@/lib/site";

export const metadata: Metadata = { title: "Terms", alternates: { canonical: "/terms" } };

// Placeholder wording for the founder and a lawyer to replace before launch.
export default function TermsPage() {
  return (
    <>
      <SiteHeader current="/terms" />
      <main id="main" className="mx-auto flex w-full max-w-[720px] flex-col gap-5 px-5 py-8 text-base text-ink">
        <p className="rounded bg-warning-bg px-2 py-1 text-sm font-medium text-warning">[LEGAL] Draft terms, to be replaced before launch</p>
        <PageTitle eyebrow="Terms" title="Terms of use" />
        <p>Runns is a product of {legalName()}. These terms will cover ordering, payment, refunds, problems with items and how we handle your details.</p>
        <p>[LEGAL] Ordering and quotes · [LEGAL] Payment and refunds · [LEGAL] Problems with an order · [LEGAL] Agents and riders · [LEGAL] Liability · [LEGAL] Contact</p>
      </main>
    </>
  );
}
