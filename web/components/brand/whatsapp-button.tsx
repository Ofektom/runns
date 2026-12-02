import { WHATSAPP_LOGO_SRC, whatsappChatUrl, whatsappMode, type WhatsAppMode } from "@/lib/whatsapp";

type Props = {
  url?: string | null;
  mode?: WhatsAppMode | string | null;
  size?: number; // logo size in px (44 px minimum touch target is kept by the clear space)
};

/**
 * Meta's official WhatsApp logo, unmodified, as a link to the Runns chat. No text: the
 * accessible name is "WhatsApp" in both modes. In assistant mode a ring is drawn around the
 * button, outside the logo's clear space and never touching it; the logo itself is identical.
 * Hidden when no valid one-to-one wa.me link is configured.
 */
export function WhatsAppButton({
  url = process.env.NEXT_PUBLIC_WHATSAPP_CHAT_URL,
  mode = process.env.NEXT_PUBLIC_WHATSAPP_MODE,
  size = 28,
}: Props) {
  const href = whatsappChatUrl(url);
  if (!href) return null;
  const resolved = whatsappMode(mode);
  const clear = Math.round(size / 4); // clear space around the logo
  const box = size + clear * 2;
  return (
    <span className="relative inline-flex" data-mode={resolved}>
      {resolved === "assistant" ? (
        <span aria-hidden="true" data-testid="whatsapp-ring" className="wa-ring pointer-events-none absolute -inset-1.5 rounded-full" />
      ) : null}
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        aria-label="WhatsApp"
        className="relative inline-flex items-center justify-center rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        style={{ width: Math.max(box, 44), height: Math.max(box, 44) }}
      >
        {/* eslint-disable-next-line @next/next/no-img-element -- the official file, served as is */}
        <img data-testid="whatsapp-logo" src={WHATSAPP_LOGO_SRC} alt="" width={size} height={size} />
      </a>
    </span>
  );
}
