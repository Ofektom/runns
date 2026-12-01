import type { Metadata } from "next";
import { Suspense } from "react";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { Wordmark } from "@/components/brand/wordmark";

export const metadata: Metadata = { title: "Track your order", robots: { index: false, follow: false } };

async function TrackingBody({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return (
    <p className="text-sm text-muted" data-token-length={token.length}>
      Live tracking for your order will appear here.
    </p>
  );
}

// Placeholder; the tracking page is built in Phase 4 (docs/wireframes/png/customer-track.png).
export default function TrackPage({ params }: PageProps<"/track/[token]">) {
  return (
    <div className="flex flex-1 flex-col">
      <header className="bg-primary px-5 py-4">
        <Wordmark size={22} tone="dark" />
      </header>
      <main className="mx-auto w-full max-w-md flex-1 px-5 py-8">
        <h1 className="mb-2 text-xl font-semibold text-ink">Your order</h1>
        <Suspense fallback={<RunnsLoader size={28} />}>
          <TrackingBody params={params} />
        </Suspense>
      </main>
    </div>
  );
}
