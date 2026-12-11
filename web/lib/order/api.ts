import type { components } from "@/lib/api/schema";
import { API_BASE, api, problemMessage, type Problem } from "@/lib/api/client";
import type {
  ChatMessage,
  ChatThread,
  Checkout,
  Fees,
  FoundOrder,
  LocationResult,
  Match,
  Nearby,
  Order,
  OtpSent,
  ParseResult,
  Bank,
  PayStart,
  PaymentStatus,
  Refund,
  Place,
  Popular,
  PublicConfig,
  QuotePage,
  SavedPlace,
  CustomerDispute,
  ReportOptions,
  Tracking,
} from "@/lib/api/types";

/** A refusal from the API, with its problem+json body (code, reason, retry_after_seconds, ...). */
export class ApiError extends Error {
  constructor(
    public status: number,
    public problem: Problem & Record<string, unknown>,
  ) {
    super(problemMessage(problem));
  }

  get code(): string | undefined {
    return typeof this.problem.code === "string" ? this.problem.code : undefined;
  }

  get reason(): string | undefined {
    return typeof this.problem.reason === "string" ? this.problem.reason : undefined;
  }
}

async function unwrap<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await call;
  if (error !== undefined || data === undefined) {
    throw new ApiError(response.status, (error ?? {}) as Problem & Record<string, unknown>);
  }
  return data;
}

/** POST raw bytes (photos, PDFs, voice) with the same headers as the typed client. */
async function upload<T>(path: string, body: Blob, contentType: string): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    body,
    credentials: "include",
    headers: { "Content-Type": contentType, "X-Requested-With": "runns-web" },
  });
  const data = (await response.json().catch(() => ({}))) as unknown;
  if (!response.ok) throw new ApiError(response.status, data as Problem & Record<string, unknown>);
  return data as T;
}

function query(params: Record<string, string | number | null | undefined>): string {
  const entries = Object.entries(params).filter(([, v]) => v !== null && v !== undefined) as Array<[string, string | number]>;
  return entries.length ? `?${new URLSearchParams(entries.map(([k, v]) => [k, String(v)])).toString()}` : "";
}

type FoundOrders = { orders: FoundOrder[] };

type Spot = { lat: number; lng: number } | null | undefined;

// ---- configuration, places, website data ----

export const getConfig = () => unwrap<PublicConfig>(api.GET("/v1/public/config"));

export const resolveLocation = (lat: number, lng: number) =>
  unwrap<LocationResult>(api.POST("/v1/locations/resolve", { body: { lat, lng } }));

export const searchPlaces = (q: string, near: Spot) =>
  unwrap<Place[]>(api.GET("/v1/places/search", { params: { query: { q, lat: near?.lat, lng: near?.lng } } }));

export const getPopular = (near: Spot) =>
  unwrap<Popular[]>(api.GET("/v1/public/popular", { params: { query: { lat: near?.lat, lng: near?.lng } } }));

export const getFees = () => unwrap<Fees>(api.GET("/v1/public/fees"));

export const createLead = (body: {
  lat: number;
  lng: number;
  landmark?: string;
  phone?: string;
  consent: boolean;
  reason?: "out_of_zone" | "no_agent";
}) => unwrap(api.POST("/v1/leads", { body: { ...body, reason: body.reason ?? "out_of_zone" } }));

export const nearbyAgents = (lat: number, lng: number) =>
  unwrap<Nearby>(api.GET("/v1/orders/nearby", { params: { query: { lat, lng } } }));

// ---- reading a list ----

export const searchItems = (q: string, near: Spot) =>
  unwrap(api.GET("/v1/catalog/items", { params: { query: { q, lat: near?.lat, lng: near?.lng } } }));

export const estimateItems = (near: Spot, items: Array<{ item_id: string; quantity_milli: number; unit: string | null }>) =>
  unwrap(api.POST("/v1/catalog/estimate", { body: { lat: near?.lat ?? null, lng: near?.lng ?? null, items } }));

export const parseText = (text: string, near: Spot) =>
  unwrap<ParseResult>(api.POST("/v1/parse/text", { body: { text, lat: near?.lat ?? null, lng: near?.lng ?? null } }));

export const parseJob = (token: string) =>
  unwrap<ParseResult>(api.GET("/v1/parse/jobs/{token}", { params: { path: { token } } }));

/** When the LLM is still working on some lines, poll its job until the full list is ready. */
export async function settleParse(result: ParseResult, everyMs = 1500, timeoutMs = 60_000): Promise<ParseResult> {
  if (result.status !== "pending" || !result.token) return result;
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, everyMs));
    const job = await parseJob(result.token);
    if (job.status === "done") return { ...job, source: result.source, pages: result.pages };
    if (job.status === "failed") break;
  }
  return { ...result, status: "done" }; // keep the rules result rather than nothing
}

/** An Ogg/Opus voice note of the list (encoded in the browser), read by the speech provider. */
export const parseVoice = (audio: Blob, near: Spot) =>
  upload<ParseResult>(`/v1/parse/voice${query({ lat: near?.lat, lng: near?.lng })}`, audio, "audio/ogg");

/** A photo, scan or PDF of the list (JPEG, PNG, WebP, HEIC or PDF, up to 10 MB). */
export const parseImage = (file: Blob, near: Spot) =>
  upload<ParseResult>(
    `/v1/parse/image${query({ lat: near?.lat, lng: near?.lng })}`,
    file,
    file.type || "application/octet-stream",
  );

// ---- the draft order ----

export const createOrder = (details: Record<string, unknown>, runType = "market") =>
  unwrap<Order>(api.POST("/v1/orders", { body: { run_type: runType, details } }));

export const getCurrentOrder = () => unwrap<Order>(api.GET("/v1/orders/current"));

export const updateOrder = (body: {
  details?: Record<string, unknown>;
  vehicle?: string;
  agent?: string;
  far_ok?: boolean;
  agent_note?: string;
  refresh?: boolean;
}) => unwrap<Order>(api.PATCH("/v1/orders/current", { body: { ...body, refresh: body.refresh ?? false, far_ok: body.far_ok ?? false } }));

export const getAgents = (vehicle?: string) =>
  unwrap<Match>(api.GET("/v1/orders/current/agents", { params: { query: { vehicle } } }));

/** Start a new order: the order in progress (if any) is cancelled on the server. */
export async function discardOrder(): Promise<void> {
  await fetch(`${API_BASE}/v1/orders/current`, {
    method: "DELETE",
    credentials: "include",
    headers: { "X-Requested-With": "runns-web" },
  });
}

export const uploadNoteVoice = (audio: Blob) => upload<unknown>("/v1/orders/current/note-voice", audio, "audio/ogg");

export async function deleteNoteVoice(): Promise<void> {
  await fetch(`${API_BASE}/v1/orders/current/note-voice`, {
    method: "DELETE",
    credentials: "include",
    headers: { "X-Requested-With": "runns-web" },
  });
}

export const sendCode = (phone: string, purpose: "checkout" | "find_order") =>
  unwrap<OtpSent>(api.POST("/v1/otp", { body: { phone, purpose } }));

export const checkout = (body: {
  phone: string;
  code: string;
  consent_version: string;
  vehicle?: string;
  name?: string;
  saved_places?: SavedPlace[];
}) => unwrap<Checkout>(api.POST("/v1/orders/current/checkout", { body: { ...body, saved_places: body.saved_places ?? [] } }));

// ---- after checkout ----

export const getOrder = (token: string) =>
  unwrap<Order>(api.GET("/v1/orders/by-token/{token}", { params: { path: { token } } }));

export const getTracking = (token: string) =>
  unwrap<Tracking>(api.GET("/v1/orders/by-token/{token}/tracking", { params: { path: { token } } }));

/** Call agent goes through the API, which logs the call and hands the number to the dialer. */
export const callUrl = (token: string) => `${API_BASE}/v1/orders/by-token/${encodeURIComponent(token)}/call`;

export type CancelPreview = components["schemas"]["CancelPreviewOut"];

/** What cancelling now would refund (and any fee kept) before the customer confirms. */
export const getCancelPreview = (token: string) =>
  unwrap<CancelPreview>(api.GET("/v1/orders/by-token/{token}/cancel-preview", { params: { path: { token } } }));

export const cancelOrder = (token: string) =>
  unwrap<Order>(api.POST("/v1/orders/by-token/{token}/cancel", { params: { path: { token } } }));

export const payOrder = (token: string) =>
  unwrap<PayStart>(api.POST("/v1/orders/by-token/{token}/pay", { params: { path: { token } } }));

/** "Confirming your payment…": polled after the Paystack popup closes. Only Paystack's
 * webhook (or the server's own check with Paystack) ever marks an order paid. */
export const getPayment = (token: string) =>
  unwrap<PaymentStatus>(api.GET("/v1/orders/by-token/{token}/payment", { params: { path: { token } } }));

export const getRefunds = (token: string) =>
  unwrap<Refund[]>(api.GET("/v1/orders/by-token/{token}/refunds", { params: { path: { token } } }));

export const getBanks = () => unwrap<Bank[]>(api.GET("/v1/public/banks"));

export const checkRefundAccount = (token: string, refundId: string, bankCode: string, accountNumber: string) =>
  unwrap<{ account_name: string; account_last4: string }>(
    api.POST("/v1/orders/by-token/{token}/refunds/{refund_id}/account", {
      params: { path: { token, refund_id: refundId } },
      body: { bank_code: bankCode, account_number: accountNumber },
    }),
  );

export const confirmRefundAccount = (token: string, refundId: string) =>
  unwrap<Refund>(
    api.POST("/v1/orders/by-token/{token}/refunds/{refund_id}/account/confirm", {
      params: { path: { token, refund_id: refundId } },
    }),
  );

export const decideApproval = (token: string, approvalId: string, decision: "approve" | "decline") =>
  unwrap(
    api.POST("/v1/orders/by-token/{token}/approvals/{approval_id}", {
      params: { path: { token, approval_id: approvalId } },
      body: { decision },
    }),
  );

export const getMessages = (token: string, after?: string) =>
  unwrap<ChatThread>(
    api.GET("/v1/orders/by-token/{token}/messages", { params: { path: { token }, query: { after: after ?? null } } }),
  );

export const sendMessage = (token: string, body: string, clientId: string) =>
  unwrap<ChatMessage>(
    api.POST("/v1/orders/by-token/{token}/messages", { params: { path: { token } }, body: { body, client_id: clientId } }),
  );

export const sendChatMedia = (token: string, kind: "photo" | "voice", file: Blob, clientId: string) =>
  upload<ChatMessage>(
    `/v1/orders/by-token/${encodeURIComponent(token)}/messages/media${query({ kind, client_id: clientId })}`,
    file,
    kind === "voice" ? "audio/ogg" : file.type || "image/jpeg",
  );

export const markRead = (token: string) =>
  unwrap(api.POST("/v1/orders/by-token/{token}/messages/read", { params: { path: { token } } }).then((r) => ({ ...r, data: r.data ?? {} })));

/** Your orders: the phone's recent orders, each with a fresh link to its page. */
export const findOrders = (phone: string, code: string) =>
  unwrap<FoundOrders>(api.POST("/v1/orders/find", { body: { phone, code } }));

export const getQuote = (token: string) =>
  unwrap<QuotePage>(api.GET("/v1/quotes/{token}", { params: { path: { token } } }));

/** A client-generated id so a retried send isn't posted twice. */
export function clientId(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
}

// ---- report a problem (Phase 4B §3.9) ----

export const getReportOptions = (token: string) =>
  unwrap<ReportOptions>(api.GET("/v1/orders/by-token/{token}/disputes/options", { params: { path: { token } } }));

/** A camera photo of the problem; returns its media id. */
export const uploadReportPhoto = (token: string, photo: Blob) =>
  upload<{ media_id: string }>(`/v1/orders/by-token/${encodeURIComponent(token)}/disputes/media`, photo, photo.type || "image/jpeg");

export type ReportReason = "spoiled" | "wrong_item" | "short_quantity";

export const sendReport = (token: string, body: { items: Array<{ item_id: string; reason: ReportReason }>; photo_media_ids: string[]; note?: string | null }) =>
  unwrap<CustomerDispute>(api.POST("/v1/orders/by-token/{token}/disputes", { params: { path: { token } }, body }));

/** The report on this order, or null when there is none (204). */
export async function getCurrentReport(token: string): Promise<CustomerDispute | null> {
  const { data, error, response } = await api.GET("/v1/orders/by-token/{token}/disputes/current", { params: { path: { token } } });
  if (response.status === 204) return null;
  if (error !== undefined || data === undefined) throw new ApiError(response.status, (error ?? {}) as Problem & Record<string, unknown>);
  return data;
}

export const chooseRefundTo = (token: string, disputeId: string, refund_to: "source" | "credit") =>
  unwrap<CustomerDispute>(
    api.PATCH("/v1/orders/by-token/{token}/disputes/{dispute_id}", { params: { path: { token, dispute_id: disputeId } }, body: { refund_to } }),
  );
