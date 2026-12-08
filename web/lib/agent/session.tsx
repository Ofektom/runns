"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { type AgentMe, call } from "@/lib/agent/api";
import { api, setAccessToken } from "@/lib/api/client";

type Status = "loading" | "signed-in" | "signed-out";

type AgentSession = {
  status: Status;
  me: AgentMe | null;
  /** Send the SMS code. Returns the last 4 digits it went to. */
  sendCode: (phone: string) => Promise<string>;
  /** Check the code; `consent` is needed the first time (the privacy notice). */
  verify: (phone: string, code: string, consent: boolean) => Promise<void>;
  reload: () => Promise<void>;
  setMe: (me: AgentMe) => void;
  signOut: () => Promise<void>;
};

const Context = createContext<AgentSession | null>(null);
const REFRESH_MARGIN_MS = 60_000;

/** The agent's session: an in-memory access token, renewed from the refresh cookie. */
export function AgentSessionProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [me, setMe] = useState<AgentMe | null>(null);
  const [expiresAt, setExpiresAt] = useState<number | null>(null);

  const accept = useCallback((token: string, who: AgentMe, expiresIn: number) => {
    setAccessToken(token);
    setMe(who);
    setExpiresAt(Date.now() + expiresIn * 1000);
    setStatus("signed-in");
  }, []);

  const local = useCallback(() => {
    setAccessToken(null);
    setMe(null);
    setExpiresAt(null);
    setStatus("signed-out");
  }, []);

  const refresh = useCallback(
    (cancelled: () => boolean = () => false) =>
      api
        .POST("/v1/agent/auth/refresh")
        .then(({ data }) => {
          if (cancelled()) return;
          if (data) accept(data.access_token, data.agent, data.expires_in);
          else local();
        })
        .catch(() => {
          if (!cancelled()) local();
        }),
    [accept, local],
  );

  useEffect(() => {
    let cancelled = false;
    void refresh(() => cancelled);
    return () => {
      cancelled = true;
    };
  }, [refresh]);

  useEffect(() => {
    if (expiresAt === null) return;
    let cancelled = false;
    const timer = window.setTimeout(() => void refresh(() => cancelled), Math.max(expiresAt - Date.now() - REFRESH_MARGIN_MS, 5_000));
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [expiresAt, refresh]);

  const sendCode = useCallback(async (phone: string) => {
    const sent = await call(api.POST("/v1/agent/auth/otp", { body: { phone } }));
    return sent.phone_last4;
  }, []);

  const verify = useCallback(
    async (phone: string, code: string, consent: boolean) => {
      const out = await call(api.POST("/v1/agent/auth/verify", { body: { phone, code, consent } }));
      accept(out.access_token, out.agent, out.expires_in);
    },
    [accept],
  );

  const reload = useCallback(async () => {
    setMe(await call(api.GET("/v1/agent/me")));
  }, []);

  const signOut = useCallback(async () => {
    try {
      await api.POST("/v1/agent/auth/logout");
    } finally {
      local();
    }
  }, [local]);

  const value = useMemo(
    () => ({ status, me, sendCode, verify, reload, setMe, signOut }),
    [status, me, sendCode, verify, reload, signOut],
  );
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useAgent(): AgentSession {
  const ctx = useContext(Context);
  if (!ctx) throw new Error("useAgent must be used inside <AgentSessionProvider>");
  return ctx;
}
