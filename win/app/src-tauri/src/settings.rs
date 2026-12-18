//! W15 (parity H2, H3, B9, B13, H9): the person's settings. The schema is shared (`rules/settings.schema.json`) and the
//! core reads and writes the file (`livetips_m0.app_settings`, `<data>/settings.json`); the shell only runs it and does
//! the OS part of a change: the call's shortcuts, the tips window's capture exclusion, start at login (the Run key).
//!
//! The core always writes every key with a valid value, so the shell reads the few values it needs straight from the
//! file; without a file they are the schema's defaults (checked against the schema in the tests below).

use serde_json::{json, Value};
use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};

pub const DEFAULT_KEYS: [(&str, &str); 3] = [("help", "Ctrl+Alt+H"), ("pause", "Ctrl+Alt+P"), ("mute", "Ctrl+Alt+M")];

pub fn read(data: &Path) -> Value {
    std::fs::read(data.join("settings.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or(Value::Null)
}

/// The call's shortcut of an action: the saved one, else the default.
pub fn hotkey(st: &Value, name: &str) -> String {
    let def = DEFAULT_KEYS.iter().find(|(n, _)| *n == name).map(|(_, k)| *k).unwrap_or("");
    st.pointer(&format!("/hotkeys/{name}")).and_then(|v| v.as_str()).filter(|s| valid_key(s)).unwrap_or(def).to_string()
}

/// A modifier set and one letter or digit, as the schema's pattern; at least two modifiers when Win is not one, so a
/// call never takes a plain Alt+letter from the meeting app.
pub fn valid_key(s: &str) -> bool {
    let parts: Vec<&str> = s.split('+').collect();
    let Some((key, mods)) = parts.split_last() else { return false };
    let order = ["Ctrl", "Alt", "Shift", "Win"];
    let mut last = -1i32;
    for m in mods {
        match order.iter().position(|o| o == m) {
            Some(i) if i as i32 > last => last = i as i32,
            _ => return false,
        }
    }
    let one = key.len() == 1 && key.chars().all(|c| c.is_ascii_uppercase() || c.is_ascii_digit());
    one && (mods.len() >= 2 || mods.contains(&"Win"))
}

/// The plugin's accelerator for a saved key ("Win" is "Super" there).
pub fn accel(s: &str) -> String {
    s.replace("Win", "Super")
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
        for (name, key) in DEFAULT_KEYS {
            assert_eq!(s["properties"]["hotkeys"]["properties"][name]["default"], key, "{name}");
            assert_eq!(hotkey(&Value::Null, name), key);
        }
        assert_eq!(s["properties"]["tipFrequency"]["default"], tip_frequency(&Value::Null));
        assert_eq!(s["properties"]["stealthDefault"]["default"], flag(&Value::Null, "stealthDefault", true));
        assert_eq!(s["properties"]["startAtLogin"]["default"], false);
    }

    #[test]
    fn a_saved_key_wins_a_bad_one_falls_back() {
        let st = json!({"hotkeys": {"help": "Ctrl+Shift+J", "pause": "Alt+P", "mute": "Win+M"}, "tipFrequency": "off"});
        assert_eq!(hotkey(&st, "help"), "Ctrl+Shift+J");
        assert_eq!(hotkey(&st, "pause"), "Ctrl+Alt+P", "one modifier without Win is refused");
        assert_eq!(hotkey(&st, "mute"), "Win+M");
        assert_eq!(accel("Win+M"), "Super+M");
        assert_eq!(tip_frequency(&st), "off");
        for bad in ["", "H", "Ctrl+Alt+", "Alt+Ctrl+H", "Ctrl+Alt+HH", "Ctrl+Alt+h", "Ctrl+Ctrl+H", "Ctrl+Alt+F1"] {
            assert!(!valid_key(bad), "{bad}");
        }
        for ok in ["Ctrl+Alt+H", "Ctrl+Shift+9", "Ctrl+Alt+Shift+Win+Z", "Win+K"] {
            assert!(valid_key(ok), "{ok}");
        }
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
