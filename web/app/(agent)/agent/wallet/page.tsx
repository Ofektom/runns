import type { Metadata } from "next";

import { AgentWallet } from "@/components/agent/account";

export const metadata: Metadata = { title: "Wallet" };

export default function AgentWalletPage() {
  return <AgentWallet />;
}
