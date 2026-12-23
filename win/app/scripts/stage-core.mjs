// W4 step 2b: the core the installer carries (the counterpart of the core/engine copy in app/buildtools/bundle.sh).
// `stageCore()` copies the tracked files the core runs from into src-tauri/core/ (gitignored), in the repo's own
// layout, so the core's relative paths work the same installed and in the repo; tauri.conf's overlay bundles it as a
// resource. The Python packages are not here: the shell installs them from core/core.lock on first start.
import { execFileSync } from "node:child_process";
import { copyFileSync, mkdirSync, rmSync, writeFileSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
// A cycle (line-config imports this file too); appVersion is only called inside stageCore, after both have loaded.
import { appVersion } from "./line-config.mjs";

const APP = join(dirname(fileURLToPath(import.meta.url)), "..");
const REPO = join(APP, "..", "..");

// Folders (tracked files under them) and single files, as on the Mac: rules/generated is rebuilt, not shipped.
export const CORE_DIRS = ["recorder/src", "spikes/m0/livetips_m0", "rules"];
// W8: the skill's preparation rules (localprep.skill_rules, talk_rules) that the Claude API preparation reads.
export const CORE_FILES = ["recorder/config.json", "notion-mirror/mirror.py", "notion-mirror/mirror.config.example.json", "recorder/bin/read_delta.py", "recorder/bin/lt", "docs/en/live-tips.md", "docs/uk/live-tips.md",
  "skill/references/sweep.md", "skill/references/speech.md", "skill/references/talk.md"];
export const SKIP = [/\.swift$/, /(^|\/)Info\.plist$/, /^rules\/generated\//, /(^|\/)tests?\//, /(^|\/)test_[^/]*\.py$/];

export function coreFiles(tracked) {
  const inDirs = tracked.filter((f) => CORE_DIRS.some((d) => f.startsWith(d + "/")));
  return [...inDirs, ...CORE_FILES.filter((f) => tracked.includes(f))].filter((f) => !SKIP.some((r) => r.test(f))).sort();
}

export function stageCore(out = join(APP, "src-tauri", "core"), repo = REPO) {
  const tracked = execFileSync("git", ["ls-files", "-z", "--", ...CORE_DIRS, ...CORE_FILES], { cwd: repo, encoding: "utf8" })
    .split("\0").filter(Boolean);
  const files = coreFiles(tracked);
  for (const f of CORE_FILES) if (!files.includes(f)) throw new Error(`core file missing from git: ${f}`);
  rmSync(out, { recursive: true, force: true });
  for (const f of files) {
    mkdirSync(dirname(join(out, f)), { recursive: true });
    copyFileSync(join(repo, f), join(out, f));
  }
  for (const f of ["core.lock", "agent.lock", "python.json", "voices.json", "localai.json", "ytdlp.json"]) copyFileSync(join(repo, "win", "component", f), join(out, f));
  stageAudiocap(out, repo);
  stageMedia(out, repo);
  const version = appVersion(readFileSync(join(repo, "CHANGELOG.md"), "utf8")); // PB-290: the installer's version
  const commit = execFileSync("git", ["rev-parse", "--short", "HEAD"], { cwd: repo, encoding: "utf8" }).trim();
  writeFileSync(join(out, "VERSION"), `${version}-${commit}\n`);
  return files.length;
}

// W4 step 4: recorder/bin/audiocap.exe, the Windows build of recorder/src/audiocap.swift (win/audiocap, Rust). The
// recorder runs it from <data>/bin like the Mac app's bin/audiocap; the shell copies it there with the recorder files.
export function stageAudiocap(out, repo = REPO) {
  const crate = join(repo, "win", "audiocap");
  execFileSync("cargo", ["build", "--release", "--locked", "--manifest-path", join(crate, "Cargo.toml")], { cwd: crate, stdio: "inherit" });
  const dst = join(out, "recorder", "bin", "audiocap.exe");
  mkdirSync(dirname(dst), { recursive: true });
  copyFileSync(audiocapExe(crate), dst);
}

// W14: recorder/bin/pnmedia.exe, the call recording helper (win/media: screen or window, mixed sound, MP4, and the
// PowerPoint follow). The shell copies it to <data>/bin with the recorder files and runs it from there.
export function stageMedia(out, repo = REPO) {
  const crate = join(repo, "win", "media");
  execFileSync("cargo", ["build", "--release", "--locked", "--manifest-path", join(crate, "Cargo.toml")], { cwd: crate, stdio: "inherit" });
  const dst = join(out, "recorder", "bin", "pnmedia.exe");
  mkdirSync(dirname(dst), { recursive: true });
  copyFileSync(join(cargoTarget(crate), "release", "pnmedia.exe"), dst);
}

/// Where cargo puts a crate's build: the crate's own target folder, or CARGO_TARGET_DIR when the build sets one (a
/// build with its target on another disk, as on the owner's PC where C: is full).
export function cargoTarget(crate, env = process.env) {
  return env.CARGO_TARGET_DIR ? resolve(crate, env.CARGO_TARGET_DIR) : join(crate, "target");
}

/// Where cargo put audiocap.exe.
export function audiocapExe(crate, env = process.env) {
  return join(cargoTarget(crate, env), "release", "audiocap.exe");
}

// W4 step 6: the Mac's tips window (app/Resources/tips) and its fonts, as the shell's page assets public/tips and
// public/Fonts (gitignored; Vite copies public/ into dist). One source for both platforms: never edit the copies.
export const TIPS_DIRS = ["app/Resources/tips", "app/Resources/Fonts"];

export function stageTips(pub = join(APP, "public"), repo = REPO) {
  const tracked = execFileSync("git", ["ls-files", "-z", "--", ...TIPS_DIRS], { cwd: repo, encoding: "utf8" }).split("\0").filter(Boolean);
  for (const d of ["tips", "Fonts"]) rmSync(join(pub, d), { recursive: true, force: true });
  for (const f of tracked) {
    const rel = f.replace(/^app\/Resources\//, "");
    mkdirSync(dirname(join(pub, rel)), { recursive: true });
    copyFileSync(join(repo, f), join(pub, rel));
  }
  if (!tracked.some((f) => f.endsWith("tips/index.html"))) throw new Error("app/Resources/tips/index.html missing from git");
  return tracked.length;
}
