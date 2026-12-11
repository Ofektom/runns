"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Badge, Card, ErrorLine, fieldClass, primaryBtn, Screen } from "@/components/agent/ui";
import { call } from "@/lib/agent/api";
import { api } from "@/lib/api/client";
import { formatNaira } from "@/lib/money";

const REASON: Record<string, string> = { spoiled: "Spoiled or bad", wrong_item: "Wrong item", short_quantity: "Less than paid for" };

function lagosTime(iso: string): string {
  return new Intl.DateTimeFormat("en-NG", { timeZone: "Africa/Lagos", weekday: "short", hour: "numeric", minute: "2-digit" }).format(new Date(iso));
}

/** A customer's problem report on one of this agent's orders (4B §3.13): both sides' photos
 * and one reply. The agent never goes back; Runns decides. */
export function DisputeScreen({ disputeId }: { disputeId: string }) {
  const client = useQueryClient();
  const [text, setText] = useState("");
  const dispute = useQuery({
    queryKey: ["agent", "dispute", disputeId],
    queryFn: () => call(api.GET("/v1/agent/disputes/{dispute_id}", { params: { path: { dispute_id: disputeId } } })),
  });
  const reply = useMutation({
    mutationFn: () => call(api.POST("/v1/agent/disputes/{dispute_id}/reply", { params: { path: { dispute_id: disputeId } }, body: { text } })),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["agent"] }),
  });
  const d = dispute.data;
  return (
    <Screen>
      <Link href="/agent" className="inline-flex min-h-11 items-center gap-1 text-sm font-semibold text-primary">
        <ChevronLeft aria-hidden="true" className="size-5" /> Home
      </Link>
      <h1 className="font-heading text-[26px] font-semibold text-ink">Problem reported</h1>
      <ErrorLine message={dispute.error?.message} />
      {d ? (
        <>
          <p className="text-muted">
            Order {d.order_code} · {d.role === "rider" ? "you delivered it" : "you shopped it"} ·{" "}
            <Badge tone={d.status === "open" ? "amber" : "grey"}>{d.status === "open" ? "Being reviewed" : "Decided"}</Badge>
          </p>
          <div className="rounded-[20px] border border-warning/40 bg-warning-bg p-4 text-ink" role="status">
            <strong>
              {d.items.map((i) => i.name).join(", ")} reported {REASON[d.items[0]?.reason ?? ""]?.toLowerCase() ?? "with a problem"}.
            </strong>{" "}
            You can leave; Runns decides.
          </div>
          <Card className="flex flex-col gap-3">
            {d.items.map((i) => (
              <div key={i.name} className="flex flex-col gap-2">
                <p className="text-ink">
                  <strong>{i.name}</strong> · {REASON[i.reason] ?? i.reason} · {formatNaira(i.cost_kobo)}
                </p>
                {i.purchase_photo_urls.length ? (
                  <div className="flex gap-2 overflow-x-auto">
                    {i.purchase_photo_urls.map((u) => (
                      // eslint-disable-next-line @next/next/no-img-element -- short-lived signed URL
                      <img key={u} src={u} alt={`Your photo of ${i.name}`} className="h-28 rounded-xl object-cover" />
                    ))}
                  </div>
                ) : null}
              </div>
            ))}
          </Card>
          <Card className="flex flex-col gap-2">
            <p className="font-semibold text-ink">The customer&apos;s photos</p>
            <div className="flex gap-2 overflow-x-auto">
              {d.customer_photo_urls.map((u, n) => (
                // eslint-disable-next-line @next/next/no-img-element -- short-lived signed URL
                <img key={u} src={u} alt={`Customer photo ${n + 1}`} className="h-28 rounded-xl object-cover" />
              ))}
            </div>
            {d.customer_note ? <p className="text-ink">“{d.customer_note}”</p> : null}
          </Card>
          {d.my_reply ? (
            <Card>
              <p className="text-sm text-muted">Your reply</p>
              <p className="text-ink">{d.my_reply}</p>
            </Card>
          ) : d.can_reply ? (
            <Card className="flex flex-col gap-2">
              <label htmlFor="dispute-reply" className="font-semibold text-ink">
                Your side (optional, by {lagosTime(d.reply_due_at)})
              </label>
              <textarea id="dispute-reply" className={`${fieldClass} min-h-24`} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} />
              <ErrorLine message={reply.error?.message} />
              <button type="button" className={primaryBtn} disabled={text.trim().length < 3 || reply.isPending} onClick={() => reply.mutate()}>
                Send my side
              </button>
            </Card>
          ) : null}
          <Card className="flex flex-col gap-1">
            <p className="font-semibold text-ink">How it can end</p>
            <p className="text-ink">
              <strong>Not your mistake:</strong> nothing changes. You&apos;re paid for the order as usual.
            </p>
            <p className="text-ink">
              <strong>Your mistake:</strong> Runns refunds the customer and you owe it. Half of what you earn on your next orders goes to it until it&apos;s
              paid; your wallet isn&apos;t touched. 3 in 30 days pauses your account.
            </p>
          </Card>
        </>
      ) : null}
    </Screen>
  );
}
