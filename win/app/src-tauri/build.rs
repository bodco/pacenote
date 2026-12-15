// The line values (win/lines/<id>.json + app/variants) are written by `node scripts/line-config.mjs <line>` and baked in.
fn main() {
    println!("cargo:rerun-if-changed=line.gen.json");
    if !std::path::Path::new("line.gen.json").exists() {
        panic!("line.gen.json is missing: run `node scripts/line-config.mjs dev` (or prod) in win/app first");
    }
    tauri_build::build()
}
