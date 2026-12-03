import type { Metadata } from "next";
import { Suspense } from "react";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { LocationScreen } from "@/components/app/screens/location-screen";

export const metadata: Metadata = { title: "Delivery spot" };

export default function LocationPage() {
  return (
    <Suspense fallback={<RunnsLoader size={28} />}>
      <LocationScreen />
    </Suspense>
  );
}
