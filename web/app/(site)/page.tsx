import type { Metadata } from "next";
import Link from "next/link";

import { Slang } from "@/components/brand/slang";
import { Faq, HELD_SAFE_SITE, NumberedSteps, StartCta } from "@/components/site/parts";
import { SiteHeader } from "@/components/site/site-header";
import { FeeBand } from "@/components/site/fees";
import { coverageAnswer, coverageKicker, liveCities } from "@/lib/coverage";
import { serverCities } from "@/lib/coverage-server";

export const metadata: Metadata = {
  title: { absolute: "Runns · Your market runs, done for you" },
  description:
    "Send your market list. A verified agent shops it at the markets near you, shows you every item and its price, and brings it to your gate. No sign-up.",
  alternates: { canonical: "/" },
};

const STEPS = [
  { title: "Send your list", body: "Type it, snap your handwritten list, attach a file or record a voice note." },
  { title: "Choose your agent", body: "Best match, or pick a verified agent on foot, bicycle or motorbike." },
  { title: "Approve as they shop", body: "See the photo and price of every item. Anything over your budget needs your OK." },
  { title: "Get it at your gate", body: "Track your order live and give your PIN only when you have checked your items." },
];

const SERVICES = [
  { title: "Market shopping", body: "Fresh food and groceries from markets near you", live: true },
  { title: "Send a package", body: "Pick up and drop off across your city", live: false },
  { title: "Other errands", body: "Pharmacy, supermarket and more", live: false },
];

function AppPreview() {
  return (
    <div aria-hidden="true" className="mx-auto w-full max-w-sm rounded-[28px] bg-cream p-5 text-ink shadow-xl">
      <p className="text-sm font-semibold text-muted">Your list</p>
      <ul className="mt-3 flex flex-col gap-2 text-[15px]">
        {[
          ["Garri, white · 2 paint", "≈ ₦6,800"],
          ["Ugwu · spend up to", "₦1,000"],
          ["Tomatoes · spend up to", "₦2,000"],
          ["Crayfish · 2 mudu", "≈ ₦2,600"],
        ].map(([a, b]) => (
          <li key={a} className="flex justify-between rounded-2xl bg-card px-4 py-3">
            <span>{a}</span>
            <span className="font-semibold">{b}</span>
          </li>
        ))}
      </ul>
      <p className="mt-4 rounded-2xl bg-primary px-4 py-3 text-center font-semibold text-white">Choose your agent</p>
    </div>
  );
}

export default async function HomePage() {
  const cities = await serverCities();
  const live = liveCities(cities);
  return (
    <>
      <SiteHeader current="/" />
      <main id="main" className="flex flex-col">
        <section className="md:bg-primary md:text-cream">
          <div className="mx-auto grid max-w-6xl gap-10 px-5 py-8 md:grid-cols-[1.15fr_1fr] md:items-center md:py-20">
            <div className="flex flex-col gap-5">
              <p className="text-sm font-semibold tracking-[0.12em] text-primary uppercase md:text-amber-light">{coverageKicker(cities)}</p>
              <h1 className="font-heading text-[38px] leading-[1.08] font-semibold tracking-tight text-ink md:text-6xl md:text-white">
                Your market <Slang tone="light-then-dark">runs</Slang>, done for you
              </h1>
              <p className="text-lg leading-relaxed text-muted md:text-cream/90">
                Send your market list. A verified agent shops it at the markets near you, shows you every item and its price,
                and brings it to your gate. No sign-up.
              </p>
              <StartCta className="md:w-fit md:bg-amber md:text-ink md:hover:bg-amber-dark" />
            </div>
            <div className="hidden md:block">
              <AppPreview />
            </div>
          </div>
        </section>

        <div className="mx-auto flex w-full max-w-6xl flex-col gap-12 px-5 py-10 md:py-16">
          <section aria-labelledby="what" className="flex flex-col gap-3">
            <h2 id="what" className="font-heading text-[28px] font-semibold text-ink md:text-4xl md:text-primary">
              What we do
            </h2>
            <p className="text-base text-muted">Start with market shopping; more errands are on the way.</p>
            <ul className="grid gap-3 md:grid-cols-3">
              {SERVICES.map((s) => (
                <li
                  key={s.title}
                  className={s.live ? "rounded-[20px] border-2 border-primary bg-mint p-5" : "flex items-start justify-between gap-3 rounded-[20px] border border-line-strong bg-[#f1efe8] p-5"}
                >
                  <span>
                    <span className={s.live ? "block text-lg font-semibold text-ink" : "block text-lg font-semibold text-muted"}>{s.title}</span>
                    <span className="block text-[15px] text-muted">{s.body}</span>
                  </span>
                  {!s.live ? <span className="rounded-full bg-line-strong px-3 py-1 text-sm font-semibold text-ink">Coming soon</span> : null}
                </li>
              ))}
            </ul>
          </section>

          <section aria-labelledby="how" className="flex flex-col gap-5">
            <h2 id="how" className="font-heading text-[28px] font-semibold text-ink md:text-4xl md:text-primary">
              How it works
            </h2>
            <div className="md:hidden">
              <NumberedSteps steps={STEPS} />
            </div>
            <ol className="hidden gap-4 md:grid md:grid-cols-4">
              {STEPS.map((s, i) => (
                <li key={s.title} className="rounded-2xl border border-line bg-card p-5">
                  <span className="font-heading text-3xl font-semibold text-primary">{i + 1}</span>
                  <h3 className="mt-3 font-semibold text-ink">{s.title}</h3>
                  <p className="mt-2 text-sm text-muted">{s.body}</p>
                </li>
              ))}
            </ol>
            <Link
              href="/how-it-works"
              className="flex min-h-14 items-center justify-center rounded-2xl border border-line-strong bg-card text-lg font-semibold text-ink md:w-fit md:px-8"
            >
              See how it works
            </Link>
          </section>

          <section aria-labelledby="price" className="hidden gap-8 md:grid md:grid-cols-2 md:items-center">
            <div>
              <h2 id="price" className="font-heading text-4xl font-semibold text-primary">
                You set the price. Not the trader.
              </h2>
              <p className="mt-4 text-lg text-ink">
                Write an amount next to an item and that is the most that gets spent: your agent buys the best portion that money
                gets. Write a quantity instead and we price it from this week&apos;s Uyo market prices first, so you never
                under-budget.
              </p>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="rounded-2xl bg-primary p-5 text-cream">
                <p className="text-xs font-semibold tracking-widest text-amber-light uppercase">By amount</p>
                <p className="mt-2 font-heading text-2xl font-semibold text-white">“Pepper ₦1,500”</p>
                <p className="mt-2 text-sm">At most ₦1,500 spent. The price never changes.</p>
              </div>
              <div className="rounded-2xl border border-line bg-card p-5">
                <p className="text-xs font-semibold tracking-widest text-primary uppercase">By quantity</p>
                <p className="mt-2 font-heading text-2xl font-semibold text-ink">“Garri, 2 paint buckets”</p>
                <p className="mt-2 text-sm text-muted">Priced from this week&apos;s market plus a small buffer. Leftover comes back to you.</p>
              </div>
            </div>
          </section>

          <FeeBand />

          <section aria-labelledby="where" className="flex flex-col gap-3">
            <h2 id="where" className="font-heading text-[28px] font-semibold text-ink md:text-4xl md:text-primary">
              Where we deliver
            </h2>
            <p className="text-base text-muted">
              {live.length ? `Across ${live.map((c) => c.name).join(", ")}. ` : ""}Your agent buys each item wherever the price is
              right.
            </p>
            {live.length ? (
            <svg viewBox="0 0 470 220" role="img" aria-label={`Map of the ${live[0].name} delivery area`} className="w-full max-w-2xl rounded-[20px] border border-line bg-[#eef1ee]">
              <rect x="0" y="60" width="470" height="14" fill="#fbfcfb" transform="rotate(-3 235 67)" />
              <rect x="0" y="150" width="470" height="14" fill="#fbfcfb" transform="rotate(-2 235 157)" />
              <rect x="150" y="0" width="16" height="220" fill="#fbfcfb" transform="rotate(5 158 110)" />
              <ellipse cx="235" cy="110" rx="195" ry="92" fill="#d6ecdf" fillOpacity="0.75" stroke="#2e9e5b" strokeDasharray="6 6" />
              <text x="235" y="116" textAnchor="middle" fontSize="18" fontWeight="600" fill="#075E54">
                {live[0].name}
              </text>
            </svg>
            ) : null}
          </section>

          <section aria-labelledby="family" className="hidden gap-8 md:grid md:grid-cols-2 md:items-center">
            <div>
              <h2 id="family" className="font-heading text-4xl font-semibold text-primary">
                Send market <Slang>runs</Slang> to family in Uyo
              </h2>
              <p className="mt-4 text-lg text-ink">
                Living in Lagos, London or Houston? Send Mama&apos;s list, and see every item&apos;s photo and the delivery
                confirmation yourself.
              </p>
              <StartCta className="mt-6 w-fit" />
            </div>
            <div className="flex aspect-[4/3] items-center justify-center rounded-3xl bg-[#e8e2d3] p-6 text-center text-sm text-muted">
              [PHOTO: a real delivery in Uyo, with consent]
            </div>
          </section>

          <section aria-labelledby="safe" className="rounded-[24px] border-2 border-mint-line bg-mint p-6 md:max-w-3xl">
            <h2 id="safe" className="font-heading text-2xl font-semibold text-ink">
              Your money is held safe
            </h2>
            <p className="mt-2 text-lg leading-relaxed text-ink">{HELD_SAFE_SITE}</p>
            <Link href="/pricing" className="mt-3 inline-flex min-h-11 items-center text-lg font-semibold text-primary underline underline-offset-4">
              How pricing and safety work
            </Link>
          </section>

          <section aria-labelledby="agents" className="hidden rounded-3xl bg-primary p-10 text-cream md:grid md:grid-cols-[1.2fr_1fr] md:gap-8">
            <div>
              <p className="text-xs font-semibold tracking-widest text-amber-light uppercase">Earn with Runns</p>
              <h2 id="agents" className="mt-2 font-heading text-4xl font-semibold text-white">
                No okada? No problem.
              </h2>
              <p className="mt-4 text-cream/90">
                Shop on foot, ride a bicycle, or deliver on a motorbike. You never use your own money to buy customers&apos; food.
              </p>
              <Link href="/become-an-agent" className="mt-6 inline-flex min-h-12 items-center rounded-full bg-amber px-6 font-semibold text-ink hover:bg-amber-dark">
                Become an agent
              </Link>
            </div>
            <ul className="grid content-center gap-3 text-sm">
              {[
                ["Market agent", "Shop on foot in markets and shops near the customer"],
                ["Bicycle rider", "Shop and deliver short trips, earn both fees"],
                ["Motorbike rider", "Longer trips, heavy lists and hand-offs"],
              ].map(([role, text]) => (
                <li key={role} className="rounded-xl bg-white/10 p-4">
                  <span className="block font-semibold text-white">{role}</span>
                  {text}
                </li>
              ))}
            </ul>
          </section>

          <section aria-labelledby="faq" className="hidden md:mx-auto md:flex md:w-full md:max-w-3xl md:flex-col md:gap-5">
            <h2 id="faq" className="font-heading text-4xl font-semibold text-primary">
              Questions
            </h2>
            <Faq
              items={[
                { q: "What if an item is spoiled or wrong?", a: "Tap \"Report a problem\" at your door. We compare the market photo with what you received and sort it out." },
                { q: "Can I send a voice note?", a: "Yes, in English, up to 2 minutes. You can also type, snap a handwritten list or attach a file." },
                { q: "When do you deliver?", a: "Right away: your agent starts as soon as you pay. Or book ahead for a time that suits you." },
                { q: "Which areas do you cover?", a: coverageAnswer(cities) },
              ]}
            />
          </section>

          <StartCta className="md:hidden" />
        </div>

        <section className="hidden bg-amber md:block">
          <div className="mx-auto flex max-w-6xl items-center justify-between gap-6 px-5 py-12">
            <h2 className="font-heading text-4xl font-semibold text-primary">Market day without the market stress.</h2>
            <StartCta className="w-fit" />
          </div>
        </section>
      </main>
    </>
  );
}
