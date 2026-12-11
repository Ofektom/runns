/** Website settings from env (domains and names live in env only, CLAUDE.md rule 21). */

export const SITE_PAGES = [
  { href: "/", label: "Home" },
  { href: "/how-it-works", label: "How it works" },
  { href: "/become-an-agent", label: "Become an agent" },
  { href: "/pricing", label: "Pricing and safety" },
  { href: "/help", label: "Help" },
] as const;

/** Runns is one product in the Kopkad Suite (Phase 4A). The suite's site is a link, not a Runns host. */
export const KOPKAD_SUITE_URL = "https://kopkad.ng";

/** The company behind Runns (Phase 4B, Part A). Env can override the name; the RC number is fixed. */
export const COMPANY_LEGAL_NAME = "Kopkad Technology Systems Ltd";
export const COMPANY_RC_NUMBER = "9920179";

export function legalName(raw: string | undefined = process.env.NEXT_PUBLIC_COMPANY_LEGAL_NAME): string {
  return raw?.trim() || COMPANY_LEGAL_NAME;
}

/**
 * The site's public origin for absolute URLs (canonical links, Open Graph, sitemap).
 * NEXT_PUBLIC_SITE_URL wins; on Vercel without it, the project's production domain
 * (VERCEL_PROJECT_PRODUCTION_URL, e.g. runns.kopkad.ng) so search engines never see
 * localhost; locally, localhost.
 */
export function siteUrl(
  raw: string | undefined = process.env.NEXT_PUBLIC_SITE_URL,
  vercelProduction: string | undefined = process.env.VERCEL_PROJECT_PRODUCTION_URL,
): URL {
  const candidates = [raw?.trim(), vercelProduction?.trim() ? `https://${vercelProduction.trim()}` : undefined];
  for (const candidate of candidates) {
    if (!candidate) continue;
    try {
      return new URL(candidate);
    } catch {
      // try the next one
    }
  }
  return new URL("http://localhost:3000");
}

/** Website pages search engines should list (robots.txt and sitemap.xml). */
export const INDEXED_PATHS = [...SITE_PAGES.map((p) => p.href), "/privacy", "/terms"] as const;

/** Paths that are private or per-person: never indexed (they also carry noindex). */
export const PRIVATE_PATHS = ["/order", "/o/", "/q/", "/track/", "/agent", "/admin", "/api/"] as const;

/** Where server components reach the API: the proxy target in production, else the dev API. */
export function serverApiBase(env: Record<string, string | undefined> = process.env): string | null {
  const target = (env.API_PROXY_TARGET ?? env.NEXT_PUBLIC_API_BASE ?? "").trim().replace(/\/+$/, "");
  return target.startsWith("http") ? target : null;
}
