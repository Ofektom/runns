import { AgentChat } from "@/components/agent/chat";

export default async function AgentChatPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <AgentChat orderId={id} />;
}
