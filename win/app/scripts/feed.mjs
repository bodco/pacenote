// W4 step 8: the update feed of a Windows line (Tauri updater's static JSON). `node scripts/feed.mjs <prod|dev>` after
// a signed build writes src-tauri/target/release/bundle/nsis/latest.json next to the installer and its .sig. Publishing
// the two files at the line's `updates` address is the owner's step, never this script's.
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { APP, appVersion, loadLine, testOverride } from "./line-config.mjs";

/// The installer's address: the folder of the feed address plus the installer's name.
export function installerUrl(updates, file) {
  const u = new URL(updates);
  u.pathname = u.pathname.replace(/[^/]*$/, "") + encodeURIComponent(file);
  return u.toString();
}

export function feedJson({ version, notes, pubDate, updates, file, signature }) {
  if (!/^\d+\.\d+\.\d+/.test(version)) throw new Error(`bad version ${version}`);
  if (!signature || !signature.trim()) throw new Error("the installer has no signature (.sig): build with the line's signing key");
  return {
    version,
    notes: notes || "",
    pub_date: pubDate,
    platforms: { "windows-x86_64": { signature: signature.trim(), url: installerUrl(updates, file) } },
  };
}

/// The installer of this version in the NSIS bundle folder, and its signature.
export function findInstaller(dir, productName, version) {
  const exe = readdirSync(dir).find((f) => f.startsWith(`${productName}_${version}_`) && f.endsWith("-setup.exe"));
  if (!exe) throw new Error(`no ${productName} ${version} installer in ${dir}`);
  return { file: exe, signature: readFileSync(join(dir, exe + ".sig"), "utf8") };
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const { line } = testOverride(loadLine(process.argv[2] || ""));
  const version = line.testVersion || appVersion(); // PB-290: the installer's version, same source as line-config
  const dir = join(APP, "src-tauri", "target", "release", "bundle", "nsis");
  const { file, signature } = findInstaller(dir, line.productName, version);
  const feed = feedJson({ version, notes: process.argv[3] || "", pubDate: new Date().toISOString(), updates: line.updates, file, signature });
  writeFileSync(join(dir, "latest.json"), JSON.stringify(feed, null, 2) + "\n");
  console.log(`latest.json for ${line.productName} ${version}: ${feed.platforms["windows-x86_64"].url}`);
}
