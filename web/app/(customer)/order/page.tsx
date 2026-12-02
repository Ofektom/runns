import type { Metadata } from "next";
import { Suspense } from "react";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { StartScreen } from "@/components/order/start-screen";

export const metadata: Metadata = { title: "Start an order" };

export default function StartPage() {
  return (
    <Suspense fallback={<RunnsLoader size={28} />}>
      <StartScreen />
    </Suspense>
  );
}
