// W4: one build line (win/lines/<id>.json) plus its Mac variant (app/variants/<variant>.json) -> the values a build
// needs. `node scripts/line-config.mjs <prod|dev>` writes two files next to tauri.conf.json:
//   line.gen.conf.json  merged by `tauri build --config` (identifier, product name, window title, installer)
//   line.gen.json       read by build.rs and baked into the shell (data folder, server, credential target)
// Every value that differs between the lines lives in win/lines or app/variants, nowhere else in win/app.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { stageCore, stageTips } from "./stage-core.mjs";

const here = dirname(fileURLToPath(import.meta.url));
export const APP = join(here, "..");
export const REPO = join(APP, "..", "..");

const REQUIRED = ["id", "variant", "identifier", "productName", "dataFolder", "credentialTarget", "updates", "signingKeyVar"];

// PB-290: one version for both installers: the latest released heading of CHANGELOG.md, the version the Mac ships.
export function appVersion(changelog = readFileSync(join(REPO, "CHANGELOG.md"), "utf8")) {
  const m = /^## (\d+\.\d+\.\d+) \(/m.exec(changelog);
  if (!m) throw new Error("CHANGELOG.md has no released version heading (## x.y.z (date))");
  return m[1];
}

// PB-290: the NSIS hook text of a line (the template in src-tauri/windows names the data the uninstaller keeps).
export function installerHooks({ line }, template = readFileSync(join(APP, "src-tauri", "windows", "hooks.template.nsh"), "utf8")) {
  return template
    .replaceAll("{{PRODUCT}}", line.productName)
    .replaceAll("{{DATA}}", line.dataFolder)
    .replaceAll("{{CRED}}", line.credentialTarget);
}

export function readJson(path) {
  return JSON.parse(readFileSync(path, "utf8"));
}

export function loadLine(id, repo = REPO) {
  if (!/^[a-z]+$/.test(id)) throw new Error(`line id must be lower-case letters: ${id}`);
  const line = readJson(join(repo, "win", "lines", `${id}.json`));
  for (const k of REQUIRED) {
    if (typeof line[k] !== "string" || line[k] === "") throw new Error(`win/lines/${id}.json: ${k} is missing`);
  }
  if (line.id !== id) throw new Error(`win/lines/${id}.json: id is ${line.id}`);
  const variant = readJson(join(repo, "app", "variants", `${line.variant}.json`));
  return { line, variant };
}

// The values baked into the shell. The secrets are names only (signingKeyVar is read by the release build at run time).
export function shellValues({ line, variant }) {
  return {
    line: line.id,
    variant: variant.id,
    identifier: line.identifier,
    productName: line.productName,
    dataFolder: line.dataFolder,
    credentialTarget: line.credentialTarget,
    api: variant.urls?.api ?? "",
    console: variant.urls?.console ?? "",
    // G7: the Worker the weekly schema 1 batch falls back to when the server is down (PB-23: empty = the server only)
    telemetry: variant.urls?.telemetry ?? "",
    updates: line.updates,
    support: variant.support ?? "",
    // W15 (E8, PB-278): the small label on Home (app/variants > badge, "Dev" for the Dev line, empty for Prod)
    badge: variant.badge ?? "",
    // W4 step 8: the updater's public key (win/lines/<id>.json "updaterPubkey"); empty: this build does not update itself
    updaterPubkey: line.updaterPubkey ?? "",
    // W12 (slice 5): the public keys the signed entitlements are checked with (kid -> raw Ed25519 key), the Mac's own
    entitlementKeys: variant.entitlementKeys ?? {},
    // PB-449: the style a fresh install opens in (app/variants > defaultStyle: Daybook for Dev, Broadsheet for Prod)
    defaultStyle: variant.defaultStyle ?? "broadsheet",
  };
}

export function tauriOverlay({ line }) {
  const updater = line.updaterPubkey
    ? { plugins: { updater: { pubkey: line.updaterPubkey, endpoints: [line.updates], windows: { installMode: "passive" },
        // a local test feed only (testOverride below); a shipped build always checks its https feed
        ...(line.testFeed ? { dangerousInsecureTransportProtocol: true } : {}) } } }
    : {};
  return {
    ...updater,
    // PB-290: the Mac's version from CHANGELOG.md; a local update test (PN_TEST_VERSION) gives another one
    version: line.testVersion || appVersion(),
    identifier: line.identifier,
    productName: line.productName,
    app: {
      windows: [{ label: "main", title: line.productName, width: 720, height: 520, minWidth: 480, minHeight: 360, visible: true }],
    },
    bundle: {
      shortDescription: `${line.productName} for Windows (preview)`,
      windows: { nsis: { installMode: "currentUser", installerHooks: "gen/hooks.gen.nsh" } },
      // W4 step 2b: the core staged by scripts/stage-core.mjs (Python packages are installed on first start)
      resources: ["core/"],
      // W4 step 8: the signed update artifacts (<installer>.exe.sig) only for a line with an updater key
      createUpdaterArtifacts: !!line.updaterPubkey,
    },
  };
}

/// An update test on this PC (never a release): PN_TEST_FEED points the build at a local feed, PN_TEST_VERSION gives
/// it another version, so one build can update to the next one end to end.
export function testOverride(loaded, env = process.env) {
  const line = { ...loaded.line };
  if (env.PN_TEST_FEED) Object.assign(line, { updates: env.PN_TEST_FEED, testFeed: true });
  if (env.PN_TEST_VERSION) line.testVersion = env.PN_TEST_VERSION;
  return { ...loaded, line };
}

export function writeLine(id, outDir = join(APP, "src-tauri")) {
  const loaded = testOverride(loadLine(id));
  writeFileSync(join(outDir, "line.gen.conf.json"), JSON.stringify(tauriOverlay(loaded), null, 2) + "\n");
  mkdirSync(join(outDir, "gen"), { recursive: true }); // gen/ is already ignored by git
  writeFileSync(join(outDir, "gen", "hooks.gen.nsh"), installerHooks(loaded));
  writeFileSync(join(outDir, "line.gen.json"), JSON.stringify(shellValues(loaded), null, 2) + "\n");
  return loaded;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const id = process.argv[2];
  if (!id) {
    console.error("usage: node scripts/line-config.mjs <prod|dev>");
    process.exit(2);
  }
  const { line } = writeLine(id);
  const n = stageCore();
  stageTips();
  console.log(`line ${line.id}: ${line.productName} (${line.identifier}), core: ${n} files`);
}
