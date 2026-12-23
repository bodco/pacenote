//! W15 (parity C10): a call's copy on the Pacenote server, through the core's `livetips_m0.call_sync` (the Mac's
//! CallSyncService rules). The saved session goes to the core over stdin only, and the turned-over session it answers
//! is saved again in Credential Manager (`account::outcome`), as for the account itself. Nothing is sent unless the
//! call's project has "Sync to Pacenote server" on (`serverSync` in projects.json, off by default) and the PM is
//! signed in: the core checks both before any request.
use serde_json::{json, Value};
use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};

use crate::account;

/// The call page's steps: the line (status), Sync now (sync), Don't sync this call (skip), allow it again (allow),
/// Delete from server (remove).
pub const OPS: [&str; 5] = ["status", "sync", "skip", "allow", "remove"];

/// `python -m livetips_m0.call_sync <op> --file <md> [--slug <project>] --api <line server> --app-version <v>`.
pub fn command(python: &Path, core: &Path, data: &Path, op: &str, md: Option<&Path>, slug: Option<&str>, api: &str, version: &str) -> Command {
    let mut c = Command::new(python);
    let core_op = if op == "allow" { "skip" } else { op };
    c.args(["-m", "livetips_m0.call_sync", core_op]);
    if let Some(m) = md {
        c.arg("--file").arg(m);
    }
    if op == "allow" {
        c.arg("--allow");
    }
    if let Some(s) = slug.filter(|s| !s.is_empty()) {
        c.args(["--slug", s]);
    }
    c.args(["--api", api, "--app-version", version]);
    c.current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").env("PYTHONDONTWRITEBYTECODE", "1");
    c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    c
}

/// What the core reads on stdin: the saved session (sync and remove only) and this computer's name.
pub fn request(op: &str, session: Option<&str>, device_name: &str) -> Value {
    // G8: a project kept on the server (M2, M3) always syncs its calls, as on the Mac (its `sx3` flag is on by
    // default): the call's server record is what its files are uploaded under
    let mut r = json!({ "device_name": device_name, "sx3": true });
    if op == "sync" || op == "remove" {
        if let Some(s) = session.and_then(|s| serde_json::from_str::<Value>(s).ok()).filter(|v| v.is_object()) {
            r["session"] = s;
        }
    }
    r
}

/// Runs one step and applies the session the core answers (saved, forgotten or left); the page never gets it.
pub fn run(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, op: &str, md: &Path, slug: Option<&str>) -> Result<Value, String> {
    if !OPS.contains(&op) {
        return Err(format!("unknown sync step {op}"));
    }
    if (op == "sync" || op == "remove") && crate::hello::lock_on(&line.credential_target) && !crate::hello::unlocked() {
        return Ok(json!({ "ok": false, "error": "locked", "status": { "kind": "waiting" } }));
    }
    let target = account::session_target(&line.credential_target);
    #[cfg(windows)]
    let saved = if op == "sync" || op == "remove" { crate::secret::get(&target)? } else { None };
    #[cfg(not(windows))]
    let saved: Option<String> = None;
    let name = std::env::var("COMPUTERNAME").unwrap_or_default();
    let req = request(op, saved.as_deref(), &name);
    let mut child = command(python, core, data, op, Some(md), slug, &line.api, version).spawn().map_err(|e| format!("sync: {e}"))?;
    let _ = crate::job::adopt(&child);
    if let Some(mut i) = child.stdin.take() {
        i.write_all(req.to_string().as_bytes()).map_err(|e| format!("sync: {e}"))?;
    }
    let out = child.wait_with_output().map_err(|e| format!("sync: {e}"))?;
    let answer: Value = serde_json::from_slice(&out.stdout).map_err(|_| {
        let err = String::from_utf8_lossy(&out.stderr);
        format!("sync: the core did not answer ({})", err.lines().last().unwrap_or("no output"))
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

/// The project's "Sync to Pacenote server": `on` None reads it, Some sets it (`call_sync project`).
pub fn project_switch(python: &Path, core: &Path, data: &Path, slug: &str, on: Option<bool>) -> Result<Value, String> {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.call_sync", "project", "--slug", slug]);
    match on {
        Some(true) => {
            c.arg("--on");
        }
        Some(false) => {
            c.arg("--off");
        }
        None => {}
    }
    c.current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env("PYTHONDONTWRITEBYTECODE", "1");
    let out = c.output().map_err(|e| format!("sync: {e}"))?;
    serde_json::from_slice(&out.stdout).map_err(|_| "sync: the core did not answer".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_sync_and_remove_carry_the_saved_session() {
        let s = r#"{"refresh_token":"pnr_1"}"#;
        assert_eq!(request("sync", Some(s), "MIKE-PC")["session"]["refresh_token"], "pnr_1");
        assert_eq!(request("remove", Some(s), "MIKE-PC")["session"]["refresh_token"], "pnr_1");
        assert!(request("status", Some(s), "MIKE-PC").get("session").is_none());
        assert!(request("skip", Some(s), "").get("session").is_none());
        assert!(request("sync", Some("not json"), "").get("session").is_none());
        assert_eq!(request("sync", None, "MIKE-PC")["device_name"], "MIKE-PC");
    }

    #[test]
    fn a_project_kept_on_the_server_always_syncs_its_calls() {
        // G8: without `sx3` the core never saw M2 or M3, so an M2 call had no server record and its files waited
        for op in ["sync", "status", "skip", "remove"] {
            assert_eq!(request(op, None, "MIKE-PC")["sx3"], true);
        }
    }

    #[test]
    fn allow_is_the_core_s_skip_with_allow_and_the_server_is_the_line_s() {
        let c = command(Path::new("py"), Path::new("C:/core"), Path::new("C:/data"), "allow", Some(Path::new("C:/p/live/a.app.md")), Some("acme"), "https://api.example.com", "0.1.0");
        let args: Vec<String> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(args, ["-m", "livetips_m0.call_sync", "skip", "--file", "C:/p/live/a.app.md", "--allow", "--slug", "acme", "--api", "https://api.example.com", "--app-version", "0.1.0"]);
        let c = command(Path::new("py"), Path::new("C:/core"), Path::new("C:/data"), "status", Some(Path::new("a.md")), None, "https://api.example.com", "0.1.0");
        assert!(!c.get_args().any(|a| a == "--slug" || a == "--allow"));
    }

    #[test]
    fn an_unknown_step_never_reaches_the_core() {
        let l = crate::line::current();
        assert!(run(Path::new("py"), Path::new("C:/core"), Path::new("C:/data"), &l, "0.1.0", "upload", Path::new("a.md"), None).is_err());
    }
}
