import type { Metadata } from "next";

import { FindScreen } from "@/components/order/find-screen";

export const metadata: Metadata = { title: "Find my order" };

export default function FindPage() {
  return <FindScreen />;
}
