// Vite: the pages of the Tauri shell. Vitest: line config tests (node) and screen tests (jsdom).
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vitest/config";

const MAC_I18N = "virtual:pn-mac-i18n";

/** H12: the Mac's strings (`app/Resources/i18n/*.json`) the window reuses under their own keys. Only the keys listed in
 *  `src/i18n/shared.json` go into the bundle (the Mac tables are about 1 MB); a key the Mac files lack fails the build. */
export function macI18n(): Plugin {
  const at = (p: string) => fileURLToPath(new URL(p, import.meta.url));
  return {
    name: "pn-mac-i18n",
    resolveId: (id) => (id === MAC_I18N ? "\0" + MAC_I18N : null),
    load(id) {
      if (id !== "\0" + MAC_I18N) return null;
      const keys: string[] = JSON.parse(readFileSync(at("./src/i18n/shared.json"), "utf8"));
      const pick = (lang: string) => {
        const file = at(`../../app/Resources/i18n/${lang}.json`);
        this.addWatchFile(file);
        const all: Record<string, string> = JSON.parse(readFileSync(file, "utf8"));
        const missing = keys.filter((k) => typeof all[k] !== "string");
        if (missing.length) throw new Error(`app/Resources/i18n/${lang}.json lacks ${missing.join(", ")}`);
        return Object.fromEntries(keys.map((k) => [k, all[k]]));
      };
      return `export default ${JSON.stringify({ en: pick("en"), uk: pick("uk") })};`;
    },
  };
}

export default defineConfig({
  plugins: [react(), macI18n()],
  clearScreen: false,
  server: { host: "127.0.0.1", port: 5183, strictPort: true },
  // Two pages: the main window and the call strip (strip.html, B8).
  build: { outDir: "dist", target: "es2022", rollupOptions: { input: { main: "index.html", strip: "strip.html" } } },
  test: { include: ["tests/**/*.test.ts", "tests/**/*.test.tsx"], environment: "node", testTimeout: 30_000, setupFiles: ["tests/rtl-setup.ts"] },
});
