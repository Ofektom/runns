"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { FullPageLoader } from "@/components/brand/runns-loader";
import { Wordmark } from "@/components/brand/wordmark";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/auth-context";
import { cn } from "@/lib/utils";

type NavItem = { label: string; href: string; ready: boolean };

// Sidebar from docs/wireframes/png/overview.png. Screens arrive in Phase 5.
const NAV: NavItem[] = [
  { label: "Overview", href: "/admin", ready: true },
  { label: "Order chats", href: "/admin/chats", ready: true },
  { label: "Markets", href: "/admin/markets", ready: true },
  { label: "Live orders", href: "/admin/orders", ready: false },
  { label: "Disputes", href: "/admin/disputes", ready: false },
  { label: "Agents & KYC", href: "/admin/agents", ready: false },
  { label: "Finance", href: "/admin/finance", ready: false },
  { label: "Pricing index", href: "/admin/pricing", ready: false },
  { label: "Growth", href: "/admin/growth", ready: false },
  { label: "Settings", href: "/admin/settings", ready: false },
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

  return (
    <div className="flex min-h-screen flex-1">
      <aside className="flex w-[220px] shrink-0 flex-col border-r border-line bg-card px-3.5 py-6">
        <div className="mb-6 flex flex-col gap-1 px-3">
          <Wordmark size={24} />
          <span className="text-xs text-muted">Admin · Uyo</span>
        </div>
        <nav aria-label="Admin" className="flex flex-col gap-1">
          {NAV.map((item) => {
            const active = item.ready && (pathname === item.href || (item.href !== "/admin" && pathname.startsWith(item.href)));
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
      <main className="flex-1 px-8 py-8">{children}</main>
    </div>
  );
}
