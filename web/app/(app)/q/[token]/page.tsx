import type { Metadata } from "next";

import { TopBar } from "@/components/app/top-bar";
import { QuoteScreen } from "@/components/order/quote-screen";

export const metadata: Metadata = { title: "Your quote", robots: { index: false, follow: false } };

export default function QuotePage() {
  return (
    <>
      <TopBar title="Your quote" />
      <main id="app-main" className="flex flex-1 flex-col px-4 pb-6">
        <QuoteScreen />
      </main>
    </>
  );
}
