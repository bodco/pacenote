import { describe, expect, it } from "vitest";
import { feedJson, installerUrl } from "../scripts/feed.mjs";
import { googleEnv, parseEnv, signingEnv } from "../scripts/build-line.mjs";
import { tauriOverlay } from "../scripts/line-config.mjs";

const line = { productName: "Pacenote Dev", signingKeyVar: "TAURI_SIGNING_PRIVATE_KEY_DEV", updates: "https://pacenote-volya-api.bodco.pm/updates/win/latest.json" };

describe("updates", () => {
  it("puts the installer next to the feed", () => {
    expect(installerUrl(line.updates, "Pacenote Dev_0.2.0_x64-setup.exe")).toBe(
      "https://pacenote-volya-api.bodco.pm/updates/win/Pacenote%20Dev_0.2.0_x64-setup.exe");
  });

  it("writes the Tauri static feed and refuses an unsigned installer", () => {
    const f = feedJson({ version: "0.2.0", notes: "", pubDate: "2026-12-16T00:00:00Z", updates: line.updates, file: "a.exe", signature: "sig\n" });
    expect(f.platforms["windows-x86_64"]).toEqual({ signature: "sig", url: "https://pacenote-volya-api.bodco.pm/updates/win/a.exe" });
    expect(() => feedJson({ version: "0.2.0", notes: "", pubDate: "", updates: line.updates, file: "a.exe", signature: " " })).toThrow(/signature/);
    expect(() => feedJson({ version: "v2", notes: "", pubDate: "", updates: line.updates, file: "a.exe", signature: "s" })).toThrow(/version/);
  });

  it("turns the updater on only for a line with a public key", () => {
    expect(tauriOverlay({ line }).plugins).toBeUndefined();
    expect(tauriOverlay({ line }).bundle.createUpdaterArtifacts).toBe(false);
    const on = tauriOverlay({ line: { ...line, updaterPubkey: "PUB" } });
    expect(on.plugins?.updater).toEqual({ pubkey: "PUB", endpoints: [line.updates], windows: { installMode: "passive" } });
    expect(on.bundle.createUpdaterArtifacts).toBe(true);
  });

  it("takes the signing key by its name only, and says which name is missing", () => {
    const s = parseEnv('# c\nexport A=1\nTAURI_SIGNING_PRIVATE_KEY_DEV="k1"\nTAURI_SIGNING_PRIVATE_KEY_DEV_PASSWORD=p\n');
    expect(signingEnv(line, s)).toEqual({});
    expect(signingEnv({ ...line, updaterPubkey: "PUB" }, s)).toEqual({ TAURI_SIGNING_PRIVATE_KEY: "k1", TAURI_SIGNING_PRIVATE_KEY_PASSWORD: "p" });
    expect(() => signingEnv({ ...line, updaterPubkey: "PUB" }, { A: "1" })).toThrow("TAURI_SIGNING_PRIVATE_KEY_DEV is not in the secrets file");
  });
});

describe("the Google client of the build", () => {
  it("passes both names or none", () => {
    expect(googleEnv({ PACENOTE_GOOGLE_CLIENT_ID: "id", PACENOTE_GOOGLE_CLIENT_SECRET: "s", OTHER: "x" })).toEqual({ PACENOTE_GOOGLE_CLIENT_ID: "id", PACENOTE_GOOGLE_CLIENT_SECRET: "s" });
    expect(googleEnv({ PACENOTE_GOOGLE_CLIENT_ID: "id" })).toEqual({});
    expect(googleEnv({})).toEqual({});
  });
});
