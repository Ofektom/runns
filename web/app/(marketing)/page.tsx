import { Wordmark } from "@/components/brand/wordmark";

// Placeholder landing page; the real one is built in Phase 5 (docs/wireframes/png/landing.png).
export default function LandingPage() {
  return (
    <div className="flex flex-1 flex-col">
      <header className="bg-primary px-6 py-5">
        <Wordmark size={30} color="var(--cream)" />
      </header>
      <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col justify-center px-6 py-16">
        <h1 className="mb-3 text-4xl font-semibold text-ink">Your open-market shopper on WhatsApp.</h1>
        <p className="text-lg text-muted">
          Send your market list, and a verified Runns agent shops Itam or Akpan Andem and brings it to your door in
          Uyo. Your money is held safe until you confirm delivery.
        </p>
        <p className="mt-8 text-sm text-muted">Coming soon.</p>
      </main>
    </div>
  );
}
