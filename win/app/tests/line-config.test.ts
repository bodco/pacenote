// W4: the two Windows lines install side by side and take their shared values from app/variants.
import { describe, expect, it } from "vitest";
import { join } from "node:path";
import { REPO, loadLine, readJson, shellValues, tauriOverlay } from "../scripts/line-config.mjs";

const prod = loadLine("prod");
const dev = loadLine("dev");

describe("Windows lines", () => {
  it("never share an identifier, a data folder, a name, a credential target, an update feed or a signing key", () => {
    for (const k of ["identifier", "dataFolder", "productName", "credentialTarget", "updates", "signingKeyVar"]) {
      expect(prod.line[k], k).not.toBe(dev.line[k]);
    }
  });

  it("Prod is the pacenote variant with the Mac Prod bundle id, Dev is the volya variant", () => {
    expect(prod.variant.id).toBe("pacenote");
    expect(prod.line.identifier).toBe(prod.variant.bundleID);
    expect(dev.variant.id).toBe("volya");
  });

  it("Dev takes the Mac Dev bundle id as soon as the variant has its own (PB-278)", () => {
    const own = dev.variant.bundleID !== prod.variant.bundleID;
    expect(dev.line.identifier).toBe(own ? dev.variant.bundleID : "io.github.bodco.pacenote.dev");
  });

  it("the entitlement keys are the variant's own, never shared between the lines", () => {
    expect(shellValues(prod).entitlementKeys).toEqual(prod.variant.entitlementKeys);
    expect(shellValues(dev).entitlementKeys).toEqual(dev.variant.entitlementKeys);
    expect(Object.keys(shellValues(dev).entitlementKeys)).not.toEqual(Object.keys(shellValues(prod).entitlementKeys));
  });

  it("Dev opens in Daybook and Prod in Broadsheet, as the Mac's variants say (PB-449)", () => {
    expect(shellValues(dev).defaultStyle).toBe("daybook");
    expect(shellValues(prod).defaultStyle).toBe("broadsheet");
  });

  it("server addresses come from the variant, not from win/", () => {
    expect(shellValues(prod).badge).toBe("");
    expect(shellValues(dev).badge).toBe("Dev");
    expect(shellValues(prod).api).toBe(prod.variant.urls.api);
    expect(shellValues(dev).api).toBe(dev.variant.urls.api);
    expect(shellValues(dev).api).not.toBe(shellValues(prod).api);
    expect(shellValues(prod).telemetry).toBe(prod.variant.urls.telemetry ?? "");
    expect(shellValues(dev).telemetry).toBe(dev.variant.urls.telemetry ?? "");
  });

  it("the data folder is the last part of the Mac support folder name, never a path", () => {
    expect(prod.line.dataFolder).toBe("LiveTips");
    expect(dev.line.dataFolder).toBe("LiveTips-dev");
    for (const l of [prod, dev]) expect(l.line.dataFolder).not.toMatch(/[\\/:]/);
  });

  it("secrets are variable names only", () => {
    for (const l of [prod, dev]) expect(l.line.signingKeyVar).toMatch(/^[A-Z][A-Z0-9_]+$/);
  });

  it("the Tauri overlay installs per user and titles the window with the line name", () => {
    const o = tauriOverlay(dev);
    expect(o.identifier).toBe(dev.line.identifier);
    expect(o.bundle.windows.nsis.installMode).toBe("currentUser");
    expect(o.app.windows[0]?.title).toBe("Pacenote Dev");
  });

  it("the base tauri.conf.json is Prod, so a build without a line is never Dev by accident", () => {
    const base = readJson(join(REPO, "win", "app", "src-tauri", "tauri.conf.json"));
    expect(base.identifier).toBe(prod.line.identifier);
  });

  it("unknown or odd line ids are refused", () => {
    expect(() => loadLine("../x")).toThrow();
    expect(() => loadLine("staging")).toThrow();
  });
});
