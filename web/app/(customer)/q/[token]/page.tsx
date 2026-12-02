import type { Metadata } from "next";

import { QuoteScreen } from "@/components/order/quote-screen";

export const metadata: Metadata = { title: "Your quote", robots: { index: false, follow: false } };

export default function QuotePage() {
  return <QuoteScreen />;
}
