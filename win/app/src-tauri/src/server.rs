//! One authorized step of a core module against the Pacenote server (the team and server rows: E7 Team tab, G4
//! organizations, G5 team calendar, H20 calendar upload). The core module reads `{op, session, ...}` on stdin and
//! answers one JSON object (`livetips_m0.server_step`); the saved session goes to it over stdin only and the
//! turned-over session it answers is saved again in Credential Manager (`account::outcome`), as `sync.rs` does. The
//! page never sends or gets a session. Windows Hello's lock (G2) holds every step until it is opened.

use serde_json::{json, Value};
use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};

use crate::account;

/// The core modules a page may reach, with the steps each one takes.
pub const MODULES: &[(&str, &[&str])] = &[
    ("livetips_m0.team_calls", &["orgs", "people", "calls", "overview", "search", "call", "views"]),
];

pub fn allowed(module: &str, op: &str) -> bool {
    MODULES.iter().any(|(m, ops)| *m == module && ops.contains(&op))
}

pub fn command(python: &Path, core: &Path, data: &Path, module: &str, api: &str, version: &str) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", module, "--api", api, "--app-version", version]);
    c.current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").env("PYTHONDONTWRITEBYTECODE", "1");
    c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    c
}

/// The core's stdin: the page's fields without any `session` it sent, then the saved session and the step's name.
pub fn request(op: &str, args: &Value, session: Option<&str>) -> Value {
    let mut r = args.as_object().cloned().unwrap_or_default();
    r.remove("session");
    r.insert("op".into(), json!(op));
    if let Some(s) = session.and_then(|s| serde_json::from_str::<Value>(s).ok()).filter(|v| v.is_object()) {
        r.insert("session".into(), s);
    }
    Value::Object(r)
}

pub fn run(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, module: &str, op: &str, args: &Value) -> Result<Value, String> {
    if !allowed(module, op) {
        return Err("Unknown step".into());
    }
    if crate::hello::lock_on(&line.credential_target) && !crate::hello::unlocked() {
        return Ok(json!({ "ok": false, "error": "locked" }));
    }
    let target = account::session_target(&line.credential_target);
    #[cfg(windows)]
    let saved = crate::secret::get(&target)?;
    #[cfg(not(windows))]
    let saved: Option<String> = None;
    let req = request(op, args, saved.as_deref());
    let mut child = command(python, core, data, module, &line.api, version).spawn().map_err(|e| format!("server: {e}"))?;
    let _ = crate::job::adopt(&child);
    if let Some(mut i) = child.stdin.take() {
        i.write_all(req.to_string().as_bytes()).map_err(|e| format!("server: {e}"))?;
    }
    let out = child.wait_with_output().map_err(|e| format!("server: {e}"))?;
    let answer: Value = serde_json::from_slice(&out.stdout).map_err(|_| {
        let err = String::from_utf8_lossy(&out.stderr);
        format!("server: the core did not answer ({})", err.lines().last().unwrap_or("no output"))
    })?;
    let (keep, page_answer) = account::outcome(answer);
    #[cfg(windows)]
    match keep {
        account::Keep::Save(s) => crate::secret::set(&target, &line.product_name, &s)?,
        account::Keep::Forget => crate::secret::delete(&target)?,
        account::Keep::Leave => {}
    }
    #[cfg(not(windows))]
    let _ = (keep, target);
    Ok(page_answer)
}

/// Only Drive and Docs links open from a colleague's call (the server takes no other host).
pub fn drive_url(u: &str) -> bool {
    let Some(rest) = u.strip_prefix("https://") else { return false };
    let host = rest.split(['/', '?', '#']).next().unwrap_or("").to_ascii_lowercase();
    host == "drive.google.com" || host == "docs.google.com"
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_drive_links_open() {
        assert!(drive_url("https://drive.google.com/file/d/x"));
        assert!(drive_url("https://docs.google.com/document/d/x"));
        assert!(!drive_url("https://drive.google.com.evil.example/x"));
        assert!(!drive_url("http://drive.google.com/x"));
        assert!(!drive_url("https://evil.example/drive.google.com"));
    }

    #[test]
    fn only_listed_modules_and_steps_reach_the_core() {
        assert!(allowed("livetips_m0.team_calls", "calls"));
        assert!(!allowed("livetips_m0.team_calls", "delete"));
        assert!(!allowed("livetips_m0.pn_account", "login"));
    }

    #[test]
    fn a_session_the_page_sends_is_never_trusted() {
        let r = request("orgs", &json!({"session": {"refresh_token": "page"}, "org": "a"}), Some(r#"{"refresh_token":"saved"}"#));
        assert_eq!(r["session"]["refresh_token"], json!("saved"));
        assert_eq!(r["op"], json!("orgs"));
        let r = request("orgs", &json!({"session": {"refresh_token": "page"}}), None);
        assert!(r.get("session").is_none());
    }

    #[test]
    fn the_step_runs_the_module_against_the_line_server() {
        let c = command(Path::new("py.exe"), Path::new(r"C:\core"), Path::new(r"C:\data"), "livetips_m0.team_calls", "https://api.example.test", "1.2.3");
        let args: Vec<String> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(args, ["-m", "livetips_m0.team_calls", "--api", "https://api.example.test", "--app-version", "1.2.3"]);
    }
}
