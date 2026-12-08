/**
 * The website and the customer app live on different hosts in production: the website on
 * NEXT_PUBLIC_SITE_URL (https://runns.kopkad.ng) and the app on NEXT_PUBLIC_APP_URL (unset in
 * production: the app shares the website's host at /order), served by one Next.js project. Hosts live in env only (CLAUDE.md
 * rule 21). With either unset, or both the same origin (local dev, tests, the interim
 * runns.vercel.app), everything stays on one host and links are plain paths.
 */

const APP_PATHS = [/^\/order(\/|$)/, /^\/o\//, /^\/q\//, /^\/track\//];
const SITE_PATHS = [/^\/how-it-works$/, /^\/become-an-agent$/, /^\/pricing$/, /^\/help$/, /^\/terms$/, /^\/privacy$/];

function origin(raw: string | undefined | null): string | null {
  try {
    return raw?.trim() ? new URL(raw.trim()).origin : null;
  } catch {
    return null;
  }
}

export type Hosts = { site: string | null; app: string | null; split: boolean };

export function hosts(
  site: string | undefined = process.env.NEXT_PUBLIC_SITE_URL,
  app: string | undefined = process.env.NEXT_PUBLIC_APP_URL,
): Hosts {
  const s = origin(site);
  const a = origin(app);
  return { site: s, app: a, split: Boolean(s && a && s !== a) };
}

export const isAppPath = (path: string) => APP_PATHS.some((re) => re.test(path));
export const isSitePath = (path: string) => SITE_PATHS.some((re) => re.test(path));

/** A link from the website into the app ("/order" opens the app's first screen). */
export function appHref(path = "/order", h: Hosts = hosts()): string {
  if (!h.split) return path;
  return `${h.app}${path === "/order" ? "/" : path}`;
}

/** A link from the app to a website page (privacy notice, help). */
export function siteHref(path: string, h: Hosts = hosts()): string {
  return h.split ? `${h.site}${path}` : path;
}

export type Route = { kind: "next" } | { kind: "rewrite"; path: string } | { kind: "redirect"; url: string };

/** Where a request should go, from its host and path (the proxy acts on this). */
export function route(host: string, path: string, search: string, h: Hosts = hosts()): Route {
  if (!h.split || !h.site || !h.app) return { kind: "next" };
  const requested = host.toLowerCase();
  const appHost = new URL(h.app).host;
  const siteHost = new URL(h.site).host;
  if (requested === appHost) {
    if (path === "/") return { kind: "rewrite", path: "/order" };
    if (isSitePath(path)) return { kind: "redirect", url: `${h.site}${path}${search}` };
    return { kind: "next" };
  }
  if (requested === siteHost || requested === `www.${siteHost}`) {
    if (isAppPath(path)) return { kind: "redirect", url: `${h.app}${path === "/order" ? "/" : path}${search}` };
  }
  return { kind: "next" };
}
