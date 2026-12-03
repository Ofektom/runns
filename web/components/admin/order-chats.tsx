"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { api, problemMessage } from "@/lib/api/client";
import { clientId } from "@/lib/order/api";
import { cn } from "@/lib/utils";

async function data<T>(call: Promise<{ data?: T; error?: unknown }>): Promise<T> {
  const { data: d, error } = await call;
  if (error !== undefined || d === undefined) throw new Error(problemMessage(error));
  return d;
}

/** Runns support answers customers here until agents chat from their app (Phase 4). */
export function OrderChats() {
  const client = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const [text, setText] = useState("");
  const inbox = useQuery({ queryKey: ["admin", "chats"], queryFn: () => data(api.GET("/v1/admin/order-chats")), refetchInterval: 10_000 });
  const thread = useQuery({
    queryKey: ["admin", "chat", selected],
    queryFn: () => data(api.GET("/v1/admin/order-chats/{order_id}", { params: { path: { order_id: selected! } } })),
    enabled: Boolean(selected),
    refetchInterval: 10_000,
  });
  const reply = useMutation({
    mutationFn: () =>
      data(
        api.POST("/v1/admin/order-chats/{order_id}/messages", {
          params: { path: { order_id: selected! } },
          body: { body: text.trim(), client_id: clientId() },
        }),
      ),
    onSuccess: () => {
      setText("");
      void client.invalidateQueries({ queryKey: ["admin", "chat", selected] });
      void client.invalidateQueries({ queryKey: ["admin", "chats"] });
    },
  });
  return (
    <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
      <Card className="p-0">
        <ul aria-label="Order chats" className="divide-y divide-line">
          {inbox.data?.map((c) => (
            <li key={c.order_id}>
              <button
                type="button"
                onClick={() => setSelected(c.order_id)}
                aria-current={selected === c.order_id ? "true" : undefined}
                className={cn("flex w-full flex-col items-start gap-0.5 px-4 py-3 text-left", selected === c.order_id ? "bg-tint" : "hover:bg-ground")}
              >
                <span className="flex w-full justify-between text-sm font-semibold text-ink">
                  {c.order_code} · {c.order_status.replace(/_/g, " ")}
                  {c.unread ? <span className="rounded-full bg-primary px-2 text-xs text-white">{c.unread}</span> : null}
                </span>
                <span className="line-clamp-1 text-xs text-muted">{c.last_body ?? "Photo or voice"}</span>
              </button>
            </li>
          ))}
          {inbox.data && !inbox.data.length ? <li className="px-4 py-6 text-sm text-muted">No order chats yet.</li> : null}
        </ul>
      </Card>
      <Card className="flex min-h-[420px] flex-col gap-3">
        {!selected ? <p className="text-sm text-muted">Choose a chat.</p> : null}
        <ol className="flex flex-1 flex-col gap-2">
          {thread.data?.map((m) => (
            <li key={m.id} className={cn("max-w-[80%] rounded-xl px-3 py-2 text-sm", m.sender === "customer" ? "self-start bg-ground" : "self-end bg-tint")}>
              <span className="block text-[11px] font-semibold text-muted uppercase">{m.sender}</span>
              {m.body ? <span className="whitespace-pre-wrap">{m.body}</span> : null}
              {m.original_body ? <span className="mt-1 block text-xs text-warning">Original (masked for the customer): {m.original_body}</span> : null}
              {m.media_url && m.kind === "photo" ? (
                // eslint-disable-next-line @next/next/no-img-element -- signed private URL
                <img src={m.media_url} alt="Customer photo" className="mt-1 max-h-48 rounded" />
              ) : null}
              {m.media_url && m.kind === "voice" ? <audio controls src={m.media_url} className="mt-1" aria-label="Voice message" /> : null}
            </li>
          ))}
        </ol>
        {selected ? (
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (text.trim()) reply.mutate();
            }}
          >
            <label htmlFor="ops-reply" className="sr-only">
              Reply as Runns support
            </label>
            <input id="ops-reply" value={text} onChange={(e) => setText(e.target.value)} className="h-10 flex-1 rounded-lg border border-line px-3 text-sm" placeholder="Reply as Runns support" />
            <Button type="submit" disabled={!text.trim() || reply.isPending}>
              Send
            </Button>
          </form>
        ) : null}
        {reply.isError ? <p role="alert" className="text-sm text-critical">{reply.error.message}</p> : null}
      </Card>
    </div>
  );
}
