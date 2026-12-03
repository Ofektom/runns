import type { Metadata } from "next";

import { PageTitle, StartCta } from "@/components/site/parts";
import { SiteHeader } from "@/components/site/site-header";

export const metadata: Metadata = {
  title: "How it works",
  description: "Send your list, choose your agent, approve as they shop and get it at your gate. Everything in your phone browser.",
  alternates: { canonical: "/how-it-works" },
};

function Step({ n, title, children, demo }: { n: number; title: string; children: React.ReactNode; demo: React.ReactNode }) {
  return (
    <section aria-labelledby={`step-${n}`} className="flex flex-col gap-3">
      <h2 id={`step-${n}`} className="font-heading text-[26px] font-semibold text-ink">
        {n}. {title}
      </h2>
      <p className="text-lg leading-relaxed text-muted">{children}</p>
      <div aria-hidden="true">{demo}</div>
    </section>
  );
}

export default function HowItWorksPage() {
  return (
    <>
      <SiteHeader current="/how-it-works" />
      <main id="main" className="mx-auto flex w-full max-w-[720px] flex-col gap-10 px-5 py-8">
        <PageTitle eyebrow="How it works" title="Four steps from list to gate" intro="Everything happens in the Runns app in your phone browser. No download, no account." />
        <Step
          n={1}
          title="Send your list"
          demo={
            <div className="flex flex-col gap-3">
              <div className="rounded-[20px] border border-line-strong bg-card p-4">
                <p className="text-lg font-semibold">Ugwu</p>
                <div className="mt-2 grid grid-cols-2 overflow-hidden rounded-xl border border-line-strong text-center text-sm font-semibold">
                  <span className="bg-primary py-2 text-white">Spend up to</span>
                  <span className="py-2">Quantity</span>
                </div>
                <p className="mt-2 flex justify-between text-base">
                  <span>Max spend ₦1,000</span>
                  <span className="font-semibold">up to ₦1,000</span>
                </p>
              </div>
              <div className="rounded-[20px] border border-line-strong bg-card p-4">
                <p className="text-lg font-semibold">Crayfish</p>
                <div className="mt-2 grid grid-cols-2 overflow-hidden rounded-xl border border-line-strong text-center text-sm font-semibold">
                  <span className="py-2">Spend up to</span>
                  <span className="bg-primary py-2 text-white">Quantity</span>
                </div>
                <p className="mt-2 flex justify-between text-base">
                  <span>How many: 2 mudu</span>
                  <span className="font-semibold">about ₦2,600</span>
                </p>
                <p className="text-sm text-muted">This week ₦1,200 / mudu + buffer</p>
              </div>
              <p className="text-[15px] text-muted">
                <strong>Spend up to</strong> means the agent buys the best they can for that amount. <strong>Quantity</strong> is
                priced from this week&apos;s market prices plus a small buffer; anything over needs your OK.
              </p>
            </div>
          }
        >
          Type it, scan a handwritten list, attach a photo or PDF, or record a voice note in English. We read it and turn it into
          items you can edit.
        </Step>
        <Step
          n={2}
          title="Choose your agent"
          demo={
            <div className="flex flex-col gap-3">
              <div className="flex items-center justify-between rounded-[20px] border-2 border-primary bg-mint p-4">
                <span>
                  <span className="block font-semibold">Bicycle</span>
                  <span className="text-sm text-muted">One agent shops and rides it to you</span>
                </span>
                <span className="font-semibold">from ₦2,490</span>
              </div>
              <div className="flex items-center gap-3 rounded-[20px] border border-line-strong bg-card p-4">
                <span className="flex size-12 items-center justify-center rounded-full bg-avatar font-semibold text-avatar-ink">AE</span>
                <span className="flex-1">
                  <span className="block font-semibold">Aniekan E.</span>
                  <span className="text-sm text-muted">★ 4.9 · 212 orders</span>
                </span>
                <span className="text-sm text-muted">1.2 km</span>
              </div>
            </div>
          }
        >
          Pick how it gets to you, then take the best match or choose one of the agents near you.
        </Step>
        <Step
          n={3}
          title="Approve as they shop"
          demo={
            <div className="rounded-[20px] border-2 border-[#f2c58a] bg-[#fff8ef] p-4">
              <p className="text-sm font-semibold tracking-wide text-warning uppercase">Needs your OK</p>
              <p className="mt-2 font-semibold">Crayfish · 2 mudu · ₦2,900</p>
              <p className="text-sm">₦300 over the estimate</p>
              <div className="mt-3 grid grid-cols-2 gap-2">
                <span className="rounded-xl bg-primary py-3 text-center font-semibold text-white">Approve +₦300</span>
                <span className="rounded-xl border border-line-strong bg-card py-3 text-center font-semibold">Skip item</span>
              </div>
            </div>
          }
        >
          Each purchase arrives with a photo and price. A small difference (up to 5% or ₦200) is approved for you and noted in the
          chat; anything more needs your OK. No answer in 10 minutes means the item is skipped and its money stays yours.
        </Step>
        <Step
          n={4}
          title="Track it to your gate"
          demo={
            <div className="rounded-[20px] bg-success-bg p-5">
              <p className="text-sm font-semibold tracking-wide text-primary uppercase">Your delivery PIN</p>
              <p className="mt-2 font-heading text-4xl font-semibold tracking-[0.4em] text-ink">4729</p>
            </div>
          }
        >
          Follow your order on a live map, chat with your agent in the app, and give your delivery PIN only after you have checked
          your items.
        </Step>
        <StartCta />
      </main>
    </>
  );
}
