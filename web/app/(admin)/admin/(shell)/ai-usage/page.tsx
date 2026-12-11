import type { Metadata } from "next";

import { AiUsagePanel } from "@/components/admin/ai-usage";

export const metadata: Metadata = { title: "AI usage" };

export default function AiUsagePage() {
  return <AiUsagePanel />;
}
