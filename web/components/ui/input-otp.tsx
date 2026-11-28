"use client";

import { OTPInput, OTPInputContext } from "input-otp";
import { useContext, type ComponentProps } from "react";

import { cn } from "@/lib/utils";

export function InputOTP({ className, containerClassName, ...props }: ComponentProps<typeof OTPInput>) {
  return (
    <OTPInput
      containerClassName={cn("flex items-center gap-2 has-[:disabled]:opacity-50", containerClassName)}
      className={cn("disabled:cursor-not-allowed", className)}
      {...props}
    />
  );
}

export function InputOTPGroup({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("flex items-center gap-2", className)} {...props} />;
}

export function InputOTPSlot({ index, className, ...props }: ComponentProps<"div"> & { index: number }) {
  const ctx = useContext(OTPInputContext);
  const slot = ctx?.slots[index];
  return (
    <div
      data-active={slot?.isActive}
      className={cn(
        "relative flex h-12 w-10 items-center justify-center rounded-lg border border-input bg-card font-heading text-lg text-ink data-[active=true]:ring-2 data-[active=true]:ring-ring",
        className,
      )}
      {...props}
    >
      {slot?.char}
      {slot?.hasFakeCaret && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
          <div className="h-5 w-px animate-pulse bg-ink" />
        </div>
      )}
    </div>
  );
}
