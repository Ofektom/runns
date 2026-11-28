"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { api, problemMessage, setAccessToken } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

export type Admin = components["schemas"]["AdminOut"];
export type LoginStep = components["schemas"]["LoginResponse"];

type Status = "loading" | "signed-in" | "signed-out";

type AuthContextValue = {
  status: Status;
  admin: Admin | null;
  /** Step 1: email + password. Returns the challenge for step 2. */
  login: (email: string, password: string) => Promise<LoginStep>;
  /** Step 2: the 6-digit code from the authenticator app. */
  verifyTotp: (challengeToken: string, code: string) => Promise<void>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

const REFRESH_MARGIN_MS = 60_000;

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [admin, setAdmin] = useState<Admin | null>(null);
  const [expiresAt, setExpiresAt] = useState<number | null>(null);

  const accept = useCallback((token: string, who: Admin, expiresIn: number) => {
    setAccessToken(token);
    setAdmin(who);
    setExpiresAt(Date.now() + expiresIn * 1000);
    setStatus("signed-in");
  }, []);

  const signOutLocally = useCallback(() => {
    setAccessToken(null);
    setAdmin(null);
    setExpiresAt(null);
    setStatus("signed-out");
  }, []);

  // Ask the API for a fresh access token using the refresh cookie; state changes only in
  // the promise callback, and not at all once the caller has gone away.
  const refresh = useCallback(
    (isCancelled: () => boolean = () => false) =>
      api
        .POST("/v1/admin/auth/refresh")
        .then(({ data }) => {
          if (isCancelled()) return;
          if (data) accept(data.access_token, data.admin, data.expires_in);
          else signOutLocally();
        })
        .catch(() => {
          if (!isCancelled()) signOutLocally();
        }),
    [accept, signOutLocally],
  );

  // The access token lives only in memory; on load, the refresh cookie restores the session.
  useEffect(() => {
    let cancelled = false;
    void refresh(() => cancelled);
    return () => {
      cancelled = true;
    };
  }, [refresh]);

  // Renew shortly before the access token expires.
  useEffect(() => {
    if (expiresAt === null) return;
    let cancelled = false;
    const wait = Math.max(expiresAt - Date.now() - REFRESH_MARGIN_MS, 5_000);
    const timer = window.setTimeout(() => void refresh(() => cancelled), wait);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [expiresAt, refresh]);

  const login = useCallback(async (email: string, password: string) => {
    const { data, error } = await api.POST("/v1/admin/auth/login", { body: { email, password } });
    if (!data) throw new Error(problemMessage(error));
    return data;
  }, []);

  const verifyTotp = useCallback(
    async (challengeToken: string, code: string) => {
      const { data, error } = await api.POST("/v1/admin/auth/totp", {
        body: { challenge_token: challengeToken, code },
      });
      if (!data) throw new Error(problemMessage(error));
      accept(data.access_token, data.admin, data.expires_in);
    },
    [accept],
  );

  const logout = useCallback(async () => {
    try {
      await api.POST("/v1/admin/auth/logout");
    } finally {
      signOutLocally();
    }
  }, [signOutLocally]);

  const value = useMemo(
    () => ({ status, admin, login, verifyTotp, logout }),
    [status, admin, login, verifyTotp, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
