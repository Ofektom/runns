import type { Metadata } from "next";
import { Suspense } from "react";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { OrderScreen } from "@/components/order/order-screen";

export const metadata: Metadata = { title: "Your order", robots: { index: false, follow: false } };

export default function OrderPage() {
  return (
    <Suspense fallback={<RunnsLoader size={28} />}>
      <OrderScreen />
    </Suspense>
  );
}
