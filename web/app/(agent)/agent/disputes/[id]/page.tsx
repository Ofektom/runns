import { DisputeScreen } from "@/components/agent/dispute-screen";

export default async function AgentDisputePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <DisputeScreen disputeId={id} />;
}
