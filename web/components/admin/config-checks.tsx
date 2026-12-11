"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { Card } from "@/components/ui/card";
import { api } from "@/lib/api/client";

/** Overview warning: env keys missing on the host and settings missing from the table. */
export function ConfigChecks() {
  const checks = useQuery({
    queryKey: ["admin-config-checks"],
    queryFn: async () => (await api.GET("/v1/admin/settings/checks")).data ?? null,
  });
  const env = checks.data?.env_missing ?? [];
  const settings = checks.data?.settings_missing ?? [];
  if (env.length === 0 && settings.length === 0) return null;
  return (
    <Card role="alert" className="mb-4 border-critical text-sm">
      <p className="font-semibold text-critical">The server&apos;s configuration needs attention</p>
      {env.length > 0 ? (
        <p className="mt-1">
          Missing on Render (Environment): <span className="font-mono">{env.join(", ")}</span>. Copy the values from{" "}
          <span className="font-mono">render.yaml</span>; Render redeploys when you save.
        </p>
      ) : null}
      {settings.length > 0 ? (
        <p className="mt-1">
          {settings.length} settings are missing and use their defaults. They are added at the next deploy, or see{" "}
          <Link className="underline" href="/admin/settings">
            Settings
          </Link>
          .
        </p>
      ) : null}
    </Card>
  );
}
