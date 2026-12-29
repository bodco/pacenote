//! One authorized step of a core module against the Pacenote server (the team and server rows: E7 Team tab, G4
//! organizations, G5 team calendar, H20 calendar upload). The core module reads `{op, session, ...}` on stdin and
//! answers one JSON object (`livetips_m0.server_step`); it asks for its access token over stdin (`session.rs`). The
//! page never sends or gets a session. Windows Hello's lock (G2) holds every step until it is opened.

use serde_json::{json, Value};
use std::path::Path;
use std::process::{Command, Stdio};

use crate::session;

/// The core modules a page may reach, with the steps each one takes.
pub const MODULES: &[(&str, &[&str])] = &[
    ("livetips_m0.team_calls", &["orgs", "people", "calls", "overview", "search", "call", "views", "analysis",
        "sharing", "comments", "comment_add", "comment_edit", "comment_delete", "access", "access_set", "item_edit", "item_add",
        // PB-451 (E7, M20): a lead's tasks and comments on a member's call (the Mac's PB-330)
        "lead_list", "lead_add", "lead_edit"]),
    ("livetips_m0.calendar_share", &["settings", "set", "home"]),
    ("livetips_m0.org_projects", &["section", "link", "private", "card", "card_save", "registers", "register_change", "register_delete",
        "move", "card_local", "state", "state_save", "state_suggest", "sources", "source_add", "source_remove", "index",
        "index_search", "index_remove", "history", "restore"]),
    ("livetips_m0.company_sync", &["sync", "status"]),
    // G8 and A20a: a colleague's call opened from the Pacenote server into `<data>\workspace\.open`
    ("livetips_m0.remote_open", &["list", "open", "close", "sweep"]),
    // G8 (M2): an own call kept on the server alone: the list rebuilt from the server, its text brought back
    ("livetips_m0.m2_calls", &["rebuild", "open"]),
    // G8: the first-run choice, the account default and the server's mode per project
    ("livetips_m0.storage_prefs", &["status", "confirm", "set_default", "reconcile", "dismiss"]),
    // PB-455 (C13, PB-15 A19): Settings > Team, the levels of the lead's view, the default and the team types
    ("livetips_m0.team_settings", &["orgs", "view", "set_level", "set_default", "set_team", "lead_items", "set_lead_items"]),
];

/// G5 and H20: the team and phone calendar module; its sync and signout steps run only from the shell (the 5-minute worker, a change
/// in Settings, signing out), never from the page.
pub const CALENDAR: &str = "livetips_m0.calendar_share";
pub const SYNC_EVERY_S: u64 = 300;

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
pub fn request(op: &str, args: &Value, session: Option<&Value>) -> Value {
    let mut r = args.as_object().cloned().unwrap_or_default();
    r.remove("session");
    r.insert("op".into(), json!(op));
    if let Some(s) = session {
        r.insert("session".into(), s.clone());
    }
    Value::Object(r)
}

pub fn run(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, module: &str, op: &str, args: &Value) -> Result<Value, String> {
    if !allowed(module, op) {
        return Err("Unknown step".into());
    }
    run_step(python, core, data, line, version, module, op, args)
}

/// PB-453: a step of a module the page never reaches (`livetips_m0.phone_prep`), run only by the shell's own workers.
pub fn shell_run(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, module: &str, op: &str, args: &Value) -> Result<Value, String> {
    run_step(python, core, data, line, version, module, op, args)
}

/// Is there anything for the team calendar sync to do: a calendar ticked or a set the server holds from this PC (else
/// no core starts every 5 minutes).
pub fn calendar_due(data: &Path) -> bool {
    let Ok(t) = std::fs::read_to_string(data.join("state").join("calendar-share.json")) else { return false };
    let v: Value = serde_json::from_str(&t).unwrap_or_default();
    let some = |part: &str, k: &str| v[part][k].as_object().map(|o| !o.is_empty()).unwrap_or(false);
    let phone_held = v["phone"]["accounts"].as_object().map(|a| a.values().any(|x| {
        x["sent"].is_object() || x["sheets"].as_object().map(|s| !s.is_empty()).unwrap_or(false)
    })).unwrap_or(false);
    some("team", "calendars") || some("team", "sent") || some("phone", "enabled") || phone_held
}

/// One team calendar sync (or the sign-out's empty set) with the events the Google calendars have now; skipped when a
/// calendar could not be read, so a network error never empties what the lead sees.
pub fn calendar_sync(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, op: &str) -> Result<Value, String> {
    let events = if op == "signout" { json!([]) } else {
        match crate::gcal::events_for_share(python, core, data) {
            Some(e) => e,
            None => return Ok(json!({ "ok": true, "did": "skipped" })),
        }
    };
    run_step(python, core, data, line, version, CALENDAR, op, &json!({ "events": events }))
}

/// The 5-minute team calendar sync while the app runs (TeamCalendarSync's timer).
pub fn start_calendar_worker(python: std::path::PathBuf, core: std::path::PathBuf, data: std::path::PathBuf, version: String) {
    std::thread::spawn(move || loop {
        std::thread::sleep(std::time::Duration::from_secs(SYNC_EVERY_S));
        if calendar_due(&data) {
            if let Err(e) = calendar_sync(&python, &core, &data, &crate::line::current(), &version, "sync") {
                crate::tips::log_window(&data, &format!("team calendar: {e}"));
            }
        }
    });
}

pub(crate) fn run_step(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, module: &str, op: &str, args: &Value) -> Result<Value, String> {
    if crate::hello::lock_on(&line.credential_target) && !crate::hello::unlocked() {
        return Ok(json!({ "ok": false, "error": "locked" }));
    }
    let ctx = session::Ctx { python, core, data, line, version };
    let (mut step, saved) = session::begin(line)?;
    let req = request(op, args, saved.as_ref());
    let answer = session::run(&ctx, "server", command(python, core, data, module, &line.api, version), &req, &mut step, |_| {})?;
    Ok(session::settle(line, &step, answer))
}

fn host_of(u: &str) -> Option<String> {
    let rest = u.strip_prefix("https://")?;
    let auth = rest.split(['/', '?', '#']).next().unwrap_or("");
    if auth.contains('@') {
        return None;
    }
    Some(auth.split(':').next().unwrap_or("").to_ascii_lowercase())
}

/// G5: only https Meet, Zoom or Teams links open from the Team calendar (TeamCalendar.callURL).
pub fn call_link(u: &str) -> bool {
    let Some(h) = host_of(u) else { return false };
    ["meet.google.com", "zoom.us", "teams.microsoft.com", "teams.live.com"].iter().any(|d| h == *d || h.ends_with(&format!(".{d}")))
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
    fn the_calendar_sync_is_shell_only_and_due_only_with_ticks_or_a_held_set() {
        assert!(allowed(CALENDAR, "set") && !allowed(CALENDAR, "sync") && !allowed(CALENDAR, "signout"));
        let d = std::env::temp_dir().join(format!("pn-calshare-{}", std::process::id()));
        std::fs::create_dir_all(d.join("state")).unwrap();
        assert!(!calendar_due(&d));
        std::fs::write(d.join("state").join("calendar-share.json"), r#"{"team":{"calendars":{},"enabled":{"m":false}}}"#).unwrap();
        assert!(!calendar_due(&d));
        std::fs::write(d.join("state").join("calendar-share.json"), r#"{"team":{"sent":{"m":{"hash":"h","org":"o","at":1}}}}"#).unwrap();
        assert!(calendar_due(&d));
        // H20: the phone switch, or a set or sheet the server holds for the phone
        std::fs::write(d.join("state").join("calendar-share.json"), r#"{"phone":{"enabled":{"m":true}}}"#).unwrap();
        assert!(calendar_due(&d));
        std::fs::write(d.join("state").join("calendar-share.json"), r#"{"phone":{"accounts":{"m":{"sheets":{"k":"h"}}}}}"#).unwrap();
        assert!(calendar_due(&d));
        std::fs::write(d.join("state").join("calendar-share.json"), r#"{"phone":{"accounts":{"m":{"sheets":{}}}}}"#).unwrap();
        assert!(!calendar_due(&d));
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn only_call_links_open_from_the_team_calendar() {
        assert!(call_link("https://meet.google.com/abc-defg-hij"));
        assert!(call_link("https://us02web.zoom.us/j/1"));
        assert!(!call_link("https://zoom.us.evil.example/j/1"));
        assert!(!call_link("https://user@zoom.us/j/1"));
        assert!(!call_link("http://zoom.us/j/1"));
    }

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
        assert!(allowed("livetips_m0.team_calls", "comments") && allowed("livetips_m0.team_calls", "access_set"));
        assert!(allowed("livetips_m0.team_calls", "lead_add") && allowed("livetips_m0.team_settings", "set_lead_items"));
        assert!(!allowed("livetips_m0.pn_account", "login"));
    }

    /// The shapes the shell really sends to the core, one per channel, shared with the core's tests through
    /// `spikes/m0/tests/fixtures/shell_requests.json` (tests/test_shell_request_shape.py drives the modules with it).
    /// QA of 7736983c: the core read `args` where this file sends the fields flat. The file is compared here, so the
    /// two cannot drift apart; `PN_WRITE_SHELL_FIXTURE=1 cargo test shell_requests` writes it again after a change.
    #[test]
    fn shell_requests_match_the_cores_fixture() {
        let account = json!({ "email": "mike@example.com", "device_id": "d", "access": "shell" });
        let modules: serde_json::Map<String, Value> = MODULES.iter().map(|(m, ops)| (m.to_string(), json!(ops))).collect();
        let doc = json!({
            "server": {
                "modules": Value::Object(modules),
                "example": request("open", &json!({ "slug": "orbit", "id": "2026-12-23-1000-weekly-sync.app.md", "page": "own",
                                                    "session": "dropped", "op": "dropped" }), Some(&account)),
            },
            "sx3": crate::sx3::request("after_call", "orbit", &json!({ "workspace": "C:/w", "session": "dropped" }), Some(&account), "KEY"),
            "sync": crate::sync::request("sync", Some(&account), "PC-1", None),
            "account": crate::account::request(&json!({ "op": "rights", "session": "dropped" }), Some(&account), "PC-1").unwrap(),
            "analytics": crate::analytics::flush_request(Some(&account)),
            "pull": crate::pull::request(&account, "en", true),
        });
        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../spikes/m0/tests/fixtures/shell_requests.json");
        let text = serde_json::to_string_pretty(&doc).unwrap() + "\n";
        if std::env::var("PN_WRITE_SHELL_FIXTURE").is_ok() {
            std::fs::write(&path, &text).unwrap();
        }
        let saved: Value = serde_json::from_str(&std::fs::read_to_string(&path).expect("the shared fixture")).unwrap();
        assert_eq!(saved, doc, "the shell's request shapes changed: write the fixture again and run the core's test");
        // a field of ours never travels under a name the shell drops or replaces
        assert_eq!(doc["server"]["example"]["op"], "open");
        assert_eq!(doc["server"]["example"]["session"], account);
        assert_eq!(doc["server"]["example"]["page"], "own");
    }

    #[test]
    fn the_name_of_an_open_copy_travels_as_page_and_never_as_the_session() {
        // QA of 7736983c: `session` is the account's here, so a page's open copy is named by `page` (remote_open, m2_calls)
        let r = request("open", &json!({ "page": "own", "slug": "orbit", "id": "x.app.md" }), Some(&json!({ "email": "mike@example.com" })));
        assert_eq!((r["page"].as_str(), r["slug"].as_str(), r["op"].as_str()), (Some("own"), Some("orbit"), Some("open")));
        assert_eq!(r["session"], json!({ "email": "mike@example.com" }));
    }

    #[test]
    fn a_session_the_page_sends_is_never_trusted() {
        let r = request("orgs", &json!({"session": {"refresh_token": "page"}, "org": "a"}), Some(&json!({"email": "mike@example.com"})));
        assert_eq!(r["session"], json!({"email": "mike@example.com"}));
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
