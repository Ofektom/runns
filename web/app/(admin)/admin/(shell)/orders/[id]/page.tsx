"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import { OrderLedger } from "@/components/admin/finance";

export default function AdminOrderPage() {
  const { id } = useParams<{ id: string }>();
  return (
    <div className="max-w-5xl">
      <Link href="/admin/finance/refunds" className="mb-4 inline-block text-sm text-muted underline">
        Back to Finance
      </Link>
      <OrderLedger orderId={id} />
    </div>
  );
}
