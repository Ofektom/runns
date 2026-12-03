import type { Metadata } from "next";
import { Suspense } from "react";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { AgentScreen } from "@/components/app/screens/agent-screen";

export const metadata: Metadata = { title: "Your agent" };

export default function AgentPage() {
  return (
    <Suspense fallback={<RunnsLoader size={28} />}>
      <AgentScreen />
    </Suspense>
  );
}
