import type { Metadata } from "next";
import { Suspense } from "react";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { ReportScreen } from "@/components/app/screens/report-screen";

export const metadata: Metadata = { title: "Report a problem", robots: { index: false, follow: false } };

export default function ReportPage() {
  return (
    <Suspense fallback={<RunnsLoader size={28} />}>
      <ReportScreen />
    </Suspense>
  );
}
