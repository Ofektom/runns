/** Website settings from env (domains and names live in env only, CLAUDE.md rule 21). */

export const SITE_PAGES = [
  { href: "/", label: "Home" },
  { href: "/how-it-works", label: "How it works" },
  { href: "/become-an-agent", label: "Become an agent" },
  { href: "/pricing", label: "Pricing and safety" },
  { href: "/help", label: "Help" },
] as const;

/** The company's legal name for the footer; a visible placeholder until it's set. */
export function legalName(raw: string | undefined = process.env.NEXT_PUBLIC_COMPANY_LEGAL_NAME): string {
  return raw?.trim() || "[COMPANY LEGAL NAME]";
}

/** The site's public origin for absolute metadata URLs (Open Graph), or a local default. */
export function siteUrl(raw: string | undefined = process.env.NEXT_PUBLIC_SITE_URL): URL {
  try {
    return new URL(raw?.trim() || "http://localhost:3000");
  } catch {
    return new URL("http://localhost:3000");
  }
}

/** Where server components reach the API: the proxy target in production, else the dev API. */
export function serverApiBase(env: Record<string, string | undefined> = process.env): string | null {
  const target = (env.API_PROXY_TARGET ?? env.NEXT_PUBLIC_API_BASE ?? "").trim().replace(/\/+$/, "");
  return target.startsWith("http") ? target : null;
}
