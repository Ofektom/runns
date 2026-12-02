import type { Metadata } from "next";

import { ChooseScreen } from "@/components/order/choose-screen";

export const metadata: Metadata = { title: "Who runs it" };

export default function ChoosePage() {
  return <ChooseScreen />;
}
