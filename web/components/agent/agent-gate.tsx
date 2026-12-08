"use client";

import type { ReactNode } from "react";

import { JoinFlow } from "@/components/agent/join";
import { SignIn } from "@/components/agent/sign-in";
import { useAgent } from "@/lib/agent/session";

/** Signed out → sign in; joining or in review → the join steps; approved → the app. */
export function AgentGate({ children }: { children: ReactNode }) {
  const { status, me } = useAgent();
  if (status === "loading") {
    return (
      <div className="flex flex-1 items-center justify-center" aria-busy="true">
        <span className="size-8 animate-spin rounded-full border-4 border-line border-t-primary" />
      </div>
    );
  }
  if (status === "signed-out" || !me) return <SignIn />;
  if (me.status !== "active") return <JoinFlow />;
  return <>{children}</>;
}
