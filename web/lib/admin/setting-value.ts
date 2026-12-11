/** Turn what an owner typed on the Settings screen into a value of the setting's type. */
export type SettingType = "number" | "boolean" | "text" | "list" | "object";

export type Parsed = { ok: true; value: unknown } | { ok: false; error: string };

export function formatSetting(type: SettingType, value: unknown): string {
  if (type === "text") return String(value ?? "");
  if (type === "list" || type === "object") return JSON.stringify(value, null, 2);
  return String(value);
}

export function parseSetting(type: SettingType, raw: string): Parsed {
  const text = raw.trim();
  switch (type) {
    case "boolean":
      if (text === "true" || text === "false") return { ok: true, value: text === "true" };
      return { ok: false, error: "Choose true or false." };
    case "number": {
      const n = Number(text.replace(/[,_\s]/g, ""));
      if (text === "" || !Number.isFinite(n)) return { ok: false, error: "Enter a number." };
      return { ok: true, value: n };
    }
    case "text":
      return { ok: true, value: raw };
    case "list":
    case "object": {
      try {
        const value: unknown = JSON.parse(text);
        const isList = Array.isArray(value);
        if (type === "list" ? !isList : isList || value === null || typeof value !== "object")
          return { ok: false, error: type === "list" ? "Enter a list, like [1, 2]." : 'Enter an object, like {"walker": 3}.' };
        return { ok: true, value };
      } catch {
        return { ok: false, error: "That isn't valid JSON." };
      }
    }
  }
}
