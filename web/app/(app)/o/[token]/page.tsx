import type { Metadata } from "next";
import { Suspense } from "react";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { TrackingScreen } from "@/components/app/screens/tracking-screen";

export const metadata: Metadata = { title: "Your order", robots: { index: false, follow: false } };

export default function TrackingPage() {
  return (
    <Suspense fallback={<RunnsLoader size={28} />}>
      <TrackingScreen />
    </Suspense>
  );
}
