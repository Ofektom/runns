import type { Metadata } from "next";

import { AgentProfile } from "@/components/agent/account";

export const metadata: Metadata = { title: "Profile" };

export default function AgentProfilePage() {
  return <AgentProfile />;
}
