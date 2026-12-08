"use client";

import { useEffect, useRef } from "react";

import { call } from "@/lib/agent/api";
import { getFix } from "@/lib/agent/location";
import { api } from "@/lib/api/client";

/** While `active`, send a location fix as often as the server asks (`next_seconds`). */
export function usePresence(active: boolean, onError?: (message: string) => void) {
  const report = useRef(onError);
  useEffect(() => {
    report.current = onError;
  }, [onError]);
  useEffect(() => {
    if (!active) return;
    let stopped = false;
    let timer: number | undefined;
    const tick = async () => {
      let wait = 60;
      try {
        const fix = await getFix();
        const out = await call(api.POST("/v1/agent/presence", { body: fix }));
        wait = out.next_seconds;
      } catch (e) {
        report.current?.(e instanceof Error ? e.message : "Location not sent");
      }
      if (!stopped) timer = window.setTimeout(() => void tick(), Math.max(10, wait) * 1000);
    };
    void tick();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [active]);
}
