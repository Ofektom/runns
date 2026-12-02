import type { Metadata } from "next";

import { ReviewScreen } from "@/components/order/review-screen";

export const metadata: Metadata = { title: "Check and pay" };

export default function ReviewPage() {
  return <ReviewScreen />;
}
