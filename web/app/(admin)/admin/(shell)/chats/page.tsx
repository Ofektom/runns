import type { Metadata } from "next";

import { OrderChats } from "@/components/admin/order-chats";

export const metadata: Metadata = { title: "Order chats" };

export default function OrderChatsPage() {
  return (
    <div>
      <h1 className="text-[28px] font-semibold text-ink">Order chats</h1>
      <p className="mb-6 text-sm text-muted">Customers message Runns support here until agents join in Phase 4. Unread first.</p>
      <OrderChats />
    </div>
  );
}
