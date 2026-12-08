"use client";

import { Camera, Home, List, User, Wallet } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useRef, type ReactNode } from "react";

import { formatNaira } from "@/lib/money";
import { cn } from "@/lib/utils";

export const primaryBtn =
  "flex min-h-14 w-full items-center justify-center gap-2 rounded-2xl bg-primary px-4 text-base font-semibold text-white transition-colors hover:bg-primary-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:bg-line-strong disabled:text-muted";
export const ghostBtn =
  "flex min-h-14 items-center justify-center gap-2 rounded-2xl border border-line-strong bg-card px-4 text-base font-semibold text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-50";
export const fieldClass =
  "min-h-12 w-full rounded-xl border border-line-strong bg-card px-3.5 text-base text-ink placeholder:text-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary";

export function Screen({ children, nav = false, className }: { children: ReactNode; nav?: boolean; className?: string }) {
  return (
    <div className={cn("flex min-h-dvh flex-col", className)}>
      <main className={cn("safe-top flex flex-1 flex-col gap-4 px-4 pt-4", nav ? "pb-24" : "pb-6")}>{children}</main>
      {nav ? <BottomNav /> : null}
    </div>
  );
}

const TABS = [
  { href: "/agent", label: "Home", icon: Home },
  { href: "/agent/orders", label: "Orders", icon: List },
  { href: "/agent/wallet", label: "Wallet", icon: Wallet },
  { href: "/agent/profile", label: "Profile", icon: User },
];

/** Home, Orders, Wallet, Profile. The WhatsApp tab arrives with WhatsApp mode (Phase 4B). */
export function BottomNav() {
  const path = usePathname();
  return (
    <nav aria-label="Agent" className="safe-bottom fixed inset-x-0 bottom-0 z-30 mx-auto flex max-w-md justify-around border-t border-line bg-card px-2 pt-2 pb-3">
      {TABS.map(({ href, label, icon: Icon }) => {
        const active = href === "/agent" ? path === href : path.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={cn("flex min-h-12 min-w-16 flex-col items-center justify-center gap-0.5 text-xs", active ? "font-semibold text-primary" : "text-muted")}
          >
            <Icon aria-hidden="true" className="size-6" />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <section className={cn("rounded-[20px] border border-line bg-card p-4", className)}>{children}</section>;
}

export function Badge({ children, tone = "mint" }: { children: ReactNode; tone?: "mint" | "amber" | "grey" | "red" }) {
  const tones = {
    mint: "bg-success-bg text-primary-dark",
    amber: "bg-warning-bg text-warning",
    grey: "bg-frame text-muted",
    red: "bg-critical-bg text-critical",
  };
  return <span className={cn("inline-flex items-center rounded-full px-2.5 py-0.5 text-sm font-medium", tones[tone])}>{children}</span>;
}

/** Released against proven, and what unlocks the next money. */
export function MoneyBar({
  released,
  proven,
  next,
  proveMore,
  dark = true,
}: {
  released: number;
  proven: number;
  next: number | null | undefined;
  proveMore: number;
  dark?: boolean;
}) {
  const share = released > 0 ? Math.min(100, Math.round((proven / released) * 100)) : 0;
  return (
    <div className={cn("rounded-[20px] p-4", dark ? "bg-primary text-white" : "bg-ground text-ink")}>
      <div className="flex justify-between text-[15px] font-medium">
        <span>Released {formatNaira(released)}</span>
        <span>Proven {formatNaira(proven)}</span>
      </div>
      <div className={cn("mt-2 h-2 overflow-hidden rounded-full", dark ? "bg-white/25" : "bg-line")} role="progressbar" aria-valuenow={share} aria-valuemin={0} aria-valuemax={100} aria-label="Proven with photos">
        <div className="h-full rounded-full bg-bright" style={{ width: `${share}%` }} />
      </div>
      {next ? (
        <p className={cn("mt-2 text-sm", dark ? "text-white/85" : "text-muted")}>
          {proveMore > 0 ? `Prove ${formatNaira(proveMore)} more (90%) to get the next ${formatNaira(next)}` : `The next ${formatNaira(next)} is on its way`}
        </p>
      ) : null}
    </div>
  );
}

/** A camera-only photo: the file picker opens the camera (`capture`), never the gallery. */
export function CameraButton({
  label,
  facing = "environment",
  onPhoto,
  disabled,
  className,
}: {
  label: ReactNode;
  facing?: "user" | "environment";
  onPhoto: (file: File) => void;
  disabled?: boolean;
  className?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <button type="button" className={className ?? primaryBtn} disabled={disabled} onClick={() => input.current?.click()}>
        <Camera aria-hidden="true" className="size-5" />
        {label}
      </button>
      <input
        ref={input}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        capture={facing}
        className="sr-only"
        tabIndex={-1}
        aria-hidden="true"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) onPhoto(file);
          e.target.value = "";
        }}
      />
    </>
  );
}

export function ErrorLine({ message }: { message: string | null | undefined }) {
  if (!message) return null;
  return (
    <p role="alert" className="rounded-xl bg-critical-bg px-3 py-2 text-sm text-critical">
      {message}
    </p>
  );
}

export function Stat({ label, value }: { label: string; value: ReactNode }) {
  return (
    <Card>
      <p className="text-sm text-muted">{label}</p>
      <p className="mt-1 font-heading text-2xl font-semibold text-ink">{value}</p>
    </Card>
  );
}
