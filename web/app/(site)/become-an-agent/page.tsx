import type { Metadata } from "next";

import { NumberedSteps, PageTitle } from "@/components/site/parts";
import { SiteHeader } from "@/components/site/site-header";
import { whatsappChatUrl } from "@/lib/whatsapp";

export const metadata: Metadata = {
  title: "Become an agent",
  description: "Know the market? Shop for busy families in Uyo or deliver their orders. Clear pay for each order.",
  alternates: { canonical: "/become-an-agent" },
};

const WAYS = [
  { title: "Market agent", body: "Shop on foot in markets and shops near the customer", pay: "Shopping fee" },
  { title: "Bicycle rider", body: "Shop and deliver short trips, earn both fees", pay: "Both fees", popular: true },
  { title: "Motorbike rider", body: "Longer trips, heavy lists and hand-offs from market agents", pay: "Delivery fee" },
];

/** "Apply on WhatsApp": the Runns chat with "Agent" typed in (one-to-one wa.me only). */
function applyUrl(): string | null {
  const base = whatsappChatUrl(process.env.NEXT_PUBLIC_WHATSAPP_CHAT_URL);
  if (!base) return null;
  const url = new URL(base);
  url.searchParams.set("text", "Agent");
  return url.toString();
}

export default function BecomeAnAgentPage() {
  const apply = applyUrl();
  return (
    <>
      <SiteHeader current="/become-an-agent" />
      <main id="main" className="mx-auto flex w-full max-w-[720px] flex-col gap-10 px-5 py-8">
        <PageTitle
          eyebrow="Join the first intake"
          title="Know the market? Earn with Runns"
          intro="Shop for busy families in Uyo or deliver their orders. Clear pay for each order, and you never spend your own money on a customer's goods."
        />
        {apply ? (
          <a
            href={apply}
            target="_blank"
            rel="noopener noreferrer"
            className="flex min-h-14 items-center justify-center rounded-2xl bg-bright px-6 text-lg font-semibold text-ink hover:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2"
          >
            Apply on WhatsApp
          </a>
        ) : (
          <p className="rounded-2xl bg-card p-4 text-base">Applications open on WhatsApp soon.</p>
        )}
        <section aria-labelledby="ways" className="flex flex-col gap-3">
          <h2 id="ways" className="font-heading text-[28px] font-semibold text-ink">
            Ways to work
          </h2>
          <ul className="flex flex-col gap-3">
            {WAYS.map((w) => (
              <li key={w.title} className={w.popular ? "rounded-[20px] border-2 border-primary bg-mint p-5" : "rounded-[20px] border border-line-strong bg-card p-5"}>
                <span className="flex items-start justify-between gap-3">
                  <span>
                    <span className="flex items-center gap-2 text-lg font-semibold text-ink">
                      {w.title}
                      {w.popular ? <span className="rounded-full bg-success-bg px-2.5 py-0.5 text-sm text-primary">Popular</span> : null}
                    </span>
                    <span className="block text-base text-muted">{w.body}</span>
                  </span>
                  <span className="font-heading text-base font-semibold whitespace-nowrap text-ink">{w.pay}</span>
                </span>
              </li>
            ))}
          </ul>
        </section>
        <section aria-labelledby="joining" className="flex flex-col gap-4">
          <h2 id="joining" className="font-heading text-[28px] font-semibold text-ink">
            How joining works
          </h2>
          <NumberedSteps
            steps={[
              { title: "Apply", body: "Send \"Agent\" or \"Rider\" on WhatsApp and answer six short questions." },
              { title: "Screening", body: "Bring a valid ID. We check it, take a selfie, and ask you to price five items in a market near you." },
              { title: "Training", body: "Half a day on the agent app, photo and price proof, and how money is released." },
              { title: "Start earning", body: "Take orders in the app or on WhatsApp. Pay goes to your bank at the end of each day." },
            ]}
          />
        </section>
        <section aria-labelledby="need" className="rounded-[24px] border border-line-strong bg-card p-6">
          <h2 id="need" className="font-heading text-2xl font-semibold text-ink">
            What you need
          </h2>
          <ul className="mt-3 list-disc space-y-1.5 pl-6 text-lg text-ink">
            <li>A smartphone with WhatsApp</li>
            <li>A valid ID (NIN slip, voter&apos;s card or driver&apos;s licence)</li>
            <li>A bank account in your name</li>
            <li>A bicycle or motorbike, if you want to deliver</li>
          </ul>
        </section>
      </main>
    </>
  );
}
