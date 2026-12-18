// 18.12 (owner): publishes a signed Windows build of a line next to its Mac download.
//   node scripts/publish-win.mjs <prod|dev>         prints what it would do (default)
//   node scripts/publish-win.mjs <prod|dev> --go    does it
// Prod: the installer and latest.json go to the site source (public/pacenote/win/, served as
// https://pacenote.bodco.pm/win/), and pacenote-builds.json gets standard.win. The site is built and published
// separately, with the release (pacenote-ship). Dev: both files go to the Dev server's /opt/pacenote/updates/win/
// (the line's `updates` address), the same folder Caddy serves the Mac Dev DMG from, and
// pacenote-builds.json gets the Dev build's win. Run it after `npm run build:<line>` and `node scripts/feed.mjs <line>`.
import { execFileSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { parseEnv } from "./build-line.mjs";
import { APP, loadLine } from "./line-config.mjs";

// The site's page sources (the site project of CLAUDE.md, "Where things are"): PN_SITE_SOURCE names the folder.
export const SITE = process.env.PN_SITE_SOURCE || "";
// pacenote-builds.json names a build by its variant (app/variants), the Prod variant "pacenote" as "standard"
const buildKey = (variant) => (variant === "pacenote" ? "standard" : variant);

/// The feed must name an installer in the feed's own folder, of the version it says, signed.
export function checkFeed(feed, updates, file) {
  const p = feed?.platforms?.["windows-x86_64"];
  if (!p?.signature) throw new Error("latest.json has no signed windows-x86_64 entry");
  const dir = updates.replace(/[^/]*$/, "");
  if (p.url !== dir + encodeURIComponent(file)) throw new Error(`latest.json points at ${p.url}, not ${dir}${encodeURIComponent(file)}`);
  if (!updates.startsWith("https://")) throw new Error(`the feed ${updates} is not https: a test build, never published`);
  return p.url;
}

/// pacenote-builds.json with this line's Windows build set; the rest stays as it was.
export function withWin(builds, variant, win) {
  const key = buildKey(variant);
  if (!builds[key]) throw new Error(`no build ${key} in pacenote-builds.json`);
  return { ...builds, [key]: { ...builds[key], win } };
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const id = process.argv[2] || "";
  const go = process.argv.includes("--go");
  const { line } = loadLine(id);
  const dir = join(APP, "src-tauri", "target", "release", "bundle", "nsis");
  const feed = JSON.parse(readFileSync(join(dir, "latest.json"), "utf8"));
  const file = `${line.productName}_${feed.version}_x64-setup.exe`;
  const exe = join(dir, file);
  if (!existsSync(exe)) throw new Error(`no ${file} in ${dir}`);
  const url = checkFeed(feed, line.updates, file);
  if (!SITE) throw new Error("PN_SITE_SOURCE is not set: the folder of the site's page sources");
  const buildsFile = join(SITE, "src", "data", "pacenote-builds.json");
  const builds = withWin(JSON.parse(readFileSync(buildsFile, "utf8")), line.variant, { version: feed.version, url, bytes: statSync(exe).size });
  if (id === "prod") {
    const out = join(SITE, "public", "pacenote", "win");
    console.log(`${go ? "" : "would "}copy ${file} and latest.json to ${out}`);
    if (go) { mkdirSync(out, { recursive: true }); copyFileSync(exe, join(out, file)); copyFileSync(join(dir, "latest.json"), join(out, "latest.json")); }
  } else {
    const env = parseEnv(readFileSync(join(homedir(), "work", "Secrets", "pacenote.env"), "utf8"));
    const host = `${env.PN_SERVER_USER || "deploy"}@${env.PN_SERVER_HOST}`;
    const key = (env.PN_SSH_KEY || join(homedir(), "work", "Secrets", "pacenote-hetzner")).replace(/^~/, homedir());
    const ssh = ["-i", key, "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15"];
    console.log(`${go ? "" : "would "}upload ${file} and latest.json to the Dev server's /opt/pacenote/updates/win/`);
    if (go) {
      execFileSync("ssh", [...ssh, host, "mkdir -p /opt/pacenote/updates/win"], { stdio: "inherit" });
      execFileSync("scp", [...ssh, exe, join(dir, "latest.json"), `${host}:/opt/pacenote/updates/win/`], { stdio: "inherit" });
    }
  }
  console.log(`${go ? "" : "would "}set ${buildKey(line.variant)}.win in pacenote-builds.json: ${feed.version}, ${url}`);
  if (go) writeFileSync(buildsFile, JSON.stringify(builds, null, 2) + "\n");
  if (!go) console.log("nothing done: add --go to publish");
}
