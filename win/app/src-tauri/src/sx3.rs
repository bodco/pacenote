//! G8, G9: where a project is kept and its graph on the server, the Mac's SX3Service. One op of the core's
//! `livetips_m0.sx3_drive` per run (it runs the SX3 worker in its own process and answers the worker's token and mode
//! events itself); this file keeps the dedup key in Credential Manager (`<credentialTarget>/sx3_dedup_key`, the Mac's
//! Keychain item) and forwards the progress lines to the window. The core asks for its access token, and for the next
//! one when a move outlives it, over stdin (`session.rs`). The key and the token go there only and never into a log.

use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::Duration;

use crate::session;

pub const MODULE: &str = "livetips_m0.sx3_drive";
pub const OPS: &[&str] = &["plan", "start", "switch", "after_call", "backfill", "graph", "export",
    // G8: the copy's pass (the folder watcher, m3watch.rs), the exclusion list and the copy's removed list and notices
    "mirror", "exclusions", "copy", "own_keep", "notice_dismiss",
    // G8 (M2): the crash scan and the start cleanup of the temporary workspace
    "workspace_start",
    // G8: What the server keeps of a project (read only)
    "server_objects",
    // PB-331: the organization's mode of a project (read only)
    "org_mode"];
/// Steps only the shell starts, with a path it resolved itself, never the page's `pn_sx3` (G8, M3: Delete everywhere
/// of a call in a copy on this PC, from `pn_call_delete`).
pub const SHELL_OPS: &[&str] = &["delete_call"];
/// Steps that ask the server nothing and run signed out too (the core's NO_SESSION_OPS): no session goes to them.
pub const NO_SESSION_OPS: &[&str] = &["workspace_start"];

pub fn needs_session(op: &str) -> bool {
    !NO_SESSION_OPS.contains(&op)
}

pub fn key_target(identifier: &str) -> String {
    format!("{identifier}/sx3_dedup_key")
}

/// 32 bytes in base64 (SX3Engine.validDedupKey): 44 characters, one `=` at the end.
pub fn valid_key(s: &str) -> bool {
    s.len() == 44 && s.ends_with('=') && !s[..43].contains('=')
        && s[..43].chars().all(|c| c.is_ascii_alphanumeric() || c == '+' || c == '/')
}

/// Whether a project's calls are kept on the server (projects.json `storage_mode`), so the after-call op is worth a run.
pub fn on_server(data: &Path, slug: &str) -> bool {
    let Ok(t) = std::fs::read_to_string(data.join("projects.json")) else { return false };
    let v: Value = serde_json::from_str(&t).unwrap_or_default();
    let rows = v["projects"].as_array().cloned().unwrap_or_default();
    rows.iter().any(|p| p["slug"] == slug && matches!(p["storage_mode"].as_str(), Some("server") | Some("server_copy")))
}

/// The core's stdin: the op, the project, the page's arguments, the saved session and the key. A `session` or key the
/// page sends is never used.
pub fn request(op: &str, slug: &str, args: &Value, session: Option<&Value>, key: &str) -> Value {
    let mut a = args.as_object().cloned().unwrap_or_default();
    a.remove("session");
    a.remove("dedup_key");
    let mut r = json!({ "op": op, "slug": slug, "args": Value::Object(a), "dedup_key": key });
    if let Some(s) = session {
        r["session"] = s.clone();
    }
    r
}

/// One line of a run: a progress event, or the answer (the line with `done`).
fn take_line(mut v: Value, answer: &mut Option<Value>, on_event: &mut impl FnMut(Value)) {
    if v["done"] == true {
        v.as_object_mut().map(|o| o.remove("done"));
        *answer = Some(v);
    } else if v.is_object() {
        on_event(v);
    }
}

/// The lines of one run: progress events, then the answer.
pub fn read_lines(out: impl BufRead, mut on_event: impl FnMut(Value)) -> Option<Value> {
    let mut answer = None;
    for l in out.lines().map_while(Result::ok) {
        let Ok(v) = serde_json::from_str::<Value>(&l) else { continue };
        take_line(v, &mut answer, &mut on_event);
    }
    answer
}

fn spawn(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, req: &Value, on_event: impl FnMut(Value)) -> Result<Value, String> {
    let mut child = crate::server::command(python, core, data, MODULE, &line.api, version).spawn().map_err(|e| format!("storage: {e}"))?;
    let _ = crate::job::adopt(&child);
    if let Some(mut i) = child.stdin.take() {
        i.write_all(req.to_string().as_bytes()).map_err(|e| format!("storage: {e}"))?;
    }
    let out = child.stdout.take().ok_or("storage: no output")?;
    let answer = read_lines(BufReader::new(out), on_event);
    let _ = child.wait();
    answer.ok_or_else(|| "storage: the core did not answer".to_string())
}

/// The dedup key: the saved one, or a new one saved first and read back. A saved value that is not a key is never
/// replaced (a new key would make every uploaded file look changed).
#[cfg(windows)]
fn dedup_key(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str) -> Result<String, String> {
    let target = key_target(&line.credential_target);
    if let Some(k) = crate::secret::get(&target)? {
        return if valid_key(&k) { Ok(k) } else { Err("storage: the saved dedup key is not readable".into()) };
    }
    let k = spawn(python, core, data, line, version, &json!({ "op": "mint" }), |_| {})?["key"].as_str().unwrap_or("").to_string();
    if !valid_key(&k) {
        return Err("storage: no dedup key".into());
    }
    crate::secret::set(&target, &line.product_name, &k)?;
    match crate::secret::get(&target)? {
        Some(back) if back == k => Ok(k),
        _ => Err("storage: the dedup key was not saved".into()),
    }
}

/// PB-279: how often a paused upload is asked again (the Mac's 5 minute pass).
pub const RETRY_EVERY: Duration = Duration::from_secs(300);
/// A pause that never ends (a metered network for a week) is not asked for ever: about a day of tries.
pub const RETRY_MAX: u32 = 288;

/// The reason an after-call run was paused (`call`, `battery`, `metered`): its files stayed pending, nothing was wiped.
pub fn paused_of(answer: &Value) -> Option<String> {
    answer["paused"].as_str().filter(|s| !s.is_empty()).map(String::from)
}

static RETRYING: Mutex<Vec<String>> = Mutex::new(Vec::new());

/// One retry thread per project: asks again every `RETRY_EVERY` until the answer has no pause (or an error, or the
/// limit). A retry lost to an app quit is not kept: the next call's after-call run uploads what is pending.
pub fn retry_paused(python: PathBuf, core: PathBuf, data: PathBuf, version: String, slug: String, args: Value, mut on_event: impl FnMut(Value) + Send + 'static) {
    {
        let mut r = RETRYING.lock().unwrap_or_else(|e| e.into_inner());
        if r.contains(&slug) {
            return;
        }
        r.push(slug.clone());
    }
    std::thread::spawn(move || {
        for _ in 0..RETRY_MAX {
            std::thread::sleep(RETRY_EVERY);
            match run(&python, &core, &data, &crate::line::current(), &version, "after_call", &slug, &args, &mut on_event) {
                Ok(a) if paused_of(&a).is_some() => continue,
                _ => break,
            }
        }
        RETRYING.lock().unwrap_or_else(|e| e.into_inner()).retain(|s| s != &slug);
    });
}

pub fn run(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, op: &str, slug: &str, args: &Value, mut on_event: impl FnMut(Value)) -> Result<Value, String> {
    if !OPS.contains(&op) && !SHELL_OPS.contains(&op) {
        return Err("Unknown step".into());
    }
    if crate::hello::lock_on(&line.credential_target) && !crate::hello::unlocked() {
        return Ok(json!({ "ok": false, "error": "locked" }));
    }
    if !needs_session(op) {
        // G8 (M2): the crash scan and the start cleanup are offline; signed out they still run, with the dedup key only
        #[cfg(windows)]
        let key = dedup_key(python, core, data, line, version)?;
        #[cfg(not(windows))]
        let key = String::new();
        return spawn(python, core, data, line, version, &request(op, slug, args, None, &key), on_event);
    }
    let ctx = session::Ctx { python, core, data, line, version };
    let (mut step, Some(saved)) = session::begin(line)? else {
        return Ok(json!({ "ok": false, "error": "not signed in", "signed_in": false }));
    };
    #[cfg(windows)]
    let key = dedup_key(python, core, data, line, version)?;
    #[cfg(not(windows))]
    let key = String::new();
    let req = request(op, slug, args, Some(&saved), &key);
    let cmd = crate::server::command(python, core, data, MODULE, &line.api, version);
    let mut answer = None;
    session::run(&ctx, "storage", cmd, &req, &mut step, |v| take_line(v.clone(), &mut answer, &mut on_event))?;
    let answer = answer.ok_or("storage: the core did not answer")?;
    Ok(session::settle(line, &step, answer))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_key_is_32_bytes_in_base64() {
        assert!(valid_key(&format!("{}=", "A".repeat(43))));
        assert!(!valid_key(&"A".repeat(44)) && !valid_key("short=") && !valid_key(&format!("{}=", "-".repeat(43))));
    }

    #[test]
    fn every_step_of_the_core_passes_the_shell() {
        // workspace_start was missing here: the start cleanup of a server-only project never ran ("Unknown step")
        let core = include_str!("../../../../spikes/m0/livetips_m0/sx3_drive.py");
        let list = core.split("\nOPS = (").nth(1).and_then(|s| s.split(')').next()).expect("OPS in sx3_drive.py");
        let steps: Vec<&str> = list.split('"').skip(1).step_by(2).collect();
        assert!(steps.len() > 10, "{steps:?}");
        for s in steps {
            assert!(OPS.contains(&s) || SHELL_OPS.contains(&s), "{s}");
        }
    }

    #[test]
    fn the_page_cannot_start_the_copy_delete() {
        // G8 (M3): the delete names a file; only pn_call_delete starts it, with the transcript the shell found
        assert!(!OPS.contains(&"delete_call") && SHELL_OPS.contains(&"delete_call") && needs_session("delete_call"));
    }

    #[test]
    fn the_start_cleanup_runs_signed_out_and_gets_no_session() {
        // it ran into "not signed in" while signed out, so the crash scan and the start cleanup never ran
        assert!(!needs_session("workspace_start"));
        assert!(needs_session("after_call") && needs_session("mirror") && needs_session("plan"));
        let core = include_str!("../../../../spikes/m0/livetips_m0/sx3_drive.py");
        let list = core.split("\nNO_SESSION_OPS = (").nth(1).and_then(|s| s.split(')').next()).expect("NO_SESSION_OPS");
        let steps: Vec<&str> = list.split('"').skip(1).step_by(2).collect();
        assert_eq!(steps, NO_SESSION_OPS);
        let r = request("workspace_start", "", &json!({ "session": { "refresh_token": "x" } }), None, "K");
        assert!(r.get("session").is_none() && r["args"] == json!({}));
    }

    #[test]
    fn the_page_never_sends_the_session_or_the_key() {
        let r = request("plan", "nw", &json!({ "to": "server", "session": { "refresh_token": "x" }, "dedup_key": "y" }), None, "K");
        assert_eq!(r, json!({ "op": "plan", "slug": "nw", "args": { "to": "server" }, "dedup_key": "K" }));
    }

    #[test]
    fn progress_lines_go_to_the_window_and_the_done_line_is_the_answer() {
        let text = "{\"event\":\"progress\",\"files_done\":1}\nnot json\n{\"ok\":true,\"done\":true}\n";
        let mut seen = vec![];
        let a = read_lines(text.as_bytes(), |v| seen.push(v));
        assert_eq!(a, Some(json!({ "ok": true })));
        assert_eq!(seen, vec![json!({ "event": "progress", "files_done": 1 })]);
    }

    #[test]
    fn a_pause_in_the_answer_is_asked_again_and_a_plain_answer_is_not() {
        assert_eq!(paused_of(&json!({ "ok": true, "paused": "call" })), Some("call".to_string()));
        assert_eq!(paused_of(&json!({ "ok": true, "paused": "metered" })), Some("metered".to_string()));
        assert_eq!(paused_of(&json!({ "ok": true })), None);
        assert_eq!(paused_of(&json!({ "ok": true, "paused": "" })), None);
        assert_eq!(paused_of(&json!({ "ok": false, "error": "locked" })), None);
        assert!(RETRY_EVERY >= Duration::from_secs(60) && RETRY_EVERY <= Duration::from_secs(600));
    }

    #[test]
    fn only_a_project_on_the_server_runs_after_a_call() {
        let d = std::env::temp_dir().join(format!("pn-sx3-{}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(d.join("projects.json"), r#"{"projects":[{"slug":"a","storage_mode":"server_copy"},{"slug":"b"}]}"#).unwrap();
        assert!(on_server(&d, "a") && !on_server(&d, "b") && !on_server(&d, "c"));
        let _ = std::fs::remove_dir_all(&d);
    }
}
