import { describe, expect, it } from "vitest";
// @ts-ignore: plain ESM build script
import { audiocapExe, cargoTarget, coreFiles, CORE_FILES } from "../scripts/stage-core.mjs";
// @ts-ignore: plain ESM build script
import { loadLine, tauriOverlay } from "../scripts/line-config.mjs";

describe("the core the installer carries", () => {
  const tracked = [
    "recorder/src/transcriber.py",
    "recorder/src/audiocap.swift",
    "recorder/src/Info.plist",
    "recorder/README.md",
    "spikes/m0/livetips_m0/engine.py",
    "spikes/m0/livetips_m0/tests/test_engine.py",
    "spikes/m0/test_live.py",
    "rules/base.yaml",
    "rules/generated/app.json",
    "tools/bundle.py",
    ...CORE_FILES,
  ];

  it("keeps the core and its rules in the repo layout, without Mac-only files, tests or generated rules", () => {
    const files = coreFiles(tracked);
    expect(files).toContain("recorder/src/transcriber.py");
    expect(files).toContain("spikes/m0/livetips_m0/engine.py");
    expect(files).toContain("rules/base.yaml");
    for (const f of CORE_FILES) expect(files).toContain(f);
    for (const f of ["recorder/src/audiocap.swift", "recorder/src/Info.plist", "spikes/m0/livetips_m0/tests/test_engine.py",
      "rules/generated/app.json", "tools/bundle.py", "recorder/README.md"]) expect(files).not.toContain(f);
  });

  it("is bundled as a resource in both lines", () => {
    for (const id of ["prod", "dev"]) expect(tauriOverlay(loadLine(id)).bundle.resources).toEqual(["core/"]);
  });

  it("finds the helpers' builds where cargo puts them (CARGO_TARGET_DIR on another drive)", () => {
    expect(cargoTarget("C:/repo/win/media", {})).toMatch(/media[\\/]target$/);
    expect(cargoTarget("C:/repo/win/media", { CARGO_TARGET_DIR: "D:/pn-target" })).toMatch(/^D:[\\/]pn-target$/);
  });
});

describe("audiocap.exe for the installer", () => {
  it("is taken from CARGO_TARGET_DIR when the build sets one, else from the crate's target folder", () => {
    const crate = "C:\\repo\\win\\audiocap";
    expect(audiocapExe(crate, {})).toBe("C:\\repo\\win\\audiocap\\target\\release\\audiocap.exe");
    expect(audiocapExe(crate, { CARGO_TARGET_DIR: "D:\\pn-target" })).toBe("D:\\pn-target\\release\\audiocap.exe");
  });
});
