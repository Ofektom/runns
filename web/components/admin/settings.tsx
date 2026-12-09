"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { canEditSettings } from "@/lib/admin/roles";
import { formatSetting, parseSetting, type SettingType } from "@/lib/admin/setting-value";
import { api, problemMessage } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { useAuth } from "@/lib/auth/auth-context";

type Setting = components["schemas"]["SettingOut"];

const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString("en-NG", { timeZone: "Africa/Lagos", dateStyle: "medium", timeStyle: "short" }) : null;

function Editor({ setting, onDone }: { setting: Setting; onDone: () => void }) {
  const type = setting.type as SettingType;
  const [raw, setRaw] = useState(formatSetting(type, setting.value));
  const [reason, setReason] = useState("");
  const parsed = parseSetting(type, raw);
  const save = useMutation({
    mutationFn: async () => {
      if (!parsed.ok) throw new Error(parsed.error);
      const { error } = await api.PATCH("/v1/admin/settings/{key}", {
        params: { path: { key: setting.key } },
        body: { value: parsed.value, reason },
      });
      if (error !== undefined) throw new Error(problemMessage(error));
    },
    onSuccess: onDone,
  });
  const field = "w-full rounded-lg border border-line bg-card px-3 py-2 text-sm";
  return (
    <form
      className="mt-3 flex flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      {type === "boolean" ? (
        <select aria-label="New value" className={field} value={raw} onChange={(e) => setRaw(e.target.value)}>
          <option value="true">true (on)</option>
          <option value="false">false (off)</option>
        </select>
      ) : type === "list" || type === "object" ? (
        <textarea aria-label="New value" className={`${field} font-mono`} rows={Math.min(10, raw.split("\n").length + 1)} value={raw} onChange={(e) => setRaw(e.target.value)} />
      ) : (
        <input aria-label="New value" className={field} inputMode={type === "number" ? "numeric" : undefined} value={raw} onChange={(e) => setRaw(e.target.value)} />
      )}
      {!parsed.ok ? <p className="text-sm text-critical">{parsed.error}</p> : null}
      <input aria-label="Reason for the change" placeholder="Why are you changing this?" className={field} value={reason} onChange={(e) => setReason(e.target.value)} />
      {save.error ? (
        <p role="alert" className="text-sm text-critical">
          {save.error.message}
        </p>
      ) : null}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={!parsed.ok || reason.trim().length < 3 || save.isPending}>
          Save
        </Button>
        <Button type="button" size="sm" variant="outline" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

export function SettingsAdmin() {
  const canEdit = canEditSettings(useAuth().admin?.role);
  const queryClient = useQueryClient();
  const [q, setQ] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ["admin-settings"],
    queryFn: async () => {
      const { data, error } = await api.GET("/v1/admin/settings");
      if (error !== undefined || data === undefined) throw new Error(problemMessage(error));
      return data.items;
    },
  });
  const needle = q.trim().toLowerCase();
  const items = (list.data ?? []).filter(
    (s) => !needle || s.key.toLowerCase().includes(needle) || (s.description ?? "").toLowerCase().includes(needle),
  );
  return (
    <main className="mx-auto flex max-w-4xl flex-col gap-4 p-4 md:p-8">
      <div>
        <h1 className="text-2xl font-semibold">Settings</h1>
        <p className="text-sm text-muted">
          Every business number and switch. {canEdit ? "Each change needs a reason and is recorded in the audit log." : "Only owners can change them."}
        </p>
      </div>
      <input
        type="search"
        aria-label="Search settings"
        placeholder="Search, e.g. features or float"
        className="rounded-lg border border-line bg-card px-3 py-2"
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      {list.error ? (
        <p role="alert" className="text-sm text-critical">
          {list.error.message}
        </p>
      ) : null}
      {list.isLoading ? <p className="text-sm text-muted">Loading…</p> : null}
      <ul className="flex flex-col gap-2">
        {items.map((s) => (
          <li key={s.key}>
            <Card className="p-4">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="break-all font-mono text-sm font-semibold">{s.key}</p>
                  {s.description ? <p className="text-sm text-muted">{s.description}</p> : null}
                  <p className="mt-1 break-all font-mono text-sm">{formatSetting(s.type as SettingType, s.value)}</p>
                  <p className="text-xs text-muted">
                    {s.is_default ? "Default" : `Changed${when(s.updated_at) ? ` ${when(s.updated_at)}` : ""} · default ${formatSetting(s.type as SettingType, s.default)}`}
                  </p>
                </div>
                {canEdit && editing !== s.key ? (
                  <Button size="sm" variant="outline" onClick={() => setEditing(s.key)}>
                    Change
                  </Button>
                ) : null}
              </div>
              {editing === s.key ? (
                <Editor
                  setting={s}
                  onDone={() => {
                    setEditing(null);
                    void queryClient.invalidateQueries({ queryKey: ["admin-settings"] });
                  }}
                />
              ) : null}
            </Card>
          </li>
        ))}
      </ul>
    </main>
  );
}
