"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Camera, ChevronLeft, MapPin, MessageCircle, Phone, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { statusLabel } from "@/components/agent/home";
import { Badge, CameraButton, Card, ErrorLine, fieldClass, ghostBtn, MoneyBar, primaryBtn, Screen } from "@/components/agent/ui";
import { InputOTP, InputOTPGroup, InputOTPSlot } from "@/components/ui/input-otp";
import { AgentApiError, type AgentOrder, call, TRANSPORT, uploadPhoto } from "@/lib/agent/api";
import { getFix, holdScreen } from "@/lib/agent/location";
import { purchaseSummary, suggestedQuantityMilli } from "@/lib/agent/purchase";
import { usePresence } from "@/lib/agent/presence";
import { API_BASE, api } from "@/lib/api/client";
import { formatKm, formatNaira, formatQuantity, parseNairaInput } from "@/lib/money";
import { cn } from "@/lib/utils";
import { useAgent } from "@/lib/agent/session";

type Item = AgentOrder["items"][number];
const LIVE = ["agent_assigned", "shopping", "extra_approval", "out_for_delivery", "arrived"];

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async <T,>(task: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await task();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong. Please try again.");
      return undefined;
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run, setError };
}

function quantity(item: Item): string {
  return item.quantity_milli ? `${formatQuantity(item.quantity_milli)}${item.unit ? ` ${item.unit}` : ""}` : (item.unit ?? "");
}

/** One order, by stage: start shopping, shopping list, deliver with the PIN, done. */
export function OrderScreen({ orderId }: { orderId: string }) {
  const client = useQueryClient();
  const key = ["agent", "order", orderId];
  const order = useQuery({
    queryKey: key,
    queryFn: () => call(api.GET("/v1/agent/orders/{order_id}", { params: { path: { order_id: orderId } } })),
    refetchInterval: 10_000,
  });
  const o = order.data;
  const live = Boolean(o && LIVE.includes(o.status));
  usePresence(live);
  useEffect(() => {
    if (!live) return;
    let release: () => void = () => undefined;
    void holdScreen().then((r) => (release = r));
    return () => release();
  }, [live]);

  const set = (next: AgentOrder) => client.setQueryData(key, next);
  if (order.isError) {
    return (
      <Screen>
        <ErrorLine message={order.error.message} />
        <Link href="/agent" className={ghostBtn}>
          Back home
        </Link>
      </Screen>
    );
  }
  if (!o) {
    return (
      <Screen>
        <div className="h-40 animate-pulse rounded-[20px] bg-line" aria-busy="true" />
      </Screen>
    );
  }
  const h = o.handoff;
  if (h && h.role === "shopper" && h.stage !== "shopping" && h.stage !== "handed_off") return <FindRider order={o} onChange={set} />;
  if (h && h.role === "rider" && h.stage !== "handed_off") return <RiderPickup order={o} onChange={set} />;
  if (h && h.role === "shopper" && h.stage === "handed_off") return <Finished order={o} />;
  if (o.status === "agent_assigned") return <StartShopping order={o} onDone={set} />;
  if (o.status === "shopping" || o.status === "extra_approval") return <Shopping order={o} onChange={set} />;
  if (o.status === "out_for_delivery" || o.status === "arrived") return <Deliver order={o} onChange={set} />;
  return <Finished order={o} />;
}

function Header({ order, subtitle }: { order: AgentOrder; subtitle?: string }) {
  const router = useRouter();
  return (
    <header className="flex items-center gap-3">
      <button type="button" aria-label="Back" onClick={() => router.push("/agent")} className="flex size-12 items-center justify-center rounded-full bg-card shadow-sm">
        <ChevronLeft aria-hidden="true" className="size-6" />
      </button>
      <div className="min-w-0 flex-1">
        <h1 className="truncate font-heading text-xl font-semibold text-ink">
          {order.code} · {statusLabel(order.status)}
        </h1>
        {subtitle ? <p className="truncate text-sm text-muted">{subtitle}</p> : null}
      </div>
      {order.chat_open ? (
        <Link href={`/agent/orders/${order.id}/chat`} aria-label={order.unread ? `Chat, ${order.unread} unread` : "Chat"} className="relative flex size-12 items-center justify-center rounded-full bg-card shadow-sm">
          <MessageCircle aria-hidden="true" className="size-6" />
          {order.unread ? <span className="absolute top-1 right-1 size-3 rounded-full bg-bright" /> : null}
        </Link>
      ) : null}
    </header>
  );
}

function CallButton({ order, className }: { order: AgentOrder; className?: string }) {
  const { busy, error, run } = useAction();
  if (!order.can_call) return null;
  return (
    <>
      <button
        type="button"
        className={className ?? ghostBtn}
        disabled={busy}
        onClick={() =>
          void run(async () => {
            const link = await call(api.POST("/v1/agent/orders/{order_id}/call-link", { params: { path: { order_id: order.id } } }));
            // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- an API link that 302s to tel:, not a page
            window.location.assign(`${API_BASE}${link.url}`);
          })
        }
      >
        <Phone aria-hidden="true" className="size-5" />
        Call
      </button>
      <ErrorLine message={error} />
    </>
  );
}

function deliverTo(order: AgentOrder): string {
  return order.delivery?.landmark ?? order.delivery?.address_text ?? "the customer";
}

/** agent-start-shopping: a live selfie and your location release the first money. */
function StartShopping({ order, onDone }: { order: AgentOrder; onDone: (o: AgentOrder) => void }) {
  const { busy, error, run } = useAction();
  const [started, setStarted] = useState<{ amount: number; last4: string | null; order: AgentOrder } | null>(null);
  if (started) {
    return (
      <Screen>
        <Header order={started.order} />
        <Card className="flex flex-col gap-2 border-mint-line bg-mint">
          <h2 className="font-heading text-xl font-semibold text-ink">{formatNaira(started.amount)} is on its way</h2>
          <p className="text-ink">To your account{started.last4 ? ` ending ${started.last4}` : ""}. It usually arrives in a minute or two.</p>
          <p className="text-sm text-muted">Photograph every item and its price as you buy. That unlocks the rest of the money.</p>
        </Card>
        <button type="button" className={primaryBtn} onClick={() => onDone(started.order)}>
          Open the list
        </button>
      </Screen>
    );
  }
  return (
    <Screen>
      <Header order={order} subtitle={`Deliver to ${deliverTo(order)}`} />
      <Card className="flex flex-col gap-2">
        <h2 className="font-heading text-xl font-semibold text-ink">Start shopping</h2>
        <p className="text-ink">When you&apos;re where you&apos;ll shop, take a selfie. We save your location with it, then send the first money for the list.</p>
        {order.buy_from ? (
          <p className="text-sm font-semibold text-ink">The customer wants it from {order.buy_from.label}. Shop there if you can.</p>
        ) : (
          <p className="text-sm text-muted">Shop anywhere that fits the list, the budget and the customer&apos;s note.</p>
        )}
      </Card>
      <ItemsPreview order={order} />
      <ErrorLine message={error} />
      <CameraButton
        label={busy ? "Starting…" : "Take selfie and start"}
        facing="user"
        disabled={busy}
        onPhoto={(file) =>
          void run(async () => {
            const [media, fix] = await Promise.all([uploadPhoto(`/v1/agent/orders/${order.id}/media/selfie`, file), getFix()]);
            const out = await call(
              api.POST("/v1/agent/orders/{order_id}/check-in", { params: { path: { order_id: order.id } }, body: { selfie_media_id: media, fix } }),
            );
            setStarted({ amount: out.first_tranche_kobo, last4: out.bank_last4, order: out.order });
          })
        }
      />
    </Screen>
  );
}

function ItemsPreview({ order }: { order: AgentOrder }) {
  return (
    <Card>
      <h2 className="font-semibold text-ink">{order.items.length} items</h2>
      <ul className="mt-2 flex flex-col gap-1 text-sm text-ink">
        {order.items.map((i) => (
          <li key={i.id} className="flex flex-col">
            <span className="flex justify-between gap-3">
              <span>
                {i.name} {quantity(i) ? <span className="text-muted">· {quantity(i)}</span> : null}
              </span>
              <span className="text-muted">up to {formatNaira(i.limit_kobo)}</span>
            </span>
            {i.paid_kobo !== null ? (
              <span className="text-xs text-muted">Recorded: {purchaseSummary(i.name, i.paid_kobo, i.paid_quantity_milli, i.unit)?.replace(`${i.name} · `, "")}</span>
            ) : i.state === "skipped" ? (
              <span className="text-xs text-muted">Skipped</span>
            ) : null}
          </li>
        ))}
      </ul>
    </Card>
  );
}

const ITEM_STATE: Record<string, { label: string; tone: "mint" | "amber" | "grey" | "red" }> = {
  bought: { label: "Bought", tone: "mint" },
  auto_approved: { label: "Bought", tone: "mint" },
  needs_ok: { label: "Waiting for OK", tone: "amber" },
  approved: { label: "OK to buy", tone: "mint" },
  declined: { label: "Customer said no", tone: "red" },
  skipped: { label: "Skipped", tone: "grey" },
  waiting: { label: "To buy", tone: "grey" },
};

/** agent-shopping: money released and proven, the note, and every item. */
function Shopping({ order, onChange }: { order: AgentOrder; onChange: (o: AgentOrder) => void }) {
  const [open, setOpen] = useState<Item | null>(null);
  const { busy, error, run } = useAction();
  const m = order.money;
  return (
    <Screen>
      <Header order={order} subtitle={`Deliver to ${deliverTo(order)}`} />
      <MoneyBar released={m.released_kobo} proven={m.proven_kobo} next={m.next_tranche_kobo} proveMore={m.prove_more_kobo} />
      {order.buy_from ? (
        <Card className="flex items-center gap-2">
          <MapPin aria-hidden="true" className="size-4 text-primary" />
          <p className="flex-1 text-ink">
            Customer wants it from <strong>{order.buy_from.label}</strong>
          </p>
          <a
            href={`https://www.google.com/maps/dir/?api=1&destination=${order.buy_from.lat},${order.buy_from.lng}`}
            target="_blank"
            rel="noreferrer"
            className="min-h-11 content-center text-sm font-semibold text-primary"
          >
            Directions
          </a>
        </Card>
      ) : null}
      {order.note || order.note_voice_url ? (
        <Card className="flex flex-col gap-2">
          <p className="text-sm text-muted">Customer note</p>
          {order.note ? <p className="text-ink">{order.note}</p> : null}
          {order.note_voice_url ? (
            <audio controls src={order.note_voice_url} className="w-full" aria-label="Customer voice note">
              <track kind="captions" />
            </audio>
          ) : null}
        </Card>
      ) : null}
      <ul className="flex flex-col gap-2" aria-label="Shopping list">
        {order.items.map((item) => {
          const state = ITEM_STATE[item.state] ?? ITEM_STATE.waiting;
          const done = item.state === "bought" || item.state === "auto_approved" || item.state === "skipped";
          return (
            <li key={item.id}>
              <button
                type="button"
                disabled={done}
                onClick={() => setOpen(item)}
                className={cn(
                  "flex w-full items-center gap-3 rounded-[20px] border bg-card p-3 text-left",
                  item.state === "needs_ok" ? "border-amber bg-warning-bg/50" : "border-line",
                )}
              >
                <span className={cn("flex size-12 shrink-0 items-center justify-center rounded-xl", done ? "bg-frame" : "border-2 border-dashed border-line-strong")}>
                  {done ? null : <Camera aria-hidden="true" className="size-5 text-muted" />}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block font-semibold text-ink">{item.name}</span>
                  <span className="block text-sm text-muted">
                    {item.paid_kobo !== null
                      ? `Recorded: ${purchaseSummary(item.name, item.paid_kobo, item.paid_quantity_milli, item.unit)?.replace(`${item.name} · `, "")}`
                      : `${quantity(item) ? `${quantity(item)} · ` : ""}up to ${formatNaira(item.limit_kobo)}`}
                  </span>
                </span>
                <span className="flex flex-col items-end gap-1">
                  <Badge tone={state.tone}>{state.label}</Badge>
                  <span className="font-semibold text-ink">{item.paid_kobo !== null ? formatNaira(item.paid_kobo) : `≤ ${formatNaira(item.limit_kobo)}`}</span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      <ErrorLine message={error} />
      {order.start_by ? (
        <Card className="flex flex-col gap-1 border-2 border-primary">
          <p role="status" className="font-semibold text-ink">
            Everything is bought
          </p>
          <p className="text-sm text-ink">
            Start the delivery by{" "}
            {new Date(order.start_by).toLocaleTimeString("en-NG", { timeZone: "Africa/Lagos", hour: "2-digit", minute: "2-digit" })}. The customer
            sees your live location once you start.
          </p>
        </Card>
      ) : null}
      <div className="safe-bottom sticky bottom-0 mt-auto grid grid-cols-[1fr_2fr] gap-2 bg-ground pt-2">
        <CallButton order={order} />
        {order.start_by ? (
          <button
            type="button"
            className={primaryBtn}
            disabled={busy}
            onClick={() => void run(async () => onChange(await call(api.POST("/v1/agent/orders/{order_id}/start-delivery", { params: { path: { order_id: order.id } } }))))}
          >
            Start delivery
          </button>
        ) : (
        <button
          type="button"
          className={primaryBtn}
          disabled={busy || order.items_left > 0 || order.status !== "shopping"}
          onClick={() => void run(async () => onChange(await call(api.POST("/v1/agent/orders/{order_id}/done-shopping", { params: { path: { order_id: order.id } } }))))}
        >
          {order.items_left > 0 ? `Done shopping · ${order.items_left} left` : "Done shopping"}
        </button>
        )}
      </div>
      {order.can_hand_off && order.items_left === 0 ? (
        <button
          type="button"
          className="min-h-11 text-sm font-semibold text-primary underline"
          disabled={busy}
          onClick={() => void run(async () => onChange(await call(api.POST("/v1/agent/orders/{order_id}/hand-off", { params: { path: { order_id: order.id } } }))))}
        >
          Too heavy? Hand off to a rider
        </button>
      ) : null}
      {open ? <BuyItem order={order} item={open} onClose={() => setOpen(null)} onChange={(o) => (onChange(o), setOpen(null))} /> : null}
    </Screen>
  );
}

/** agent-buy-item: photo, price, quantity; over the limit asks the customer first. */
function BuyItem({ order, item, onClose, onChange }: { order: AgentOrder; item: Item; onClose: () => void; onChange: (o: AgentOrder) => void }) {
  const client = useQueryClient();
  const [photo, setPhoto] = useState<{ id: string; preview: string } | null>(null);
  const [price, setPrice] = useState("");
  const suggested = suggestedQuantityMilli(item);
  const [qty, setQty] = useState(suggested ? formatQuantity(suggested) : "");
  const [check, setCheck] = useState<string | null>(null);
  const [accuracy, setAccuracy] = useState<number | null>(null);
  const { busy, error, run } = useAction();
  const approval = order.approvals.find((a) => a.item_id === item.id && a.kind === "price_over" && (a.status === "pending" || a.status === "approved"));
  const priceKobo = parseNairaInput(price);
  const over = priceKobo !== null ? priceKobo - item.limit_kobo : 0;
  const approvedFor = approval?.status === "approved" ? item.limit_kobo + approval.delta_kobo : null;
  const needsOk = priceKobo !== null && over > item.auto_ok_kobo && (approvedFor === null || priceKobo > approvedFor);
  const qtyMilli = qty ? Math.round(Number(qty) * 1000) : null;
  const refresh = () => void client.invalidateQueries({ queryKey: ["agent", "order", order.id] });

  useEffect(() => () => (photo ? URL.revokeObjectURL(photo.preview) : undefined), [photo]);

  const summary = purchaseSummary(item.name, priceKobo, qtyMilli, item.unit);
  const buy = (confirmed = false) =>
    run(async () => {
      const fix = await getFix();
      try {
        const out = await call(
          api.POST("/v1/agent/orders/{order_id}/purchases", {
            params: { path: { order_id: order.id } },
            body: { item_id: item.id, price_kobo: priceKobo!, quantity_milli: qtyMilli, photo_media_id: photo!.id, approval_id: approvedFor ? approval!.id : null, fix, confirmed },
          }),
        );
        setCheck(null);
        onChange(out.order);
      } catch (e) {
        // A price or quantity that looks mistyped: ask, and save only once the agent confirms.
        if (e instanceof AgentApiError && e.code === "check_purchase") {
          setCheck(e.message);
          return;
        }
        throw e;
      }
    });

  return (
    <div className="fixed inset-0 z-40 flex flex-col justify-end bg-ink/40" role="dialog" aria-modal="true" aria-labelledby="buy-title">
      <div className="safe-bottom mx-auto flex max-h-[92dvh] w-full max-w-md flex-col gap-3 overflow-y-auto rounded-t-[28px] bg-card px-4 pt-4 pb-5">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="buy-title" className="font-heading text-xl font-semibold text-ink">
              {item.name}
            </h2>
            <p className="text-sm text-muted">
              {quantity(item) ? `${quantity(item)} · ` : ""}up to {formatNaira(item.limit_kobo)}
            </p>
          </div>
          <button type="button" aria-label="Close" onClick={onClose} className="flex size-12 items-center justify-center rounded-full bg-ground">
            <X aria-hidden="true" className="size-5" />
          </button>
        </div>
        {photo ? (
          // eslint-disable-next-line @next/next/no-img-element -- a local preview of the capture
          <img src={photo.preview} alt={`Photo of ${item.name}`} className="h-48 w-full rounded-[20px] object-cover" />
        ) : null}
        <CameraButton
          label={photo ? "Retake photo" : "Photo of the item and its price"}
          className={photo ? ghostBtn : primaryBtn}
          disabled={busy}
          onPhoto={(file) =>
            void run(async () => {
              const [id, fix] = await Promise.all([uploadPhoto(`/v1/agent/orders/${order.id}/media/item`, file), getFix().catch(() => null)]);
              setPhoto({ id, preview: URL.createObjectURL(file) });
              setAccuracy(fix?.accuracy_m ?? null);
            })
          }
        />
        <label className="flex flex-col gap-1 text-sm font-medium text-ink">
          Total price paid
          <span className="relative">
            <span aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-lg font-semibold text-ink">
              ₦
            </span>
            <input
              className={`${fieldClass} w-full pl-8`}
              inputMode="numeric"
              placeholder="e.g. 3,000"
              value={price}
              onChange={(e) => {
                setPrice(e.target.value);
                setCheck(null);
              }}
            />
          </span>
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium text-ink">
          How many you bought
          <span className="relative">
            <input
              className={`${fieldClass} w-full ${item.unit ? "pr-24" : ""}`}
              inputMode="decimal"
              value={qty}
              onChange={(e) => {
                setQty(e.target.value.replace(/[^\d.]/g, ""));
                setCheck(null);
              }}
            />
            {item.unit ? (
              <span aria-hidden="true" className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-muted">
                {item.unit}
              </span>
            ) : null}
          </span>
        </label>
        {summary ? <p className="rounded-xl bg-ground px-3 py-2 text-sm font-medium text-ink">{summary}</p> : null}
        {check ? (
          <div role="alert" className="flex flex-col gap-2 rounded-xl bg-warning-bg px-3 py-2 text-sm text-warning">
            <p>
              <strong>{check}</strong> Fix the price or quantity if it&apos;s wrong.
            </p>
            <button type="button" className={ghostBtn} disabled={busy} onClick={() => void buy(true)}>
              Yes, that&apos;s right
            </button>
          </div>
        ) : null}
        {approval?.status === "pending" ? (
          <p className="rounded-xl bg-warning-bg px-3 py-2 text-sm text-warning">Waiting for the customer to approve {formatNaira(approval.delta_kobo)} more.</p>
        ) : needsOk ? (
          <p className="rounded-xl bg-warning-bg px-3 py-2 text-sm text-warning">
            <strong>{formatNaira(over)} over the customer&apos;s limit.</strong> Ask them before you pay. Small differences up to {formatNaira(item.auto_ok_kobo)} are approved for you.
          </p>
        ) : null}
        {accuracy !== null ? (
          <p className="flex items-center gap-1 text-sm text-muted">
            <MapPin aria-hidden="true" className="size-4" /> Location saved with the photo · ±{accuracy} m
          </p>
        ) : null}
        <ErrorLine message={error} />
        {needsOk && approval?.status !== "pending" ? (
          <button
            type="button"
            className={primaryBtn}
            disabled={busy || !photo}
            onClick={() =>
              void run(async () => {
                await call(
                  api.POST("/v1/agent/orders/{order_id}/approvals", {
                    params: { path: { order_id: order.id } },
                    body: { kind: "price_over", item_id: item.id, delta_kobo: over, photo_media_id: photo!.id },
                  }),
                );
                refresh();
                onClose();
              })
            }
          >
            Ask customer to approve {formatNaira(over)}
          </button>
        ) : (
          <button type="button" className={primaryBtn} disabled={busy || !photo || priceKobo === null || needsOk || check !== null} onClick={() => void buy()}>
            Bought it
          </button>
        )}
        <button
            type="button"
            className={ghostBtn}
            disabled={busy || !photo}
            title={photo ? undefined : "Take a photo of the substitute first"}
            onClick={() =>
              void run(async () => {
                await call(
                  api.POST("/v1/agent/orders/{order_id}/approvals", {
                    params: { path: { order_id: order.id } },
                    body: { kind: "substitute", item_id: item.id, delta_kobo: Math.max(0, over), photo_media_id: photo!.id },
                  }),
                );
                refresh();
                onClose();
              })
            }
          >
            Suggest a substitute
          </button>
        <button
          type="button"
          className={ghostBtn}
          disabled={busy}
          onClick={() =>
            void run(async () =>
              onChange(await call(api.POST("/v1/agent/orders/{order_id}/items/{item_id}/skip", { params: { path: { order_id: order.id, item_id: item.id } }, body: null }))),
            )
          }
        >
          Skip item
        </button>
      </div>
    </div>
  );
}

/** agent-deliver: directions, call, "I'm here", then the customer's 4-digit PIN. */
function Deliver({ order, onChange }: { order: AgentOrder; onChange: (o: AgentOrder) => void }) {
  const [pin, setPin] = useState("");
  const [cantDeliver, setCantDeliver] = useState(false);
  const [helpSent, setHelpSent] = useState(false);
  const { busy, error, run } = useAction();
  const support = useAgent().me?.support_phone ?? null;
  const d = order.delivery;
  const arrived = order.status === "arrived";
  return (
    <Screen>
      <Header order={order} />
      <p className="rounded-full bg-primary px-4 py-2 text-center text-sm font-semibold text-white">Trip mode · sharing live location</p>
      <Card>
        <p className="text-sm text-muted">Landmark</p>
        <p className="font-heading text-lg font-semibold text-ink">{d?.landmark ?? "No landmark given"}</p>
        <p className="text-sm text-muted">
          {[d?.address_text, d?.distance_m !== null && d?.distance_m !== undefined ? formatKm(d.distance_m) : null, d?.eta_minutes ? `about ${d.eta_minutes} min` : null]
            .filter(Boolean)
            .join(" · ")}
        </p>
      </Card>
      <div className="grid grid-cols-2 gap-2">
        {d ? (
          <a className={ghostBtn} href={`https://www.google.com/maps/dir/?api=1&destination=${d.lat},${d.lng}`} target="_blank" rel="noreferrer">
            <MapPin aria-hidden="true" className="size-5" />
            Directions
          </a>
        ) : null}
        <CallButton order={order} />
      </div>
      {!arrived ? (
        <>
          <ErrorLine message={error} />
          <button
            type="button"
            className={primaryBtn}
            disabled={busy}
            onClick={() =>
              void run(async () => {
                const fix = await getFix();
                onChange(await call(api.POST("/v1/agent/orders/{order_id}/arrive", { params: { path: { order_id: order.id } }, body: fix })));
              })
            }
          >
            I&apos;m at the gate
          </button>
        </>
      ) : order.pin_locked ? (
        <Card className="flex flex-col gap-2 border-critical bg-critical-bg">
          <p role="alert" className="font-heading text-lg font-semibold text-critical">
            PIN locked
          </p>
          <p className="text-sm text-ink">5 wrong tries. Runns support has been told and will unlock it after checking with the customer.</p>
          {support ? (
            <a className={primaryBtn} href={`tel:${support.replace(/\s+/g, "")}`}>
              <Phone aria-hidden="true" className="size-5" /> Call Runns support
            </a>
          ) : null}
          <p className="text-sm font-medium text-ink">Stay with the customer. Wait for support before you leave.</p>
        </Card>
      ) : (
        <Card className="flex flex-col gap-3">
          <h2 className="font-heading text-lg font-semibold text-ink">At the gate: delivery PIN</h2>
          <p className="text-sm text-muted">Let the customer check the items. They give you their 4-digit PIN when they&apos;re happy.</p>
          <InputOTP maxLength={4} value={pin} onChange={setPin} inputMode="numeric" aria-label="Delivery PIN">
            <InputOTPGroup className="w-full justify-between">
              {[0, 1, 2, 3].map((i) => (
                <InputOTPSlot key={i} index={i} className="h-16 w-16 text-2xl" />
              ))}
            </InputOTPGroup>
          </InputOTP>
          <ErrorLine message={error} />
          <button
            type="button"
            className={primaryBtn}
            disabled={busy || pin.length !== 4}
            onClick={() =>
              void run(async () => {
                try {
                  onChange(await call(api.POST("/v1/agent/orders/{order_id}/complete", { params: { path: { order_id: order.id } }, body: { pin } })));
                } catch (e) {
                  setPin("");
                  if (e instanceof AgentApiError && typeof e.body.attempts_left === "number") {
                    throw new Error(`That PIN is wrong. ${e.body.attempts_left} tries left.`);
                  }
                  throw e;
                }
              })
            }
          >
            Complete delivery
          </button>
        </Card>
      )}
      {helpSent ? (
        <Card className="flex flex-col gap-1 border-mint-line bg-mint">
          <p role="status" className="font-semibold text-primary-dark">
            Runns support has taken over
          </p>
          <p className="text-sm text-ink">We&apos;re calling the customer and will call you. Keep the items with you. Don&apos;t leave them at the gate.</p>
        </Card>
      ) : cantDeliver ? (
        <Card className="flex flex-col gap-2">
          <h2 className="font-heading text-lg font-semibold text-ink">Can&apos;t deliver?</h2>
          <p className="text-sm text-muted">Tell us why. Runns support takes over and calls the customer.</p>
          {(
            [
              ["not_answering", "The customer isn't answering", "You called and waited 10 minutes"],
              ["cant_find", "I can't find the place", "The landmark or pin looks wrong"],
              ["unsafe", "It isn't safe to go there", null],
            ] as const
          ).map(([reason, label, hint]) =>
            reason === "not_answering" && !arrived ? null : (
              <button
                key={reason}
                type="button"
                className={cn(ghostBtn, "h-auto flex-col items-start py-2 text-left")}
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    await call(api.POST("/v1/agent/orders/{order_id}/cant-deliver", { params: { path: { order_id: order.id } }, body: { reason } }));
                    setCantDeliver(false);
                    setHelpSent(true);
                  })
                }
              >
                <span>{label}</span>
                {hint ? <span className="text-xs font-normal text-muted">{hint}</span> : null}
              </button>
            ),
          )}
          <p className="text-xs text-muted">Keep the items with you. Don&apos;t leave them at the gate.</p>
        </Card>
      ) : (
        <button type="button" className="min-h-11 text-sm font-semibold text-primary underline" onClick={() => setCantDeliver(true)}>
          Can&apos;t deliver?
        </button>
      )}
    </Screen>
  );
}

function directionsTo(lat: number, lng: number): string {
  return `https://www.google.com/maps/dir/?api=1&destination=${lat},${lng}`;
}

/** agent-find-rider: the foot agent waits with the bags for a rider, shows the hand-off code (4B §3.4). */
function FindRider({ order, onChange }: { order: AgentOrder; onChange: (o: AgentOrder) => void }) {
  const h = order.handoff!;
  const { busy, error, run } = useAction();
  const rider = h.rider;
  return (
    <Screen>
      <Header order={order} subtitle="A rider delivers this order" />
      {h.stage === "no_rider" ? (
        <Card className="border-amber bg-warning-bg">
          <p role="status" className="font-semibold text-ink">
            No rider yet
          </p>
          <p className="text-sm text-ink">Stay with the bags; Runns is on it.</p>
        </Card>
      ) : rider ? (
        <Card className="flex flex-col gap-1">
          <p className="text-sm text-muted">Your rider</p>
          <p className="font-heading text-lg font-semibold text-ink">
            {rider.first_name} · {TRANSPORT[rider.vehicle] ?? rider.vehicle}
            {rider.rating_tenths ? ` · ★ ${(rider.rating_tenths / 10).toFixed(1)}` : ""}
          </p>
          {rider.distance_m !== null && rider.distance_m !== undefined ? (
            <p className="text-sm text-muted">
              {formatKm(rider.distance_m)} away{rider.eta_minutes ? ` · about ${rider.eta_minutes} min` : ""}
            </p>
          ) : null}
        </Card>
      ) : (
        <Card>
          <p role="status" className="font-semibold text-ink">
            Finding a rider…
          </p>
          <p className="text-sm text-muted">Stay with the bags at the meeting point.</p>
        </Card>
      )}
      <Card className="flex flex-col items-center gap-1 border-2 border-primary">
        <p className="text-sm text-muted">Hand-off code · give it only to your rider</p>
        <p className="font-heading text-[40px] font-semibold tracking-[0.3em] text-primary-dark" aria-label={`Hand-off code ${(h.code ?? "").split("").join(" ")}`}>
          {h.code}
        </p>
      </Card>
      {h.meeting_label ? (
        <Card className="flex items-center justify-between gap-3">
          <div>
            <p className="text-sm text-muted">Meet at</p>
            <p className="font-semibold text-ink">{h.meeting_label}</p>
          </div>
          {h.meeting_lat !== null && h.meeting_lat !== undefined && h.meeting_lng !== null && h.meeting_lng !== undefined ? (
            <a className={ghostBtn} href={directionsTo(h.meeting_lat, h.meeting_lng)} target="_blank" rel="noreferrer">
              <MapPin aria-hidden="true" className="size-5" /> Directions
            </a>
          ) : null}
        </Card>
      ) : null}
      <ErrorLine message={error} />
      {h.stage === "rider_coming" ? (
        <button
          type="button"
          className={ghostBtn}
          disabled={busy}
          onClick={() => void run(async () => onChange(await call(api.POST("/v1/agent/orders/{order_id}/choose-another-rider", { params: { path: { order_id: order.id } } }))))}
        >
          Choose another rider
        </button>
      ) : null}
    </Screen>
  );
}

/** rider-pickup: meet the foot agent, check the bags, type their hand-off code (4B §3.5). */
function RiderPickup({ order, onChange }: { order: AgentOrder; onChange: (o: AgentOrder) => void }) {
  const h = order.handoff!;
  const [code, setCode] = useState("");
  const [issue, setIssue] = useState(false);
  const [reported, setReported] = useState(false);
  const { busy, error, run } = useAction();
  return (
    <Screen>
      <Header order={order} subtitle="Delivery only · items already bought" />
      <Card className="flex items-center justify-between gap-3">
        <div>
          <p className="text-sm text-muted">Pick up from {h.shopper_first_name ?? "the shopper"} at</p>
          <p className="font-semibold text-ink">{h.meeting_label ?? "Where the shopper is"}</p>
          <p className="text-sm text-muted">{order.items.length} items</p>
        </div>
        {h.meeting_lat !== null && h.meeting_lat !== undefined && h.meeting_lng !== null && h.meeting_lng !== undefined ? (
          <a className={ghostBtn} href={directionsTo(h.meeting_lat, h.meeting_lng)} target="_blank" rel="noreferrer">
            <MapPin aria-hidden="true" className="size-5" /> Directions
          </a>
        ) : null}
      </Card>
      {reported || h.pickup_issue ? (
        <Card className="border-amber bg-warning-bg">
          <p role="status" className="font-semibold text-ink">
            Runns support has been told
          </p>
          <p className="text-sm text-ink">Don&apos;t take the bags yet. Support will call you both.</p>
        </Card>
      ) : h.code_locked ? (
        <Card className="border-critical bg-critical-bg">
          <p role="alert" className="font-semibold text-critical">
            Code locked
          </p>
          <p className="text-sm text-ink">Too many wrong codes. Runns support will unlock it after a call.</p>
        </Card>
      ) : (
        <Card className="flex flex-col gap-3">
          <h2 className="font-heading text-lg font-semibold text-ink">Check the bags, then type the code</h2>
          <p className="text-sm text-muted">{h.shopper_first_name ?? "The shopper"} shows you a 4-digit code when you have the bags.</p>
          <InputOTP maxLength={4} value={code} onChange={setCode} inputMode="numeric" aria-label="Hand-off code">
            <InputOTPGroup className="w-full justify-between">
              {[0, 1, 2, 3].map((i) => (
                <InputOTPSlot key={i} index={i} className="h-16 w-16 text-2xl" />
              ))}
            </InputOTPGroup>
          </InputOTP>
          <ErrorLine message={error} />
          <button
            type="button"
            className={primaryBtn}
            disabled={busy || code.length !== 4}
            onClick={() =>
              void run(async () => {
                try {
                  const fix = await getFix().catch(() => null);
                  onChange(await call(api.POST("/v1/agent/orders/{order_id}/pickup", { params: { path: { order_id: order.id } }, body: { code, fix } })));
                } catch (e) {
                  setCode("");
                  if (e instanceof AgentApiError && typeof e.body.attempts_left === "number") {
                    throw new Error(`That code is wrong. ${e.body.attempts_left} tries left.`);
                  }
                  throw e;
                }
              })
            }
          >
            I have the bags
          </button>
        </Card>
      )}
      {!reported && !h.pickup_issue ? (
        issue ? (
          <Card className="flex flex-col gap-2">
            <p className="font-semibold text-ink">What&apos;s wrong with the bags?</p>
            {(
              [
                ["damaged", "Something is damaged"],
                ["missing", "Something is missing"],
              ] as const
            ).map(([kind, label]) => (
              <button
                key={kind}
                type="button"
                className={ghostBtn}
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    await call(api.POST("/v1/agent/orders/{order_id}/pickup-issue", { params: { path: { order_id: order.id } }, body: { kind } }));
                    setReported(true);
                  })
                }
              >
                {label}
              </button>
            ))}
          </Card>
        ) : (
          <button type="button" className="min-h-11 text-sm font-semibold text-primary underline" onClick={() => setIssue(true)}>
            Report a problem
          </button>
        )
      ) : null}
    </Screen>
  );
}

function Finished({ order }: { order: AgentOrder }) {
  return (
    <Screen nav>
      <Header order={order} />
      {order.dispute_id ? (
        <Link href={`/agent/disputes/${order.dispute_id}`} className="block">
          <Card className="flex flex-col gap-1 border-2 border-warning">
            <p className="font-semibold text-ink">The customer reported a problem</p>
            <p className="text-sm text-muted">You can leave; Runns decides. Tap to see it and reply.</p>
          </Card>
        </Link>
      ) : null}
      <Card className="flex flex-col gap-2">
        <h2 className="font-heading text-xl font-semibold text-ink">{order.status === "completed" || order.status === "settled" ? "Delivered" : statusLabel(order.status)}</h2>
        <p className="text-sm text-muted">Your fees show in your wallet and are paid with the evening payout.</p>
        <Link href="/agent/wallet" className={primaryBtn}>
          Open wallet
        </Link>
      </Card>
      <ItemsPreview order={order} />
    </Screen>
  );
}
