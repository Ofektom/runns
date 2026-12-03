import type { Metadata } from "next";
import Link from "next/link";

import { FeeBandsSection, FeeExampleSection } from "@/components/site/fees";
import { NumberedSteps, PageTitle } from "@/components/site/parts";
import { SiteHeader } from "@/components/site/site-header";

export const metadata: Metadata = {
  title: "Pricing and safety",
  description: "You pay for your shopping plus three small fees, shown before you pay. How your money is kept safe.",
  alternates: { canonical: "/pricing" },
};

export default function PricingPage() {
  return (
    <>
      <SiteHeader current="/pricing" />
      <main id="main" className="mx-auto flex w-full max-w-[720px] flex-col gap-10 px-5 py-8">
        <PageTitle
          eyebrow="Pricing and safety"
          title="Simple fees, shown before you pay"
          intro="You pay for your shopping plus three small fees. You see the total before you pay, and nothing is added later without your OK."
        />
        <FeeExampleSection />
        <section aria-labelledby="fees" className="flex flex-col gap-3">
          <h2 id="fees" className="font-heading text-[28px] font-semibold text-ink">
            The fees
          </h2>
          <FeeBandsSection />
        </section>
        <section aria-labelledby="safe" className="flex flex-col gap-4">
          <h2 id="safe" className="font-heading text-[28px] font-semibold text-ink">
            How your money is kept safe
          </h2>
          <NumberedSteps
            steps={[
              { title: "You pay Runns", body: "Not the agent. Your money is held safe from the moment you pay." },
              { title: "Released as they shop", body: "The agent gets money in parts, each backed by a photo and price you can see." },
              { title: "Your PIN, your call", body: "Give your PIN only after checking your items." },
              { title: "Change comes back", body: "Anything not spent returns to you." },
            ]}
          />
        </section>
        <section aria-labelledby="details" className="rounded-[24px] border border-line-strong bg-card p-6">
          <h2 id="details" className="font-heading text-2xl font-semibold text-ink">
            Your details
          </h2>
          <p className="mt-2 text-lg text-ink">
            No account and no password. We use your phone number and address only for your order and its delivery.{" "}
            <Link href="/privacy" className="font-semibold text-primary underline">
              Read the privacy notice
            </Link>
            .
          </p>
        </section>
      </main>
    </>
  );
}
