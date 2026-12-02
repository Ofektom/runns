import type { components } from "./schema";

type S = components["schemas"];
export type PublicConfig = S["PublicConfig"];
export type RunType = S["RunTypeOut"];
export type Slot = S["SlotOut"];
export type LocationResult = S["LocationOut"];
export type ParsedRow = S["ParsedRowOut"];
export type ParseResult = S["ParseOut"];
export type Order = S["OrderOut"];
export type Quote = S["QuoteOut"];
export type QuoteOption = S["OptionOut"];
export type OrderItem = S["ItemOut"];
export type Agent = S["AgentOut"];
export type Checkout = S["CheckoutOut"];
export type OtpSent = S["OtpOut"];
export type QuotePage = S["QuotePageOut"];
export type PayStart = S["PayOut"];
