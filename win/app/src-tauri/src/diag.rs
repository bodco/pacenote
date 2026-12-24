//! W15 (parity F10, H11): the system check, Copy diagnostics and the support bundle. The core builds the rows, the
//! redacted text and the zip (`livetips_m0.diagnostics`); the shell gives it what only the shell knows (is a key
//! saved, is Claude Code there, the version), and opens the result in Explorer. Nothing is sent anywhere.

use serde_json::{json, Value};
use std::path::Path;
use std::process::Command;

pub fn command(python: &Path, core: &Path, data: &Path, op: &str, out: Option<&Path>) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.diagnostics", op, "--root"]).arg(data).current_dir(core.join("spikes").join("m0"));
    if let Some(o) = out {
        c.arg("--out").arg(o);
    }
    crate::sidecar::core_env(&mut c, data);
    c.env("PYTHONDONTWRITEBYTECODE", "1").env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").stdin(std::process::Stdio::piped());
    c
}

pub fn facts(version: &str, key: bool, claude_code: bool, core_root: &Path, line: &str) -> Value {
    // PB-380 (H14b): the core prints `line=<line>` in the header of versions.txt; the hardware line rides on its next row
    // until the core reads a `hardware` fact itself (see NEEDS in the task).
    let line = format!("{line}\n{}", crate::perf::hardware_line());
    json!({"app_version": version, "key": key, "claude_code": claude_code, "core_root": core_root.display().to_string(), "line": line})
}

/// What a check row's fix opens: Windows privacy for the microphone, or the window's Settings.
pub fn fix_target(fix: &str) -> Option<&'static str> {
    match fix {
        "privacy" => Some("ms-settings:privacy-microphone"),
        "sound" => Some("ms-settings:sound"),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_one_shot_gets_the_data_folder_and_no_key() {
        let c = command(Path::new("py.exe"), Path::new("C:\\core"), Path::new("C:\\data"), "bundle", Some(Path::new("C:\\out")));
        let args: Vec<String> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(args, ["-m", "livetips_m0.diagnostics", "bundle", "--root", "C:\\data", "--out", "C:\\out"]);
        assert!(c.get_envs().any(|(k, v)| k == "CLAUDE_API" && v.is_none()));
    }

    #[test]
    fn only_known_fixes_open_anything() {
        assert_eq!(fix_target("privacy"), Some("ms-settings:privacy-microphone"));
        assert_eq!(fix_target("settings"), None);
        assert_eq!(fix_target("ms-settings:anything"), None);
        let f = facts("0.2.0", true, false, Path::new("C:\\core"), "dev");
        assert_eq!(f["key"], true);
        let l = f["line"].as_str().unwrap();
        assert!(l.starts_with("dev\nhardware: model="), "versions.txt gets the hardware line right after the line name: {l}");
        assert!(f.get("api_key").is_none());
    }
}
