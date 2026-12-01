import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

// Unit tests: plain Node, components rendered with react-dom/server (no jsdom).
export default defineConfig({
  resolve: { alias: { "@": fileURLToPath(new URL(".", import.meta.url)) } },
  test: { include: ["tests/**/*.test.{ts,tsx}"], environment: "node" },
});
