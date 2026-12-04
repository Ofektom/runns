"use client";

import { Menu, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { BottomSheet } from "@/components/app/bottom-sheet";
import { appHref } from "@/lib/hosts";
import { SITE_PAGES } from "@/lib/site";

/** The website menu (the one bit of client JS on the site). */
export function MenuSheet({ current }: { current: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        aria-label="Menu"
        aria-expanded={open}
        onClick={() => setOpen(true)}
        className="flex size-11 items-center justify-center rounded-full text-ink hover:bg-ground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
      >
        <Menu aria-hidden="true" className="size-6" />
      </button>
      {open ? (
        <BottomSheet modal title="Menu" onClose={() => setOpen(false)}>
          <div className="flex items-center justify-between">
            <h2 className="font-heading text-xl font-semibold">Menu</h2>
            <button type="button" aria-label="Close menu" onClick={() => setOpen(false)} className="flex size-11 items-center justify-center rounded-full">
              <X aria-hidden="true" className="size-5" />
            </button>
          </div>
          <nav aria-label="Menu">
            <ul className="flex flex-col">
              {[...SITE_PAGES, { href: appHref("/order/find"), label: "Find my order" }, { href: appHref(), label: "Open the app" }].map((p) => (
                <li key={p.href}>
                  <Link
                    href={p.href}
                    onClick={() => setOpen(false)}
                    aria-current={current === p.href ? "page" : undefined}
                    className="flex min-h-12 items-center border-b border-line text-base font-medium text-ink aria-[current=page]:text-primary"
                  >
                    {p.label}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        </BottomSheet>
      ) : null}
    </>
  );
}
