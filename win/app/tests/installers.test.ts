// PB-290 (W6-A): the Prod and Dev installers come from one version source and carry no secret.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { REPO, appVersion, installerHooks, loadLine, readJson, shellValues, tauriOverlay, writeLine } from "../scripts/line-config.mjs";

// Named, not indexed: tsconfig has noUncheckedIndexedAccess, so lines[0] would be possibly undefined.
const prod = loadLine("prod");
const dev = loadLine("dev");
const lines = [prod, dev];

describe("installer version", () => {
  it("comes from the latest released heading of CHANGELOG.md, the version the Mac ships", () => {
    const head = /^## (\d+\.\d+\.\d+) \(/m.exec(readFileSync(join(REPO, "CHANGELOG.md"), "utf8"));
    expect(head).not.toBeNull();
    expect(appVersion()).toBe(head![1]);
  });

  it("both lines get that version, and the base config no longer pins its own", () => {
    for (const l of lines) expect(tauriOverlay(l).version).toBe(appVersion());
    const base = readJson(join(REPO, "win", "app", "src-tauri", "tauri.conf.json"));
    expect(base.version).toBeUndefined();
  });

  it("a CHANGELOG without a release heading is refused", () => {
    expect(() => appVersion("## Unreleased\n- x\n")).toThrow();
  });

  // The merge with main (21.12) met this line: the staged VERSION takes the CHANGELOG version and pnmedia stays staged.
  it("the staged core's VERSION file uses the same source, next to the pnmedia stage", () => {
    const src = readFileSync(join(REPO, "win", "app", "scripts", "stage-core.mjs"), "utf8");
    expect(src).toContain("stageMedia(out, repo);");
    expect(src).toMatch(/const version = appVersion\(/);
    expect(src).not.toContain('package.json"), "utf8")).version');
    expect(src).not.toMatch(/^(<<<<<<<|=======|>>>>>>>)/m);
  });

  // The merge with main (21.12, round 7) left markers in CHANGELOG.md and docs/parity.md: both sides stay, one H8 row.
  it("CHANGELOG.md and docs/parity.md hold no merge markers, and H8 keeps main's status with the PB-290 note", () => {
    for (const f of ["CHANGELOG.md", join("docs", "parity.md")]) {
      expect(readFileSync(join(REPO, f), "utf8"), f).not.toMatch(/^(<<<<<<<|=======|>>>>>>>)/m);
    }
    const rows = readFileSync(join(REPO, "docs", "parity.md"), "utf8").split("\n").filter((r) => r.startsWith("| H8 |"));
    expect(rows).toHaveLength(1);
    expect(rows[0]).toContain("**Windows:");
    expect(rows[0]).toContain("PB-290");
  });
});

describe("written line files", () => {
  it("writeLine puts the line's own values and its hook on disk", () => {
    for (const l of lines) {
      const dir = mkdtempSync(join(tmpdir(), "pb290-"));
      writeLine(l.line.id, dir);
      const conf = JSON.parse(readFileSync(join(dir, "line.gen.conf.json"), "utf8"));
      const gen = JSON.parse(readFileSync(join(dir, "line.gen.json"), "utf8"));
      const hook = readFileSync(join(dir, "gen", "hooks.gen.nsh"), "utf8");
      expect(conf.identifier).toBe(l.line.identifier);
      expect(conf.productName).toBe(l.line.productName);
      expect(conf.version).toBe(appVersion());
      expect(gen.dataFolder).toBe(l.line.dataFolder);
      expect(hook).toContain(`$APPDATA\\${l.line.dataFolder}`);
      expect(JSON.stringify([conf, gen])).not.toMatch(/PRIVATE KEY|-----BEGIN/);
      // the hook path in the config (relative to src-tauri) is the file writeLine wrote
      expect(readFileSync(join(dir, conf.bundle.windows.nsis.installerHooks), "utf8")).toBe(hook);
    }
  });
});

describe("the uninstaller's Delete the application data box", () => {
  // Tauri's uninstaller removes only $APPDATA\<identifier> and $LOCALAPPDATA\<identifier> for that box
  // (installer.nsi, Section Uninstall); the user's data must never sit in a folder of that name.
  it("never removes the data folder or the calls folder of a line", () => {
    for (const l of lines) {
      expect(l.line.identifier.toLowerCase()).not.toBe(l.line.dataFolder.toLowerCase());
      expect(l.line.identifier.toLowerCase()).not.toBe(l.line.productName.toLowerCase());
    }
  });
});

describe("generated line configs", () => {
  it("name the identifier, product name, data folder and version of their own line", () => {
    for (const l of lines) {
      const o = tauriOverlay(l);
      const s = shellValues(l);
      expect(o.identifier).toBe(l.line.identifier);
      expect(o.productName).toBe(l.line.productName);
      expect(s.dataFolder).toBe(l.line.dataFolder);
      expect(o.version).toMatch(/^\d+\.\d+\.\d+$/);
      expect(o.bundle.windows.nsis.installMode).toBe("currentUser");
      expect(o.bundle.windows.nsis.installerHooks).toBe("gen/hooks.gen.nsh");
      expect(o.bundle.shortDescription).toContain("preview");
    }
  });

  it("hold no secret value: key variables are names, the updater key is the public half", () => {
    for (const l of lines) {
      const all = { ...l.line, ...shellValues(l), ...tauriOverlay(l).bundle };
      for (const [k, v] of Object.entries(all)) {
        if (typeof v !== "string" || k === "updaterPubkey") continue;
        expect(v, k).not.toMatch(/-----BEGIN|PRIVATE KEY/);
        expect(v, k).not.toMatch(/^[A-Za-z0-9+/=_-]{40,}$/);
      }
      expect(l.line.signingKeyVar).toMatch(/^[A-Z][A-Z0-9_]+$/);
    }
  });
});

describe("uninstaller hook", () => {
  it("says where the data stays, per line, and never deletes it", () => {
    for (const l of lines) {
      const text = installerHooks(l);
      expect(text).toContain("NSIS_HOOK_POSTUNINSTALL");
      expect(text).toContain(`$APPDATA\\${l.line.dataFolder}`);
      expect(text).toContain(`$DOCUMENTS\\${l.line.productName}`);
      expect(text).toContain(`entry ${l.line.credentialTarget}/claude_api`); // the name secret.rs writes
      expect(text).not.toMatch(/^\s*(RMDir|Delete|RegDelete)\b/im);
      expect(text).not.toContain("\u2014");
      expect(text).not.toContain("{{");
    }
  });

  it("is silent for an update, a passive and a silent uninstall", () => {
    const text = installerHooks(prod);
    expect(text).toContain("${If} $UpdateMode <> 1");
    expect(text).toContain("${AndIf} $PassiveMode <> 1");
    expect(text).toContain("/SD IDOK");
  });

  it("reads right when a manual upgrade runs the old uninstaller (no /UPDATE)", () => {
    const text = installerHooks(prod);
    expect(text).toContain("program files were removed");
    expect(text).toContain("If you are installing a newer Pacenote, it uses this data again.");
    expect(text).not.toMatch(/Pacenote was removed/);
  });
});
