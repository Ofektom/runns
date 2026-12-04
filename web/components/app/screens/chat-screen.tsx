"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Camera, ChevronLeft, MapPin, Phone, Send } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { IconButton } from "@/components/app/icon-button";
import { Skeleton } from "@/components/app/skeleton";
import { VoiceRecorder, clock } from "@/components/app/voice-recorder";
import type { ChatMessage, ChatThread, Tracking } from "@/lib/api/types";
import { haptics } from "@/lib/app/haptics";
import { go } from "@/lib/app/transitions";
import { formatNaira } from "@/lib/money";
import { callUrl, clientId, decideApproval, getConfig, getMessages, getTracking, markRead, sendChatMedia, sendMessage } from "@/lib/order/api";
import { cn } from "@/lib/utils";

const QUICK = ["Any substitute is fine", "Ask me first", "Thank you"];

function time(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-NG", { hour: "numeric", minute: "2-digit", timeZone: "Africa/Lagos" });
}

function ApprovalCard({ message, tracking, token }: { message: ChatMessage; tracking: Tracking | undefined; token: string }) {
  const client = useQueryClient();
  const approval = tracking?.approvals.find((a) => a.id === message.approval_id);
  const decide = useMutation({
    mutationFn: (decision: "approve" | "decline") => decideApproval(token, message.approval_id as string, decision),
    onMutate: () => haptics.tap(),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ["tracking", token] });
      void client.invalidateQueries({ queryKey: ["chat", token] });
    },
  });
  if (!approval) {
    return <p className="mx-auto rounded-full bg-[#ece9e0] px-3 py-1 text-xs text-muted">An approval was answered.</p>;
  }
  return (
    <div className="max-w-[85%] self-start rounded-[22px] bg-card p-3 shadow-sm">
      <p className="font-semibold text-ink">{approval.item ?? "An item"}</p>
      <p className="text-sm text-warning">
        {formatNaira(Math.abs(approval.delta_kobo))} {approval.delta_kobo >= 0 ? "over" : "under"} your estimate
      </p>
      <div className="mt-3 flex gap-2">
        <button type="button" className="min-h-11 flex-1 rounded-xl bg-primary px-3 font-semibold text-white" disabled={decide.isPending} onClick={() => decide.mutate("approve")}>
          Approve +{formatNaira(approval.delta_kobo)}
        </button>
        <button type="button" className="min-h-11 flex-1 rounded-xl border border-line-strong px-3 font-semibold" disabled={decide.isPending} onClick={() => decide.mutate("decline")}>
          Skip
        </button>
      </div>
    </div>
  );
}

function Bubble({ m }: { m: ChatMessage }) {
  const mine = m.sender === "customer";
  if (m.sender === "system" && m.kind === "notice") {
    return <p className="mx-auto max-w-[90%] rounded-2xl bg-[#ece9e0] px-3 py-2 text-center text-xs text-ink">{m.body}</p>;
  }
  return (
    <div className={cn("max-w-[80%] rounded-[22px] px-4 py-3 shadow-sm", mine ? "self-end bg-success-bg" : "self-start bg-card")}>
      {m.kind === "photo" && m.media_url ? (
        // eslint-disable-next-line @next/next/no-img-element -- signed, short-lived private URL
        <img src={m.media_url} alt="Photo in the chat" className="mb-1 max-h-64 rounded-xl object-cover" />
      ) : null}
      {m.kind === "voice" ? (
        m.media_url ? (
          <audio controls preload="none" src={m.media_url} className="w-56" aria-label={`Voice message, ${clock(Math.round((m.duration_ms ?? 0) / 1000))}`} />
        ) : (
          <span className="text-sm text-muted">Voice message · {clock(Math.round((m.duration_ms ?? 0) / 1000))}</span>
        )
      ) : null}
      {m.body ? <p className="text-[16px] whitespace-pre-wrap text-ink">{m.body}</p> : null}
      {m.masked ? <p className="mt-1 text-xs text-muted">For your safety we hid a number. Pay only through Runns.</p> : null}
      <p className={cn("mt-1 text-xs text-muted", mine && "text-right")}>
        {mine ? "" : `${m.sender === "ops" ? "Runns support" : "Your agent"} · `}
        {time(m.created_at)}
        {mine && m.read ? " · seen" : ""}
      </p>
    </div>
  );
}

/** customer-chat: with the agent (Runns support until agents join in Phase 4). */
export function ChatScreen() {
  const { token } = useParams<{ token: string }>();
  const router = useRouter();
  const client = useQueryClient();
  const config = useQuery({ queryKey: ["config"], queryFn: getConfig, staleTime: 300_000 });
  const every = (config.data?.chat_poll_seconds ?? 10) * 1000;
  const thread = useQuery({ queryKey: ["chat", token], queryFn: () => getMessages(token), refetchInterval: every });
  const tracking = useQuery({ queryKey: ["tracking", token], queryFn: () => getTracking(token), refetchInterval: every });
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const photo = useRef<HTMLInputElement>(null);

  const count = thread.data?.messages.length ?? 0;
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
    if (thread.data?.unread) void markRead(token).catch(() => undefined);
  }, [count, thread.data?.unread, token]);

  const add = (m: ChatMessage) =>
    client.setQueryData<ChatThread>(["chat", token], (t) => (t ? { ...t, messages: [...t.messages.filter((x) => x.id !== m.id), m] } : t));

  const send = useMutation({
    mutationFn: ({ body, id }: { body: string; id: string }) => sendMessage(token, body, id),
    onMutate: ({ body, id }) => {
      haptics.tap();
      setText("");
      setError(null);
      // Optimistic: show it at once; the server's copy (maybe masked) replaces it.
      add({ id, sender: "customer", kind: "text", body, media_url: null, duration_ms: null, approval_id: null, masked: false, created_at: new Date().toISOString(), read: false });
    },
    onSuccess: (m, { id }) => {
      client.setQueryData<ChatThread>(["chat", token], (t) => (t ? { ...t, messages: [...t.messages.filter((x) => x.id !== id && x.id !== m.id), m] } : t));
    },
    onError: (e, { body, id }) => {
      client.setQueryData<ChatThread>(["chat", token], (t) => (t ? { ...t, messages: t.messages.filter((x) => x.id !== id) } : t));
      setText(body);
      setError(e.message);
    },
  });
  const media = useMutation({
    mutationFn: ({ kind, file }: { kind: "photo" | "voice"; file: Blob }) => sendChatMedia(token, kind, file, clientId()),
    onSuccess: add,
    onError: (e) => setError(e.message),
  });

  const agentName = tracking.data?.agent?.first_name ?? "Runns support";
  const initials = tracking.data?.agent?.initials ?? "RS";
  const open = thread.data?.open ?? true;
  const day = useMemo(() => "Today", []);

  return (
    <div className="flex min-h-dvh flex-1 flex-col">
      <header className="safe-top sticky top-0 z-20 border-b border-line bg-card">
        <div className="flex min-h-16 items-center gap-2 px-3 py-2">
          <IconButton label="Back to your order" className="shadow-none" onClick={() => go(router, `/o/${token}`, "back")}>
            <ChevronLeft aria-hidden="true" className="size-6" />
          </IconButton>
          <span aria-hidden="true" className="flex size-12 items-center justify-center rounded-full bg-avatar font-heading font-semibold text-avatar-ink">
            {initials}
          </span>
          <div className="min-w-0 flex-1">
            <h1 className="truncate font-heading text-lg font-semibold text-ink">{agentName}</h1>
            <p className="truncate text-sm text-primary">
              {tracking.data?.label ?? ""}
              {tracking.data?.delivery?.landmark ? <span className="text-muted"> · {tracking.data.delivery.landmark}</span> : null}
            </p>
          </div>
          {tracking.data?.can_call ? (
            <a href={callUrl(token)} aria-label="Call agent" className="flex size-11 items-center justify-center rounded-full bg-card shadow-sm">
              <Phone aria-hidden="true" className="size-5 text-primary" />
            </a>
          ) : null}
          <IconButton label="See the map" onClick={() => go(router, `/o/${token}`, "back")}>
            <MapPin aria-hidden="true" className="size-5 text-primary" />
          </IconButton>
        </div>
      </header>
      <main id="app-main" className="flex flex-1 flex-col gap-3 px-4 py-4" aria-live="polite">
        <p className="text-center text-sm text-muted">{day}</p>
        {thread.isPending ? (
          <>
            <Skeleton className="h-16 w-3/4" />
            <Skeleton className="h-12 w-1/2 self-end" />
          </>
        ) : null}
        {thread.data?.messages.map((m) =>
          m.kind === "approval" ? <ApprovalCard key={m.id} message={m} tracking={tracking.data} token={token} /> : <Bubble key={m.id} m={m} />,
        )}
        {thread.data && !thread.data.messages.length ? (
          <p className="mx-auto max-w-[85%] text-center text-sm text-muted">
            Ask anything about your order. Until your agent joins, Runns support answers here.
          </p>
        ) : null}
        <div ref={bottom} />
      </main>
      <div className="safe-bottom sticky bottom-0 z-20 bg-ground px-3 pt-2 pb-3">
        {open ? (
          <>
            <div className="-mx-3 mb-2 flex gap-2 overflow-x-auto px-3">
              {QUICK.map((q) => (
                <button key={q} type="button" className="min-h-11 shrink-0 rounded-full border border-line-strong bg-card px-4 text-[15px]" onClick={() => send.mutate({ body: q, id: clientId() })}>
                  {q}
                </button>
              ))}
            </div>
            {error ? (
              <p role="alert" className="mb-2 text-sm text-critical">
                {error}
              </p>
            ) : null}
            <form
              className="flex items-center gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (text.trim()) send.mutate({ body: text.trim(), id: clientId() });
              }}
            >
              <IconButton label="Send a photo" onClick={() => photo.current?.click()} disabled={media.isPending}>
                <Camera aria-hidden="true" className="size-5" />
              </IconButton>
              <label htmlFor="chat-text" className="sr-only">
                Message {agentName}
              </label>
              <input
                id="chat-text"
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={`Message ${agentName.split(" ")[0]}`}
                maxLength={1000}
                autoComplete="off"
                className="min-h-12 min-w-0 flex-1 rounded-full bg-card px-5 text-base shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              />
              {text.trim() ? (
                <button type="submit" aria-label="Send" className="flex size-12 shrink-0 items-center justify-center rounded-full bg-primary text-white">
                  <Send aria-hidden="true" className="size-5" />
                </button>
              ) : (
                <VoiceRecorder
                  variant="round"
                  label="Record a voice message"
                  maxSeconds={config.data?.chat_voice_max_seconds ?? 60}
                  onRecorded={(audio) => media.mutate({ kind: "voice", file: audio })}
                />
              )}
              <input
                ref={photo}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                capture="environment"
                className="sr-only"
                tabIndex={-1}
                aria-label="Photo to send"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  if (f) media.mutate({ kind: "photo", file: f });
                }}
              />
            </form>
          </>
        ) : (
          <p className="py-2 text-center text-sm text-muted">This chat is closed. It&apos;s kept in case you need to report a problem.</p>
        )}
      </div>
    </div>
  );
}
