import { OrderScreen } from "@/components/agent/order-screen";

export default async function AgentOrderPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <OrderScreen orderId={id} />;
}
