import { describe, expect, it } from "vitest";
import { feedJson, installerUrl } from "../scripts/feed.mjs";
import { googleEnv, outlookEnv, parseEnv, signingEnv } from "../scripts/build-line.mjs";
import { loadLine, tauriOverlay, testOverride } from "../scripts/line-config.mjs";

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

  it("both lines ship with an update key and an https feed", () => {
    for (const id of ["prod", "dev"]) {
      const l = loadLine(id).line;
      expect(l.updaterPubkey).toMatch(/^[A-Za-z0-9+/=]{100,}$/);
      expect(l.updates).toMatch(/^https:\/\/[^/]+\/.*latest\.json$/);
      expect(tauriOverlay(loadLine(id)).plugins?.updater?.dangerousInsecureTransportProtocol).toBeUndefined();
    }
  });

  it("a local update test changes only the feed and the version, and only when asked", () => {
    const loaded = { line: { ...line, updaterPubkey: "PUB" } };
    expect(testOverride(loaded, {}).line).toEqual(loaded.line);
    const t = testOverride(loaded, { PN_TEST_FEED: "http://127.0.0.1:8765/latest.json", PN_TEST_VERSION: "0.1.1" });
    const o = tauriOverlay(t);
    expect(o.plugins?.updater?.endpoints).toEqual(["http://127.0.0.1:8765/latest.json"]);
    expect(o.plugins?.updater?.dangerousInsecureTransportProtocol).toBe(true);
    expect((o as { version?: string }).version).toBe("0.1.1");
  });
});

describe("publishing a Windows build", async () => {
  const { checkFeed, withWin } = await import("../scripts/publish-win.mjs");
  const feed = (url: string) => ({ version: "0.2.0", platforms: { "windows-x86_64": { signature: "s", url } } });
  const file = "Pacenote Dev_0.2.0_x64-setup.exe";

  it("publishes only a signed https feed that names its own installer", () => {
    expect(checkFeed(feed("https://pacenote-volya-api.bodco.pm/updates/win/Pacenote%20Dev_0.2.0_x64-setup.exe"), line.updates, file))
      .toBe("https://pacenote-volya-api.bodco.pm/updates/win/Pacenote%20Dev_0.2.0_x64-setup.exe");
    expect(() => checkFeed(feed("https://elsewhere/x.exe"), line.updates, file)).toThrow(/points at/);
    expect(() => checkFeed({ platforms: {} }, line.updates, file)).toThrow(/signed/);
    expect(() => checkFeed(feed("http://127.0.0.1:8765/Pacenote%20Dev_0.2.0_x64-setup.exe"), "http://127.0.0.1:8765/latest.json", file)).toThrow(/test build/);
  });

  it("puts the Windows build next to the line's Mac build", () => {
    const dev = loadLine("dev").line.variant;
    const b = { standard: { version: "0.28.0" }, [dev]: { version: "0.27.2", url: "u", bytes: 1 } };
    const w = { version: "0.2.0", url: "x", bytes: 2 };
    expect(withWin(b, dev, w)).toEqual({ ...b, [dev]: { ...b[dev], win: w } });
    expect(withWin(b, loadLine("prod").line.variant, w).standard).toEqual({ version: "0.28.0", win: w });
    expect(() => withWin(b, "qa", w)).toThrow(/no build qa/);
  });
});

describe("the Google client of the build", () => {
  it("passes both names or none", () => {
    expect(googleEnv({ PACENOTE_GOOGLE_CLIENT_ID: "id", PACENOTE_GOOGLE_CLIENT_SECRET: "s", OTHER: "x" })).toEqual({ PACENOTE_GOOGLE_CLIENT_ID: "id", PACENOTE_GOOGLE_CLIENT_SECRET: "s" });
    expect(googleEnv({ PACENOTE_GOOGLE_CLIENT_ID: "id" })).toEqual({});
    expect(googleEnv({})).toEqual({});
  });
});

describe("the Outlook client id of the build (PB-456)", () => {
  it("passes the id alone, trimmed, or nothing", () => {
    expect(outlookEnv({ PACENOTE_MS_CLIENT_ID: " 0000-id ", PACENOTE_GOOGLE_CLIENT_SECRET: "s" })).toEqual({ PACENOTE_MS_CLIENT_ID: "0000-id" });
    expect(outlookEnv({ PACENOTE_MS_CLIENT_ID: "  " })).toEqual({});
    expect(outlookEnv({})).toEqual({});
  });
});
