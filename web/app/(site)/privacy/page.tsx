import type { Metadata } from "next";

import { SiteHeader } from "@/components/site/site-header";
import { COMPANY_RC_NUMBER, KOPKAD_SUITE_URL, legalName } from "@/lib/site";

export const metadata: Metadata = { title: "Privacy notice" };

// Placeholder wording for the founder to review (policy version 2026-12-draft).
export default function PrivacyPage() {
  return (
    <>
    <SiteHeader current="/privacy" />
    <article id="main" className="mx-auto w-full max-w-[720px] space-y-4 px-5 py-8 text-base text-ink">
      <p className="rounded bg-warning-bg px-2 py-1 text-xs font-medium text-warning">[FOUNDER TO REVIEW] Draft, version 2026-12-draft</p>
      <h1 className="text-2xl font-semibold">Privacy notice</h1>
      <p>
        Runns is part of the{" "}
        <a href={KOPKAD_SUITE_URL} className="underline underline-offset-4">
          Kopkad Suite
        </a>{" "}
        by {legalName()} (RC {COMPANY_RC_NUMBER}), [FOUNDER: registered address]. This notice explains what we collect
        when you order and why.
      </p>
      <h2 className="text-base font-semibold">What we collect</h2>
      <ul className="list-disc space-y-1 pl-5">
        <li>Your phone number and name, to confirm your order and contact you about it.</li>
        <li>Your delivery location and landmark, so the agent and rider can find you.</li>
        <li>Your shopping list (typed, a photo or file of it, or a voice note), the photos and prices of what is bought for you, and your chat with your agent or Runns support.</li>
        <li>Messages you send to Runns on WhatsApp or the website.</li>
      </ul>
      <h2 className="text-base font-semibold">How we use it</h2>
      <p>
        Only to handle your order: pricing your list, matching an agent, delivery, payments and resolving problems. Agents never
        see your phone number. We don&apos;t sell your data.
      </p>
      <h2 className="text-base font-semibold">How long we keep it</h2>
      <p>
        Order records as long as the law requires for payments. Rider location history for 30 days. Voice notes and raw
        messages for 30 days unless needed for a dispute. Chat messages, photos and voice notes for 180 days, as evidence if something goes wrong.
      </p>
      <h2 className="text-base font-semibold">Your choices</h2>
      <p>
        To see, correct or delete your data, message us on WhatsApp or write to [CONTACT EMAIL]. [FOUNDER TO REVIEW: Nigeria
        Data Protection Act 2023 details, controller and contact.]
      </p>
    </article>
    </>
  );
}
