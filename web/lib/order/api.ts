import { API_BASE, api, problemMessage, type Problem } from "@/lib/api/client";
import type {
  Agent,
  Checkout,
  LocationResult,
  Order,
  OtpSent,
  ParseResult,
  PayStart,
  PublicConfig,
  QuotePage,
} from "@/lib/api/types";

/** A refusal from the API, with its problem+json body (code, retry_after_seconds, ...). */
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
}

async function unwrap<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await call;
  if (error !== undefined || data === undefined) {
    throw new ApiError(response.status, (error ?? {}) as Problem & Record<string, unknown>);
  }
  return data;
}

export const getConfig = () => unwrap<PublicConfig>(api.GET("/v1/public/config"));

export const resolveLocation = (lat: number, lng: number) =>
  unwrap<LocationResult>(api.POST("/v1/locations/resolve", { body: { lat, lng } }));

export const createLead = (body: { lat: number; lng: number; landmark?: string; phone?: string; consent: boolean }) =>
  unwrap(api.POST("/v1/leads", { body }));

export const searchItems = (q: string, market: string) =>
  unwrap(api.GET("/v1/catalog/items", { params: { query: { q, market: market === "nearest" ? "itam" : market } } }));

export const estimateItems = (market: string, items: Array<{ item_id: string; quantity_milli: number }>) =>
  unwrap(api.POST("/v1/catalog/estimate", { body: { market: market === "nearest" ? "itam" : market, items } }));

export const parseText = (text: string, market: string) =>
  unwrap<ParseResult>(api.POST("/v1/parse/text", { body: { text, market: market === "nearest" ? null : market } }));

export const parseJob = (token: string) =>
  unwrap<ParseResult>(api.GET("/v1/parse/jobs/{token}", { params: { path: { token } } }));

/** When the LLM is still working on some lines, poll its job until the full list is ready. */
export async function settleParse(result: ParseResult, everyMs = 1500, timeoutMs = 60_000): Promise<ParseResult> {
  if (result.status !== "pending" || !result.token) return result;
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, everyMs));
    const job = await parseJob(result.token);
    if (job.status === "done") return job;
    if (job.status === "failed") break;
  }
  return { ...result, status: "done" }; // keep the rules result rather than nothing
}

/** Upload an Ogg/Opus voice note (encoded in the browser). */
export async function parseVoice(audio: Blob, market: string): Promise<ParseResult> {
  const query = market === "nearest" ? "" : `?market=${encodeURIComponent(market)}`;
  const response = await fetch(`${API_BASE}/v1/parse/voice${query}`, {
    method: "POST",
    body: audio,
    credentials: "include",
    headers: { "Content-Type": "audio/ogg", "X-Requested-With": "runns-web" },
  });
  const body = (await response.json().catch(() => ({}))) as unknown;
  if (!response.ok) throw new ApiError(response.status, body as Problem & Record<string, unknown>);
  return body as ParseResult;
}

export const createOrder = (details: Record<string, unknown>, runType = "market") =>
  unwrap<Order>(api.POST("/v1/orders", { body: { run_type: runType, details } }));

export const getCurrentOrder = () => unwrap<Order>(api.GET("/v1/orders/current"));

export const updateOrder = (body: {
  details?: Record<string, unknown>;
  vehicle?: string;
  agent?: string;
  refresh?: boolean;
}) => unwrap<Order>(api.PATCH("/v1/orders/current", { body: { ...body, refresh: body.refresh ?? false } }));

export const getAgents = (vehicle?: string) =>
  unwrap<Agent[]>(api.GET("/v1/orders/current/agents", { params: { query: { vehicle } } }));

export const sendCode = (phone: string, purpose: "checkout" | "find_order") =>
  unwrap<OtpSent>(api.POST("/v1/otp", { body: { phone, purpose } }));

export const checkout = (body: { name: string; phone: string; code: string; consent_version: string; vehicle?: string }) =>
  unwrap<Checkout>(api.POST("/v1/orders/current/checkout", { body }));

export const getOrder = (token: string) =>
  unwrap<Order>(api.GET("/v1/orders/by-token/{token}", { params: { path: { token } } }));

export const cancelOrder = (token: string) =>
  unwrap<Order>(api.POST("/v1/orders/by-token/{token}/cancel", { params: { path: { token } } }));

export const payOrder = (token: string) =>
  unwrap<PayStart>(api.POST("/v1/orders/by-token/{token}/pay", { params: { path: { token } } }));

export const findOrders = (phone: string, code: string) =>
  unwrap(api.POST("/v1/orders/find", { body: { phone, code } }));

export const getQuote = (token: string) =>
  unwrap<QuotePage>(api.GET("/v1/quotes/{token}", { params: { path: { token } } }));
