//! W15 (parity H2, H3, B9, B13, H9): the person's settings. The schema is shared (`rules/settings.schema.json`) and the
//! core reads and writes the file (`livetips_m0.app_settings`, `<data>/settings.json`); the shell only runs it and does
//! the OS part of a change: the tips window's capture exclusion, start at login (the Run key). The call's shortcuts
//! are not here: hotkeys.rs keeps them in `state/shortcuts.json`.
//!
//! The core always writes every key with a valid value, so the shell reads the few values it needs straight from the
//! file; without a file they are the schema's defaults (checked against the schema in the tests below).

use serde_json::{json, Value};
use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};

pub fn read(data: &Path) -> Value {
    std::fs::read(data.join("settings.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or(Value::Null)
}

pub fn flag(st: &Value, key: &str, default: bool) -> bool {
    st.get(key).and_then(|v| v.as_bool()).unwrap_or(default)
}

pub fn tip_frequency(st: &Value) -> String {
    match st.get("tipFrequency").and_then(|v| v.as_str()) {
        Some(f @ ("fewer" | "normal" | "more" | "off")) => f.into(),
        _ => "normal".into(),
    }
}

/// `python -m livetips_m0.app_settings <op>`, a patch on stdin for `set`.
pub fn run(python: &Path, core: &Path, data: &Path, op: &str, patch: Option<&Value>) -> Result<Value, String> {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.app_settings", op]).current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env("PYTHONDONTWRITEBYTECODE", "1").env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").stdin(Stdio::piped());
    // PB-449: the line's default style (Daybook for Dev): a fresh file starts in it, an old Dev file moves to it once
    c.env("PN_DEFAULT_STYLE", crate::line::current().default_style);
    let mut child = c.spawn().map_err(|e| format!("app_settings: {e}"))?;
    let _ = crate::job::adopt(&child);
    if let Some(mut i) = child.stdin.take() {
        let body = patch.map(|p| p.to_string()).unwrap_or_default();
        i.write_all(body.as_bytes()).map_err(|e| e.to_string())?;
    }
    let o = child.wait_with_output().map_err(|e| e.to_string())?;
    crate::history::result(&String::from_utf8_lossy(&o.stdout), &String::from_utf8_lossy(&o.stderr))
}

/// The tips engine's part of the sidecar config merged in (CallEngine.startSidecar): the budget numbers go into the
/// existing budget block, which keeps its ledger.
pub fn merge_sidecar(cfg: &mut Value, part: &Value) {
    let Some(p) = part.as_object() else { return };
    for (k, v) in p {
        if k == "budget_usd" {
            if let (Some(b), Some(n)) = (cfg.get_mut("budget").and_then(|b| b.as_object_mut()), v.as_object()) {
                for (bk, bv) in n {
                    b.insert(bk.clone(), bv.clone());
                }
            }
        } else {
            cfg[k] = v.clone();
        }
    }
}

// ---------------------------------------------------------------- start at login (H9): HKCU Run key, by reg.exe

const RUN: &str = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run";

/// The Run value: the app in the tray only (`--tray`), the main window stays closed.
pub fn run_value(exe: &Path) -> String {
    format!("\"{}\" --tray", exe.display())
}

fn reg() -> Command {
    let mut c = Command::new("reg.exe");
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000);
    }
    c.stdout(Stdio::piped()).stderr(Stdio::piped());
    c
}

pub fn set_autostart(name: &str, exe: &Path, on: bool) -> Result<(), String> {
    let out = if on {
        reg().args(["add", RUN, "/v", name, "/t", "REG_SZ", "/d", &run_value(exe), "/f"]).output()
    } else {
        if !autostart_on(name) {
            return Ok(());
        }
        reg().args(["delete", RUN, "/v", name, "/f"]).output()
    }
    .map_err(|e| format!("reg: {e}"))?;
    if out.status.success() {
        Ok(())
    } else {
        Err(String::from_utf8_lossy(&out.stderr).trim().to_string())
    }
}

pub fn autostart_on(name: &str) -> bool {
    reg().args(["query", RUN, "/v", name]).output().map(|o| o.status.success()).unwrap_or(false)
}

/// Started by the Run key: stay in the tray.
pub fn started_in_tray(args: &[String]) -> bool {
    args.iter().any(|a| a == "--tray")
}

pub fn view(settings: Value, autostart: bool) -> Value {
    json!({"settings": settings, "startAtLogin": autostart})
}

#[cfg(test)]
mod tests {
    use super::*;

    fn schema() -> Value {
        serde_json::from_str(include_str!("../../../../rules/settings.schema.json")).unwrap()
    }

    #[test]
    fn the_shells_defaults_are_the_schemas() {
        let s = schema();
        for k in crate::hotkeys::KEYS {
            assert_eq!(s["properties"]["hotkeys"]["properties"][k.name]["default"], k.accel, "{}", k.name);
        }
        assert_eq!(s["properties"]["tipFrequency"]["default"], tip_frequency(&Value::Null));
        assert_eq!(s["properties"]["stealthDefault"]["default"], flag(&Value::Null, "stealthDefault", true));
        assert_eq!(s["properties"]["startAtLogin"]["default"], false);
    }

    #[test]
    fn a_saved_frequency_wins_a_bad_one_falls_back() {
        assert_eq!(tip_frequency(&json!({"tipFrequency": "off"})), "off");
        assert_eq!(tip_frequency(&json!({"tipFrequency": "loud"})), "normal");
    }

    #[test]
    fn the_sidecar_part_goes_into_the_engine_config() {
        let mut cfg = json!({"budget": {"ledger": "L", "call_soft_usd": 2.0}, "tip_frequency": "normal"});
        merge_sidecar(&mut cfg, &json!({"tip_frequency": "more", "budget_usd": {"call_soft_usd": 3.0}, "hedge": {"enabled": false}}));
        assert_eq!(cfg["budget"], json!({"ledger": "L", "call_soft_usd": 3.0}));
        assert_eq!(cfg["tip_frequency"], "more");
        assert_eq!(cfg["hedge"]["enabled"], false);
    }

    #[test]
    fn the_run_key_starts_the_app_in_the_tray() {
        assert_eq!(run_value(Path::new("C:\\Users\\Mike\\AppData\\Local\\Pacenote\\Pacenote.exe")), "\"C:\\Users\\Mike\\AppData\\Local\\Pacenote\\Pacenote.exe\" --tray");
        assert!(started_in_tray(&["x.exe".into(), "--tray".into()]));
        assert!(!started_in_tray(&["x.exe".into()]));
    }
}
