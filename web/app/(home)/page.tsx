import type { Metadata } from "next";
import Link from "next/link";

import { WhatsAppButton } from "@/components/brand/whatsapp-button";
import { Slang } from "@/components/brand/slang";
import { Wordmark } from "@/components/brand/wordmark";
import { DeliveryLine, DeliveryTimes, HomeMap, MinimumBasket } from "@/components/home/live-bits";
import { QuickList } from "@/components/home/quick-list";

export const metadata: Metadata = {
  title: { absolute: "Runns · Your market “runs”, done for you" },
  description:
    "Tell us what to buy from Itam or Akpan Andem. A verified Runns agent shops for you and brings it to your door in Uyo. No sign-up.",
};

const STEPS = [
  { title: "Tell us what to buy", body: "Type it in your own words, paste the list you'd send a friend, or add items one by one." },
  { title: "Drop your pin, pick a time", body: "Use your current location, add a landmark, and choose when it should arrive." },
  { title: "Watch it get bought", body: "Your agent shops the market and shows you a photo and price for every item." },
  { title: "Check, then confirm", body: "Inspect everything at your door. Money you didn't spend comes back to you." },
];

const QUESTIONS: Array<{ q: string; a: React.ReactNode }> = [
  {
    q: "Do I need an account or an app?",
    a: "No. Order right here or on WhatsApp. We confirm your phone number with a one-time code, and that's it.",
  },
  {
    q: "What if an item is spoiled or wrong?",
    a: 'Tap "Report a problem" at your door. We compare the market photo with what you received and sort it out.',
  },
  { q: "When do you deliver?", a: <DeliveryTimes /> },
  {
    q: "Which areas do you cover?",
    a: "Uyo, starting around Itam and Akpan Andem markets. Drop your pin and we confirm straight away.",
  },
  {
    q: "Can I talk to my agent?",
    a: "Yes, through Runns once they start your order. Your phone number stays private, and so does theirs.",
  },
];

function Cta({ href, children, tone = "amber" }: { href: string; children: React.ReactNode; tone?: "amber" | "green" }) {
  const look =
    tone === "amber"
      ? "bg-amber text-ink hover:bg-amber-dark focus-visible:ring-ink"
      : "bg-primary text-primary-foreground hover:bg-primary-dark focus-visible:ring-primary";
  return (
    <Link
      href={href}
      className={`inline-flex h-12 items-center justify-center rounded-full px-6 text-base font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 ${look}`}
    >
      {children}
    </Link>
  );
}

export default function HomePage() {
  return (
    <div className="flex flex-1 flex-col bg-cream">
      {/* Hero */}
      <section className="bg-primary text-cream">
        <header className="mx-auto flex w-full max-w-6xl items-center justify-between gap-4 px-5 py-4">
          <Wordmark size={28} tone="dark" />
          <nav aria-label="Main" className="flex items-center gap-1 text-sm sm:gap-4">
            <a href="#how" className="hidden rounded px-2 py-2 hover:underline sm:inline">
              How it works
            </a>
            <a href="#price" className="hidden rounded px-2 py-2 hover:underline sm:inline">
              Prices
            </a>
            <Link href="/agent" className="rounded px-2 py-2 hover:underline">
              Become an agent
            </Link>
            <WhatsAppButton />
          </nav>
        </header>

        <div className="mx-auto grid w-full max-w-6xl gap-10 px-5 pt-6 pb-14 md:grid-cols-[1.1fr_1fr] md:items-center md:pt-10 md:pb-20">
          <div>
            <p className="text-xs font-semibold tracking-[0.2em] text-amber-light uppercase">Itam · Akpan Andem · Uyo</p>
            <h1 className="mt-3 font-heading text-4xl leading-[1.05] font-semibold text-white sm:text-5xl md:text-6xl">
              Your market <Slang tone="dark">runs</Slang>, done for you.
            </h1>
            <p className="mt-5 max-w-xl text-lg text-cream/90">
              Tell us what to buy. A verified Runns agent shops the market at the price you set and brings it to your
              door. No sign-up, no app, no surprise prices.
            </p>
            <DeliveryLine className="mt-4 text-sm font-medium text-amber-light" />
            <ul className="mt-6 flex flex-wrap gap-x-5 gap-y-2 text-sm text-cream/90">
              {["Money held safe until you confirm delivery", "A photo of every item", "ID-verified agents"].map((t) => (
                <li key={t} className="flex items-center gap-2">
                  <span aria-hidden="true" className="flex size-5 items-center justify-center rounded-full bg-bright/25 text-[11px] text-white">
                    ✓
                  </span>
                  {t}
                </li>
              ))}
            </ul>
          </div>
          <QuickList />
        </div>
      </section>

      {/* Market and agents */}
      <section className="mx-auto grid w-full max-w-6xl gap-8 px-5 py-14 md:grid-cols-2 md:items-center md:py-20">
        <div>
          <h2 className="font-heading text-3xl font-semibold text-primary sm:text-4xl">Too busy for the market?</h2>
          <p className="mt-4 text-lg text-ink">
            Runns agents shop Itam and Akpan Andem every day. Choose the nearest one when you order, or let us pick the
            best agent who&apos;s free. They walk, cycle or ride, and your order is tracked from the market to your door.
          </p>
          <div className="mt-6 flex flex-wrap gap-3">
            <Cta href="/order" tone="green">
              Get the nearest agent
            </Cta>
            <Link href="/order/find" className="inline-flex h-12 items-center px-2 text-base font-medium text-primary underline underline-offset-4">
              Find my order
            </Link>
          </div>
        </div>
        <HomeMap />
      </section>

      {/* How it works */}
      <section id="how" className="mx-auto w-full max-w-6xl scroll-mt-6 px-5 pb-14 md:pb-20">
        <h2 className="font-heading text-3xl font-semibold text-primary sm:text-4xl">From list to doorstep in four steps</h2>
        <ol className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {STEPS.map((step, i) => (
            <li key={step.title} className="rounded-2xl border border-line bg-card p-5">
              <span className="font-heading text-3xl font-semibold text-primary">{i + 1}</span>
              <h3 className="mt-3 font-semibold text-ink">{step.title}</h3>
              <p className="mt-2 text-sm text-muted">{step.body}</p>
            </li>
          ))}
        </ol>
      </section>

      {/* You set the price */}
      <section id="price" className="scroll-mt-6 bg-[#f3eedf]">
        <div className="mx-auto grid w-full max-w-6xl gap-8 px-5 py-14 md:grid-cols-2 md:items-center md:py-20">
          <div>
            <h2 className="font-heading text-3xl font-semibold text-primary sm:text-4xl">You set the price. Not the trader.</h2>
            <p className="mt-4 text-lg text-ink">
              Write an amount next to an item and that is exactly what gets spent: your agent buys the best portion that
              money gets. Write a quantity instead and we price it from this week&apos;s Uyo market prices first, so you
              never under-budget.
            </p>
            <p className="mt-4 text-sm text-muted">
              Shopping, delivery and a small service fee are shown in full before you pay. Minimum food budget{" "}
              <MinimumBasket />.
            </p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="rounded-2xl bg-primary p-5 text-cream">
              <p className="text-xs font-semibold tracking-widest text-amber-light uppercase">By amount</p>
              <p className="mt-2 font-heading text-2xl font-semibold text-white">&ldquo;Pepper 1500&rdquo;</p>
              <p className="mt-2 text-sm">Exactly ₦1,500 spent. The price never changes.</p>
            </div>
            <div className="rounded-2xl border border-line bg-card p-5">
              <p className="text-xs font-semibold tracking-widest text-primary uppercase">By quantity</p>
              <p className="mt-2 font-heading text-2xl font-semibold text-ink">&ldquo;Garri 2 paint&rdquo;</p>
              <p className="mt-2 text-sm text-muted">Priced from this week&apos;s market plus a small buffer. Leftover comes back to you.</p>
            </div>
          </div>
        </div>
      </section>

      {/* Agents */}
      <section className="mx-auto w-full max-w-6xl px-5 py-14 md:py-20">
        <div className="grid gap-8 rounded-3xl bg-primary p-7 text-cream md:grid-cols-[1.2fr_1fr] md:p-10">
          <div>
            <p className="text-xs font-semibold tracking-widest text-amber-light uppercase">Earn with Runns</p>
            <h2 className="mt-2 font-heading text-3xl font-semibold text-white sm:text-4xl">No okada? No problem.</h2>
            <p className="mt-4 text-cream/90">
              Shop inside Itam or Akpan Andem on foot, ride a bicycle, or deliver on a motorbike. You never use your own
              money to buy customers&apos; food.
            </p>
            <div className="mt-6">
              <Cta href="/agent">Become an agent</Cta>
            </div>
          </div>
          <ul className="grid content-center gap-3 text-sm">
            {[
              ["Walker", "Shop on foot, then deliver by keke, taxi or a Runns rider"],
              ["Bicycle agent", "Shop and deliver short runs"],
              ["Motorbike rider", "Long runs, heavy lists and hand-offs from walkers"],
            ].map(([role, text]) => (
              <li key={role} className="rounded-xl bg-white/10 p-4">
                <span className="block font-semibold text-white">{role}</span>
                {text}
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* Questions */}
      <section className="mx-auto w-full max-w-3xl px-5 pb-14 md:pb-20">
        <h2 className="font-heading text-3xl font-semibold text-primary">Questions</h2>
        <div className="mt-6 space-y-3">
          {QUESTIONS.map(({ q, a }) => (
            <details key={q} className="group rounded-2xl border border-line bg-card p-5">
              <summary className="cursor-pointer list-none font-semibold text-ink marker:hidden">
                <span aria-hidden="true" className="mr-2 inline-block transition-transform group-open:rotate-90">
                  ▸
                </span>
                {q}
              </summary>
              <p className="mt-3 text-sm text-muted">{a}</p>
            </details>
          ))}
        </div>
      </section>

      {/* Closing band */}
      <section className="bg-amber">
        <div className="mx-auto flex w-full max-w-6xl flex-col items-start justify-between gap-6 px-5 py-12 md:flex-row md:items-center">
          <h2 className="font-heading text-3xl font-semibold text-primary sm:text-4xl">Market day without the market stress.</h2>
          <Cta href="/order" tone="green">
            Start my market run
          </Cta>
        </div>
      </section>

      <footer className="mx-auto flex w-full max-w-6xl flex-wrap gap-x-5 gap-y-2 px-5 py-6 text-xs text-muted">
        <span>© Runns · [COMPANY LEGAL NAME]</span>
        <Link href="/privacy" className="underline">
          Privacy notice
        </Link>
        <Link href="/order/find" className="underline">
          Find my order
        </Link>
        <Link href="/agent" className="underline">
          Agents
        </Link>
      </footer>
    </div>
  );
}
