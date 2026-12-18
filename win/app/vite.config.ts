// Vite: the pages of the Tauri shell. Vitest: line config tests (node) and screen tests (jsdom).
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  clearScreen: false,
  server: { host: "127.0.0.1", port: 5183, strictPort: true },
  // Two pages: the main window and the call strip (strip.html, B8).
  build: { outDir: "dist", target: "es2022", rollupOptions: { input: { main: "index.html", strip: "strip.html" } } },
  test: { include: ["tests/**/*.test.ts", "tests/**/*.test.tsx"], environment: "node", testTimeout: 30_000 },
});
