import { NextResponse, type NextRequest } from "next/server";

import { route } from "@/lib/hosts";

/** Website on one host, customer app on another (lib/hosts.ts). A no-op on a single host. */
export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const decision = route(request.headers.get("host") ?? "", pathname, search);
  if (decision.kind === "rewrite") {
    const url = request.nextUrl.clone();
    url.pathname = decision.path;
    return NextResponse.rewrite(url);
  }
  if (decision.kind === "redirect") return NextResponse.redirect(decision.url, 308);
  return NextResponse.next();
}

export const config = {
  // Pages only: never the API rewrite, Next.js assets or public files.
  matcher: ["/((?!api/|_next/|vendor/|brand/|icons/|map/|.*\\.(?:png|svg|ico|webmanifest|js|json|txt|xml)$).*)"],
};
