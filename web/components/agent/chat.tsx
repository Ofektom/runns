"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, Send } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { CameraButton, ErrorLine } from "@/components/agent/ui";
import { call } from "@/lib/agent/api";
import { API_BASE, api, getAccessToken, problemMessage } from "@/lib/api/client";
import { clientId } from "@/lib/order/api";
import { cn } from "@/lib/utils";

function time(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-NG", { hour: "numeric", minute: "2-digit", timeZone: "Africa/Lagos" });
}

const QUICK = ["I'm at the market", "On my way", "I'm at your gate"];

/** agent-chat: the order's chat with the customer (numbers are masked by the API). */
export function AgentChat({ orderId }: { orderId: string }) {
  const client = useQueryClient();
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const key = ["agent", "chat", orderId];
  const thread = useQuery({
    queryKey: key,
    queryFn: () => call(api.GET("/v1/agent/orders/{order_id}/messages", { params: { path: { order_id: orderId } } })),
    refetchInterval: 8_000,
  });
  const count = thread.data?.messages.length ?? 0;
  const unread = thread.data?.unread ?? 0;
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [count]);
  useEffect(() => {
    if (unread) void api.POST("/v1/agent/orders/{order_id}/messages/read", { params: { path: { order_id: orderId } } });
  }, [unread, orderId]);

  const send = useMutation({
    mutationFn: (body: string) =>
      call(api.POST("/v1/agent/orders/{order_id}/messages", { params: { path: { order_id: orderId } }, body: { body, client_id: clientId() } })),
    onSuccess: () => {
      setText("");
      void client.invalidateQueries({ queryKey: key });
    },
    onError: (e) => setError(e.message),
  });

  const sendPhoto = async (file: File) => {
    setError(null);
    const token = getAccessToken();
    const response = await fetch(`${API_BASE}/v1/agent/orders/${orderId}/messages/media?kind=photo&client_id=${clientId()}`, {
      method: "POST",
      body: file,
      credentials: "include",
      headers: { "content-type": file.type || "image/jpeg", "X-Requested-With": "runns-web", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    });
    if (!response.ok) setError(problemMessage(await response.json().catch(() => ({}))));
    void client.invalidateQueries({ queryKey: key });
  };

  const open = thread.data?.open ?? true;
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="safe-top sticky top-0 z-10 flex items-center gap-3 bg-ground px-4 py-3">
        <Link href={`/agent/orders/${orderId}`} aria-label="Back to the order" className="flex size-12 items-center justify-center rounded-full bg-card shadow-sm">
          <ChevronLeft aria-hidden="true" className="size-6" />
        </Link>
        <h1 className="font-heading text-xl font-semibold text-ink">Chat with the customer</h1>
      </header>
      <main className="flex flex-1 flex-col gap-2 px-4 pb-4" aria-live="polite">
        {thread.data?.messages.map((m) =>
          m.sender === "system" || m.kind === "approval" ? (
            <p key={m.id} className="mx-auto rounded-full bg-frame px-3 py-1 text-xs text-muted">
              {m.body ?? "Approval request"}
            </p>
          ) : (
            <div key={m.id} className={cn("max-w-[80%] rounded-[20px] px-3 py-2", m.sender === "agent" ? "self-end bg-tint" : "self-start bg-card")}>
              {m.media_url && m.kind === "photo" ? (
                // eslint-disable-next-line @next/next/no-img-element -- a short-lived signed URL
                <img src={m.media_url} alt="Photo" className="mb-1 max-h-60 rounded-xl" />
              ) : null}
              {m.media_url && m.kind === "voice" ? (
                <audio controls src={m.media_url} aria-label="Voice note">
                  <track kind="captions" />
                </audio>
              ) : null}
              {m.body ? <p className="text-ink">{m.body}</p> : null}
              <p className="text-right text-xs text-muted">
                {m.sender === "ops" ? "Runns · " : ""}
                {time(m.created_at)}
              </p>
            </div>
          ),
        )}
        <div ref={end} />
      </main>
      {open ? (
        <footer className="safe-bottom sticky bottom-0 flex flex-col gap-2 bg-ground px-4 pt-2 pb-3">
          <div className="flex gap-2 overflow-x-auto">
            {QUICK.map((q) => (
              <button key={q} type="button" className="min-h-11 shrink-0 rounded-full border border-line-strong bg-card px-3 text-sm" onClick={() => send.mutate(q)}>
                {q}
              </button>
            ))}
          </div>
          <ErrorLine message={error} />
          <form
            className="flex items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (text.trim()) send.mutate(text.trim());
            }}
          >
            <CameraButton label={<span className="sr-only">Send a photo</span>} className="flex size-12 shrink-0 items-center justify-center rounded-full bg-card" onPhoto={(f) => void sendPhoto(f)} />
            <label htmlFor="agent-chat-input" className="sr-only">
              Message
            </label>
            <input id="agent-chat-input" className="min-h-12 flex-1 rounded-full border border-line-strong bg-card px-4" value={text} onChange={(e) => setText(e.target.value)} placeholder="Message" />
            <button type="submit" aria-label="Send" disabled={!text.trim() || send.isPending} className="flex size-12 shrink-0 items-center justify-center rounded-full bg-primary text-white disabled:opacity-50">
              <Send aria-hidden="true" className="size-5" />
            </button>
          </form>
        </footer>
      ) : (
        <p className="safe-bottom px-4 pb-4 text-center text-sm text-muted">This chat is closed.</p>
      )}
    </div>
  );
}
