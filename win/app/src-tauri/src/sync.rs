//! W15 (parity C10): a call's copy on the Pacenote server, through the core's `livetips_m0.call_sync` (the Mac's
//! CallSyncService rules). The core asks for its access token over stdin (`session.rs`). Nothing is sent unless the
//! call's project has "Sync to Pacenote server" on (`serverSync` in projects.json, off by default) and the PM is
//! signed in: the core checks both before any request.
use serde_json::{json, Value};
use std::path::Path;
use std::process::{Command, Stdio};

use crate::session;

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

/// What the core reads on stdin: the saved session (sync and remove only) and this computer's name. PB-388: `event`,
/// the calendar event the call was started from (`call::event_ref`), goes with the sync after the call only.
pub fn request(op: &str, session: Option<&Value>, device_name: &str, event: Option<&Value>) -> Value {
    // G8: a project kept on the server (M2, M3) always syncs its calls, as on the Mac (its `sx3` flag is on by
    // default): the call's server record is what its files are uploaded under
    let mut r = json!({ "device_name": device_name, "sx3": true });
    if op == "sync" || op == "remove" {
        if let Some(s) = session {
            r["session"] = s.clone();
        }
    }
    if op == "sync" {
        if let Some(e) = event {
            r["event"] = e.clone();
        }
    }
    r
}

/// Runs one step; the page never gets the session.
pub fn run(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, op: &str, md: &Path, slug: Option<&str>, event: Option<&Value>) -> Result<Value, String> {
    if !OPS.contains(&op) {
        return Err(format!("unknown sync step {op}"));
    }
    if (op == "sync" || op == "remove") && crate::hello::lock_on(&line.credential_target) && !crate::hello::unlocked() {
        return Ok(json!({ "ok": false, "error": "locked", "status": { "kind": "waiting" } }));
    }
    let ctx = session::Ctx { python, core, data, line, version };
    let (mut step, saved) = session::begin(line)?;
    let name = std::env::var("COMPUTERNAME").unwrap_or_default();
    let req = request(op, saved.as_ref(), &name, event);
    let cmd = command(python, core, data, op, Some(md), slug, &line.api, version);
    let answer = session::run(&ctx, "sync", cmd, &req, &mut step, |_| {})?;
    Ok(session::settle(line, &step, answer))
}

/// PB-388: `python -m livetips_m0.call_sync event --file <md>`, stdin `{"event": {"uid", "start_ms"}}`.
pub fn event_command(python: &Path, core: &Path, data: &Path, md: &Path) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.call_sync", "event", "--file"]).arg(md);
    c.current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").env("PYTHONDONTWRITEBYTECODE", "1");
    c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    c
}

/// PB-388: keeps the calendar event a call started from with the call's state as soon as its transcript is named (no
/// session, no network: the core only writes `<stem>.sync.json`). The first event kept wins.
pub fn keep_event(python: &Path, core: &Path, data: &Path, md: &Path, event: &Value) -> Result<Value, String> {
    use std::io::Write;
    let mut child = event_command(python, core, data, md).spawn().map_err(|e| format!("sync: {e}"))?;
    let _ = crate::job::adopt(&child);
    if let Some(mut stdin) = child.stdin.take() {
        let _ = stdin.write_all(json!({ "event": event }).to_string().as_bytes());
    }
    let out = child.wait_with_output().map_err(|e| format!("sync: {e}"))?;
    let v: Value = serde_json::from_slice(&out.stdout).map_err(|_| "sync: the core did not answer".to_string())?;
    if v["ok"] == true { Ok(v) } else { Err("sync: the call's state could not be written".into()) }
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
        let s = &json!({ "email": "mike@example.com" });
        assert_eq!(&request("sync", Some(s), "MIKE-PC", None)["session"], s);
        assert_eq!(&request("remove", Some(s), "MIKE-PC", None)["session"], s);
        assert!(request("status", Some(s), "MIKE-PC", None).get("session").is_none());
        assert!(request("skip", Some(s), "", None).get("session").is_none());
        assert_eq!(request("sync", None, "MIKE-PC", None)["device_name"], "MIKE-PC");
    }

    #[test]
    fn the_event_is_kept_by_its_own_core_step() {
        // PB-388: at the call's start, with no session and no server
        let c = event_command(Path::new("py"), Path::new("C:/core"), Path::new("C:/data"), Path::new("C:/p/live/a.app.md"));
        let args: Vec<String> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(args, ["-m", "livetips_m0.call_sync", "event", "--file", "C:/p/live/a.app.md"]);
    }

    #[test]
    fn only_the_sync_after_a_call_carries_its_event() {
        // PB-388: the core keeps it and sends only its key; Sync now and the other steps carry none
        let e = &json!({ "uid": "uid-a", "start_ms": 1_800_000_000_000i64 });
        assert_eq!(&request("sync", None, "MIKE-PC", Some(e))["event"], e);
        assert!(request("sync", None, "MIKE-PC", None).get("event").is_none());
        assert!(request("remove", None, "MIKE-PC", Some(e)).get("event").is_none());
        assert!(request("status", None, "MIKE-PC", Some(e)).get("event").is_none());
    }

    #[test]
    fn a_project_kept_on_the_server_always_syncs_its_calls() {
        // G8: without `sx3` the core never saw M2 or M3, so an M2 call had no server record and its files waited
        for op in ["sync", "status", "skip", "remove"] {
            assert_eq!(request(op, None, "MIKE-PC", None)["sx3"], true);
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
        assert!(run(Path::new("py"), Path::new("C:/core"), Path::new("C:/data"), &l, "0.1.0", "upload", Path::new("a.md"), None, None).is_err());
    }
}
