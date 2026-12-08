"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import { AgentReview } from "@/components/admin/agents";

export default function AgentPage() {
  const { id } = useParams<{ id: string }>();
  return (
    <div className="max-w-6xl">
      <Link href="/admin/agents" className="mb-4 inline-block text-sm text-muted underline">
        Back to agents
      </Link>
      <AgentReview agentId={id} />
    </div>
  );
}
