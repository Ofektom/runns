"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { FullPageLoader } from "@/components/brand/runns-loader";
import { Wordmark } from "@/components/brand/wordmark";
import { Button } from "@/components/ui/button";
import { canViewFinance } from "@/lib/admin/roles";
import { useAuth } from "@/lib/auth/auth-context";
import { cn } from "@/lib/utils";

type NavItem = { label: string; href: string; ready: boolean; visible?: (role: string) => boolean };

// Sidebar from docs/wireframes/png/overview.png. Screens arrive in Phase 5.
const NAV: NavItem[] = [
  { label: "Overview", href: "/admin", ready: true },
  { label: "Order chats", href: "/admin/chats", ready: true },
  { label: "Markets", href: "/admin/markets", ready: true },
  { label: "Live orders", href: "/admin/live", ready: true },
  { label: "Disputes", href: "/admin/disputes", ready: true },
  { label: "Agents & KYC", href: "/admin/agents", ready: true },
  { label: "Finance", href: "/admin/finance", ready: true, visible: canViewFinance },
  { label: "AI usage", href: "/admin/ai-usage", ready: true, visible: canViewFinance },
  { label: "Pricing index", href: "/admin/pricing", ready: false },
  { label: "Growth", href: "/admin/growth", ready: false },
  { label: "Places", href: "/admin/places", ready: true },
  { label: "Settings", href: "/admin/settings", ready: true },
];

const ROLE_LABEL: Record<string, string> = {
  owner: "Owner",
  ops: "Ops",
  finance: "Finance",
  support: "Support",
  marketing: "Marketing",
};

export function AdminShell({ children }: { children: ReactNode }) {
  const { status, admin, logout } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (status === "signed-out") router.replace("/admin/sign-in");
  }, [status, router]);

  if (status !== "signed-in" || !admin) {
    return <FullPageLoader />;
  }
  const visibleNav = NAV.filter((item) => !item.visible || item.visible(admin.role));
  const isActive = (href: string) => pathname === href || (href !== "/admin" && pathname.startsWith(href));

  return (
    <div className="flex min-h-screen flex-1 flex-col md:flex-row">
      {/* Phones: the same links in one scrolling row. */}
      <nav aria-label="Admin sections" className="flex items-center gap-1 overflow-x-auto border-b border-line bg-card px-3 py-2 md:hidden">
        <Wordmark size={20} />
        {visibleNav.filter((item) => item.ready).map((item) => (
          <Link
            key={item.href}
            href={item.href}
            aria-current={isActive(item.href) ? "page" : undefined}
            className={cn("shrink-0 rounded-lg px-3 py-2 text-sm", isActive(item.href) ? "bg-tint font-semibold text-primary-dark" : "text-ink")}
          >
            {item.label}
          </Link>
        ))}
      </nav>
      <aside className="hidden w-[220px] shrink-0 flex-col border-r border-line bg-card px-3.5 py-6 md:flex">
        <div className="mb-6 flex flex-col gap-1 px-3">
          <Wordmark size={24} />
          <span className="text-xs text-muted">Admin · Uyo</span>
        </div>
        <nav aria-label="Admin" className="flex flex-col gap-1">
          {visibleNav.map((item) => {
            const active = item.ready && isActive(item.href);
            return item.ready ? (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "rounded-lg px-3 py-2.5 text-sm",
                  active ? "bg-tint font-semibold text-primary-dark" : "text-ink hover:bg-ground",
                )}
              >
                {item.label}
              </Link>
            ) : (
              <span
                key={item.href}
                aria-disabled="true"
                title="Coming in Phase 5"
                className="flex cursor-not-allowed items-center justify-between rounded-lg px-3 py-2.5 text-sm text-muted"
              >
                {item.label}
                <span className="text-[10px] uppercase tracking-wide">Soon</span>
              </span>
            );
          })}
        </nav>
        <div className="mt-auto border-t border-line px-3 pt-4">
          <p className="text-sm font-semibold text-ink">{admin.name}</p>
          <p className="mb-3 text-xs text-muted">
            {ROLE_LABEL[admin.role] ?? admin.role} · {admin.email}
          </p>
          <Button
            variant="outline"
            size="sm"
            className="w-full"
            onClick={async () => {
              await logout();
              router.replace("/admin/sign-in");
            }}
          >
            Sign out
          </Button>
        </div>
      </aside>
      <main className="flex-1 px-4 py-6 md:px-8 md:py-8">{children}</main>
    </div>
  );
}
