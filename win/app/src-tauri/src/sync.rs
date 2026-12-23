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

/// What the core reads on stdin: the saved session (sync and remove only) and this computer's name.
pub fn request(op: &str, session: Option<&Value>, device_name: &str) -> Value {
    // G8: a project kept on the server (M2, M3) always syncs its calls, as on the Mac (its `sx3` flag is on by
    // default): the call's server record is what its files are uploaded under
    let mut r = json!({ "device_name": device_name, "sx3": true });
    if op == "sync" || op == "remove" {
        if let Some(s) = session {
            r["session"] = s.clone();
        }
    }
    r
}

/// Runs one step; the page never gets the session.
pub fn run(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, op: &str, md: &Path, slug: Option<&str>) -> Result<Value, String> {
    if !OPS.contains(&op) {
        return Err(format!("unknown sync step {op}"));
    }
    if (op == "sync" || op == "remove") && crate::hello::lock_on(&line.credential_target) && !crate::hello::unlocked() {
        return Ok(json!({ "ok": false, "error": "locked", "status": { "kind": "waiting" } }));
    }
    let ctx = session::Ctx { python, core, data, line, version };
    let (mut step, saved) = session::begin(line)?;
    let name = std::env::var("COMPUTERNAME").unwrap_or_default();
    let req = request(op, saved.as_ref(), &name);
    let cmd = command(python, core, data, op, Some(md), slug, &line.api, version);
    let answer = session::run(&ctx, "sync", cmd, &req, &mut step, |_| {})?;
    Ok(session::settle(line, &step, answer))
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
        assert_eq!(&request("sync", Some(s), "MIKE-PC")["session"], s);
        assert_eq!(&request("remove", Some(s), "MIKE-PC")["session"], s);
        assert!(request("status", Some(s), "MIKE-PC").get("session").is_none());
        assert!(request("skip", Some(s), "").get("session").is_none());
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
