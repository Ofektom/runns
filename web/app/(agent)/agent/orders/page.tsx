import type { Metadata } from "next";

import { AgentOrders } from "@/components/agent/account";

export const metadata: Metadata = { title: "Orders" };

export default function AgentOrdersPage() {
  return <AgentOrders />;
}
