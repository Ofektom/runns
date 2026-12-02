/** WhatsApp chat link for the customer web (docs/wireframes/BRAND.md "WhatsApp button"). */

export type WhatsAppMode = "human" | "assistant";

/** A one-to-one https://wa.me/<digits> link, or null. Group invites and other hosts are refused. */
export function whatsappChatUrl(raw: string | undefined | null): string | null {
  if (!raw) return null;
  try {
    const url = new URL(raw.trim());
    if (url.protocol !== "https:" || url.hostname !== "wa.me") return null;
    if (!/^\/\d{7,15}$/.test(url.pathname)) return null;
    return `https://wa.me${url.pathname}${url.search}`;
  } catch {
    return null;
  }
}

export function whatsappMode(raw: string | undefined | null): WhatsAppMode {
  return raw === "assistant" ? "assistant" : "human";
}

/** Meta's official logo, placed unmodified from the WhatsApp Brand Resource Center logo pack. */
export const WHATSAPP_LOGO_SRC = "/brand/whatsapp/whatsapp-logo.svg";
