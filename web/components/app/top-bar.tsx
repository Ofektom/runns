"use client";

import { ChevronLeft } from "lucide-react";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";

import { IconButton } from "@/components/app/icon-button";
import { StepDots } from "@/components/app/step-dots";
import { WhatsAppButton } from "@/components/brand/whatsapp-button";
import { go } from "@/lib/app/transitions";
import { haptics } from "@/lib/app/haptics";

/**
 * The app's top bar: back, a title, the step dots on steps 1–4, and the WhatsApp button top
 * right on every app screen.
 */
export function TopBar({
  title,
  back,
  step,
  left,
  children,
}: {
  title?: ReactNode;
  back?: string | (() => void); // a path, or a handler
  step?: number;
  left?: ReactNode;
  children?: ReactNode;
}) {
  const router = useRouter();
  const onBack = () => {
    haptics.tap();
    if (typeof back === "function") back();
    else if (back) go(router, back, "back");
  };
  return (
    <header className="safe-top sticky top-0 z-20 bg-ground/95 backdrop-blur supports-[backdrop-filter]:bg-ground/80">
      <div className="flex min-h-[60px] items-center gap-2 px-4 py-2.5">
        {back ? (
          <IconButton label="Back" onClick={onBack}>
            <ChevronLeft aria-hidden="true" className="size-6" />
          </IconButton>
        ) : null}
        {left}
        {title ? <h1 className="ml-1 truncate font-heading text-xl font-semibold text-ink">{title}</h1> : null}
        <span className="flex-1" />
        {children}
        {step ? <StepDots step={step} /> : null}
        <WhatsAppButton size={26} />
      </div>
    </header>
  );
}
