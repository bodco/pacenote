// The line values (win/lines/<id>.json + app/variants) are written by `node scripts/line-config.mjs <line>` and baked in.
fn main() {
    println!("cargo:rerun-if-changed=line.gen.json");
    // D7: the Google Desktop OAuth client (gcal.rs) comes from the build machine's environment, never git
    println!("cargo:rerun-if-env-changed=PACENOTE_GOOGLE_CLIENT_ID");
    println!("cargo:rerun-if-env-changed=PACENOTE_GOOGLE_CLIENT_SECRET");
    // PB-456: the Outlook calendar's public client id (mscal.rs, rules/microsoft.yaml); without it no Outlook
    println!("cargo:rerun-if-env-changed=PACENOTE_MS_CLIENT_ID");
    if !std::path::Path::new("line.gen.json").exists() {
        panic!("line.gen.json is missing: run `node scripts/line-config.mjs dev` (or prod) in win/app first");
    }
    tauri_build::build()
}
