import type { Metadata } from "next";

import { ScanScreen } from "@/components/app/screens/scan-screen";

export const metadata: Metadata = { title: "Scan your list" };

export default function ScanPage() {
  return <ScanScreen />;
}
