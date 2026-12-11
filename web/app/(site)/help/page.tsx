import type { Metadata } from "next";
import Link from "next/link";

import { Faq, PageTitle } from "@/components/site/parts";
import { SiteHeader } from "@/components/site/site-header";
import { appHref } from "@/lib/hosts";

export const metadata: Metadata = {
  title: "Help",
  description: "Questions about ordering with Runns in Nigeria: the app, your agent, prices, safety and delivery times.",
  alternates: { canonical: "/help" },
};

const QUESTIONS = [
  { q: "Do I need to download an app or sign up?", a: "No. Runns opens in your phone browser. You only add your phone number when you pay." },
  {
    q: "Where will my agent shop?",
    a: "Wherever your items are at the right price, near you: one market or several, or a shop nearby. If a price has changed, your agent asks you first.",
  },
  { q: "What if an item costs more than I expected?", a: "The agent sends you a photo and the price. You approve the extra amount or skip the item." },
  {
    q: "Is my money safe?",
    a: "Yes. You pay Runns, not the agent. The agent gets money in parts as they shop, each part backed by a photo and price, and anything not spent comes back to you.",
  },
  { q: "Can I chat with my agent?", a: "Yes, inside the app. Agents never see your phone number, and you never see theirs." },
  { q: "How do I find my order again?", a: "Use the link we sent you, or tap Your orders and enter the phone number you ordered with. You'll see your recent orders and can order any of them again." },
  {
    q: "When do you deliver?",
    a: "Right away: your agent starts as soon as you pay and brings it the same day. Prefer a set time? Tap Book ahead and pick one. The app shows what's open before you pay.",
  },
];

export default function HelpPage() {
  return (
    <>
      <SiteHeader current="/help" />
      <main id="main" className="mx-auto flex w-full max-w-[720px] flex-col gap-8 px-5 py-8">
        <PageTitle eyebrow="Help" title="Questions, answered" intro="Can't find it here? Tap the WhatsApp button at the top and talk to us." />
        <Faq items={QUESTIONS} />
        <Link href={appHref("/order/find")} className="flex min-h-14 items-center justify-center rounded-2xl border border-line-strong bg-card text-lg font-semibold text-ink">
          Your orders
        </Link>
      </main>
    </>
  );
}
