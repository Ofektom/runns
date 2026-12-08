import { API_BASE, getAccessToken, problemMessage } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

export type AgentMe = components["schemas"]["AgentMe"];
export type Offer = components["schemas"]["OfferOut"];
export type AgentOrder = components["schemas"]["AgentOrderOut"];
export type Home = components["schemas"]["HomeOut"];
export type Wallet = components["schemas"]["WalletOut"];
export type Profile = components["schemas"]["ProfileOut"];
export type Fix = { lat: number; lng: number; accuracy_m: number };

/** An API error carrying the problem+json `code`, so screens can react to it. */
export class AgentApiError extends Error {
  constructor(
    message: string,
    readonly code: string | undefined,
    readonly status: number | undefined,
    readonly body: Record<string, unknown>,
  ) {
    super(message);
  }
}

/** Unwrap an openapi-fetch call: the data, or an AgentApiError with the problem's code. */
export async function call<T>(promise: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await promise;
  if (error !== undefined || (data === undefined && response.status !== 204)) {
    const body = (error ?? {}) as Record<string, unknown>;
    throw new AgentApiError(problemMessage(error), body.code as string | undefined, response.status, body);
  }
  return data as T;
}

/** POST a camera capture as the raw body (the API checks the bytes, never the name). */
export async function uploadPhoto(path: string, file: Blob): Promise<string> {
  const token = getAccessToken();
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    body: file,
    credentials: "include",
    headers: {
      "content-type": file.type || "image/jpeg",
      "X-Requested-With": "runns-web",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  const body = (await response.json().catch(() => ({}))) as Record<string, unknown>;
  if (!response.ok) throw new AgentApiError(problemMessage(body), body.code as string | undefined, response.status, body);
  return String(body.media_id);
}

export const TRANSPORT: Record<string, string> = { walker: "Walk", bicycle: "Bicycle", motorbike: "Motorbike" };
