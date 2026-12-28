// W4 step 8: `node scripts/build-line.mjs <prod|dev>` = line-config + tauri build, signed when the line updates itself.
// The private key is read by name (win/lines signingKeyVar) from the owner's secrets file at run time and given to
// the build's environment only (TAURI_SIGNING_PRIVATE_KEY); it is never printed or written anywhere.
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { APP, loadLine, writeLine } from "./line-config.mjs";
import { stageCore, stageTips } from "./stage-core.mjs";

/// KEY=value lines (no export, no expansion); a value may be quoted. Comments and blank lines are skipped.
export function parseEnv(text) {
  const out = {};
  for (const raw of text.split(/\r?\n/)) {
    const m = /^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/.exec(raw);
    if (!m || raw.trim().startsWith("#")) continue;
    let v = m[2].trim();
    if ((v.startsWith('"') && v.endsWith('"')) || (v.startsWith("'") && v.endsWith("'"))) v = v.slice(1, -1);
    out[m[1]] = v;
  }
  return out;
}

/// The signing environment of a line: {} when it does not update itself; an error naming the variable when the key
/// is missing.
export function signingEnv(line, secrets) {
  if (!line.updaterPubkey) return {};
  const key = secrets[line.signingKeyVar];
  if (!key) throw new Error(`${line.signingKeyVar} is not in the secrets file: the ${line.productName} updates cannot be signed`);
  const env = { TAURI_SIGNING_PRIVATE_KEY: key };
  const pw = secrets[line.signingKeyVar + "_PASSWORD"];
  if (pw) env.TAURI_SIGNING_PRIVATE_KEY_PASSWORD = pw;
  return env;
}

/// D7: the Google Desktop OAuth client (gcal.rs bakes it in at compile time, like the Mac's google_oauth.json). Both
/// names or nothing: without them the build has no Google sign-in, which is not an error.
export const GOOGLE_VARS = ["PACENOTE_GOOGLE_CLIENT_ID", "PACENOTE_GOOGLE_CLIENT_SECRET"];
export function googleEnv(secrets) {
  if (!GOOGLE_VARS.every((k) => secrets[k])) return {};
  return Object.fromEntries(GOOGLE_VARS.map((k) => [k, secrets[k]]));
}

/// PB-456: the Outlook calendar's public client id (mscal.rs, rules/microsoft.yaml). Not a secret, but kept with the
/// other build values; without it the build has no Outlook, which is not an error.
export const OUTLOOK_VAR = "PACENOTE_MS_CLIENT_ID";
export function outlookEnv(secrets) {
  const id = (secrets[OUTLOOK_VAR] || "").trim();
  return id ? { [OUTLOOK_VAR]: id } : {};
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const id = process.argv[2];
  const loaded = loadLine(id || "");
  writeLine(id);
  stageCore();
  stageTips();
  const file = process.env.PN_SECRETS || join(homedir(), "work", "Secrets", "secrets.env");
  const secrets = existsSync(file) ? parseEnv(readFileSync(file, "utf8")) : {};
  const google = googleEnv(secrets);
  const outlook = outlookEnv(secrets);
  const env = { ...process.env, ...signingEnv(loaded.line, secrets), ...google, ...outlook };
  console.log(google.PACENOTE_GOOGLE_CLIENT_ID ? "google: sign-in on" : "google: no OAuth client in the secrets file, Google sign-in is off in this build");
  console.log(outlook[OUTLOOK_VAR] ? "outlook: calendar on" : "outlook: no client id in the secrets file, Outlook is off in this build");
  execFileSync("npx", ["tauri", "build", "--config", "src-tauri/line.gen.conf.json"], { cwd: APP, env, stdio: "inherit", shell: true });
  console.log(loaded.line.updaterPubkey ? `signed build; next: node scripts/feed.mjs ${id}` : "unsigned build: this line has no updaterPubkey");
}
