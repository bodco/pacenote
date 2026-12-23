//! W12 (slice 5, parity G1 and G3): the Pacenote account, the shell's half. The logic (requests, tokens, signed
//! entitlements) is the core's `livetips_m0.pn_account`; this file only keeps the session in Credential Manager
//! (`<credentialTarget>/pacenote_session`, like the Keychain item on the Mac) and runs the core with one JSON request.
//! The password goes to the core over stdin only. The refresh token and the access tokens are `session.rs`'s: no request
//! here carries them and the page never sees the session.
//!
//! Parity G1: Continue with Google (`google`). The core's `livetips_m0.gcal idtoken` opens Google in the browser with
//! only `openid email profile` (no refresh token, apart from the calendar's Google accounts, as on the Mac), the shell
//! hands Google's ID token straight to `pn_account` op google over stdin; it is never kept, logged or shown.

use serde_json::{json, Value};
use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};

use crate::session;

/// The requests the page may send; anything else is refused before Python starts.
pub const OPS: &[&str] = &["methods", "login", "two_factor", "register", "verify", "resend", "forgot", "reset", "status", "rights", "logout", "console_handoff",
    // W15 (G2): two-factor sign-in in Settings (pn_account two_factor_*)
    "two_factor_status", "two_factor_setup", "two_factor_confirm", "two_factor_recovery", "two_factor_off",
    // G1: the password that joins Google to an account after `link_required` (op google itself starts in the shell)
    "google_link",
    // parity G3: compare plans (PlansView.swift, SelfServe.swift)
    "plans", "choose_plan", "start_team"];

/// G1: the listener of the Google sign-in in progress (its redirect address), so Cancel can end it at once.
static GOOGLE_WAIT: std::sync::Mutex<Option<String>> = std::sync::Mutex::new(None);
static GOOGLE_CANCELLED: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// The `redirect_uri` of Google's consent page: the core's one-shot listener on 127.0.0.1. None for anything else.
pub fn loopback_of(url: &str) -> Option<String> {
    let q = url.split_once('?')?.1;
    let v = q.split('&').find_map(|kv| kv.strip_prefix("redirect_uri="))?;
    let v = v.replace("%3A", ":").replace("%3a", ":").replace("%2F", "/").replace("%2f", "/");
    let rest = v.strip_prefix("http://127.0.0.1:")?;
    (!rest.is_empty() && rest.chars().all(|c| c.is_ascii_digit())).then_some(v)
}

/// G1 Cancel: a redirect with a wrong state ends the listener (the core then answers bad_callback, read as cancelled).
pub fn cancel_google() {
    GOOGLE_CANCELLED.store(true, std::sync::atomic::Ordering::SeqCst);
    let addr = GOOGLE_WAIT.lock().ok().and_then(|g| g.clone());
    if let Some(a) = addr.as_deref().and_then(|a| a.strip_prefix("http://")) {
        if let Ok(mut c) = std::net::TcpStream::connect(a) {
            let _ = c.write_all(b"GET /?state=cancelled HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n");
        }
    }
}

/// G1: Continue with Google. The sign-in in the browser, then op google with the ID token. Answers like `run`;
/// `{"ok": false, "cancelled": true}` after Cancel, `error.key` `google.error.<why>` when Google did not finish.
pub fn google(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, hint: Option<String>) -> Result<Value, String> {
    let Some((id, secret)) = crate::gcal::client() else {
        return Ok(json!({ "ok": false, "error": { "key": "google.error.no_client", "args": {}, "type": "", "status": 0 } }));
    };
    GOOGLE_CANCELLED.store(false, std::sync::atomic::Ordering::SeqCst);
    let input = json!({ "client": { "client_id": id, "client_secret": secret }, "hint": hint });
    let mut open_err = None;
    let r = crate::gcal::run_core(crate::gcal::core_cmd(python, core, data, "idtoken"), &input, |v| {
        if let Some(u) = v.get("open").and_then(|u| u.as_str()) {
            if let Ok(mut g) = GOOGLE_WAIT.lock() {
                *g = loopback_of(u);
            }
            if let Err(e) = crate::gcal::open_browser(u) {
                open_err = Some(e);
            }
        }
    });
    if let Ok(mut g) = GOOGLE_WAIT.lock() {
        *g = None;
    }
    let r = r?;
    if let Some(e) = open_err {
        return Err(e);
    }
    if GOOGLE_CANCELLED.swap(false, std::sync::atomic::Ordering::SeqCst) && r.get("ok").and_then(|b| b.as_bool()) != Some(true) {
        return Ok(json!({ "ok": false, "cancelled": true }));
    }
    let token = match r.get("id_token").and_then(|t| t.as_str()).filter(|t| !t.is_empty()) {
        Some(t) if r.get("ok").and_then(|b| b.as_bool()) == Some(true) => t.to_string(),
        _ => {
            let why = r.get("error").and_then(|e| e.as_str()).filter(|w| w.chars().all(|c| c.is_ascii_lowercase() || c == '_')).unwrap_or("exchange_failed");
            return Ok(json!({ "ok": false, "error": { "key": format!("google.error.{why}"), "args": {}, "type": "", "status": 0 } }));
        }
    };
    run_inner(python, core, data, line, version, &json!({ "op": "google", "id_token": token }), true)
}


/// W15 (parity G6): what the Console window does with a navigation (PacenoteServer.consoleNavigation): pages of the
/// line's console stay in it, any other web or mail link opens in the browser, anything else is dropped.
#[derive(Debug, PartialEq)]
pub enum ConsoleNav {
    Allow,
    Browser,
    Ignore,
}

pub fn console_nav(url: &str, console: &str) -> ConsoleNav {
    let host = |u: &str| u.split_once("://").map(|(_, r)| r.split(['/', '?', '#']).next().unwrap_or("").split('@').next_back().unwrap_or("").to_ascii_lowercase());
    let scheme = url.split_once(':').map(|(s, _)| s.to_ascii_lowercase()).unwrap_or_default();
    if scheme == "about" {
        return ConsoleNav::Allow;
    }
    if scheme == "https" && !console.is_empty() && host(url) == host(console) {
        return ConsoleNav::Allow;
    }
    if ["https", "http", "mailto"].contains(&scheme.as_str()) {
        ConsoleNav::Browser
    } else {
        ConsoleNav::Ignore
    }
}

pub fn session_target(identifier: &str) -> String {
    format!("{identifier}/pacenote_session")
}

/// The request as the core gets it: the page's fields, with the saved session and this computer's name added. A
/// `session` the page sends is never trusted (it is replaced or removed).
pub fn request(page: &Value, session: Option<&Value>, device_name: &str) -> Result<Value, String> {
    request_from(page, session, device_name, false)
}

/// `internal`: a request the shell itself built (G1 op google with the ID token), never one from the page.
fn request_from(page: &Value, session: Option<&Value>, device_name: &str, internal: bool) -> Result<Value, String> {
    let mut r = page.as_object().cloned().ok_or("bad request")?;
    let op = r.get("op").and_then(|v| v.as_str()).unwrap_or("");
    if !OPS.contains(&op) && !(internal && op == "google") {
        return Err(format!("unknown account request: {op}"));
    }
    r.remove("session");
    if let Some(s) = session {
        r.insert("session".into(), s.clone());
    }
    r.insert("device_name".into(), json!(device_name));
    Ok(Value::Object(r))
}

/// A new sign-in's session, taken out of the answer: only that one carries a refresh token (session.rs keeps the rest).
/// The other answers go on to `session::settle`, which takes their session part out.
pub fn outcome(mut answer: Value) -> (Option<Value>, Value) {
    let new = answer["session"]["refresh_token"].as_str().is_some_and(|t| !t.is_empty()) && answer["ended"] != true;
    let s = if new { answer.as_object_mut().and_then(|o| o.remove("session")) } else { None };
    (s, answer)
}

/// `python -m livetips_m0.pn_account --api <line server> --keys <variant keys> --app-version <v>`, nothing else.
pub fn command(python: &Path, core: &Path, data: &Path, api: &str, keys: &Value, version: &str) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.pn_account", "--api", api, "--keys"]).arg(keys.to_string()).args(["--app-version", version]);
    c.current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").env("PYTHONDONTWRITEBYTECODE", "1");
    c.stdin(Stdio::piped());
    c
}

/// Runs one request through the core and applies its answer to the saved session.
pub fn run(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, page: &Value) -> Result<Value, String> {
    run_inner(python, core, data, line, version, page, false)
}

fn run_inner(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, page: &Value, internal: bool) -> Result<Value, String> {
    let op = page.get("op").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let ctx = session::Ctx { python, core, data, line, version };
    let (mut answer, step) = one(&ctx, &op, page, internal)?;
    if op == "status" && !step.ended && session::moved_on(line, &step) {
        answer = one(&ctx, &op, page, internal)?.0; // signed in or out while it ran: the page gets the account of now
    }
    // G7 (D45): the signed analytics policy of the organizations goes to every analytics child of this run
    if answer.get("ended").and_then(|v| v.as_bool()) == Some(true) {
        crate::analytics::remember_policy(&json!({}));
    } else if let Some(r) = answer.get("rights") {
        crate::analytics::remember_policy(r);
    }
    Ok(answer)
}

fn one(ctx: &session::Ctx, op: &str, page: &Value, internal: bool) -> Result<(Value, session::Step), String> {
    let line = ctx.line;
    let (mut step, saved) = session::begin(line)?;
    // W15 (G2): with the Windows Hello lock on, the saved session waits until it is unlocked in this run
    if crate::hello::waits(op, crate::hello::lock_on(&line.credential_target), crate::hello::unlocked(), saved.is_some()) {
        let email = saved.as_ref().and_then(|v| v["email"].as_str()).unwrap_or_default();
        return Ok((json!({ "ok": false, "locked": true, "email": email }), step));
    }
    let name = std::env::var("COMPUTERNAME").unwrap_or_default();
    let mut req = request_from(page, saved.as_ref(), &name, internal)?;
    if op == "console_handoff" {
        req["console"] = json!(line.console); // only the line's own console host is ever opened
    }
    let keys = serde_json::to_value(&line.entitlement_keys).unwrap_or_default();
    let cmd = command(ctx.python, ctx.core, ctx.data, &line.api, &keys, ctx.version);
    let answer = session::run(ctx, "account", cmd, &req, &mut step, |_| {})?;
    let (signed_in, answer) = outcome(answer);
    if let Some(s) = signed_in {
        session::sign_in(line, &s)?;
        if !crate::hello::uses_session(op) {
            crate::hello::set_unlocked(true); // a new sign-in (password, code, Google) is proof too
        }
    } else if op == "logout" {
        session::sign_out(line, &step)?;
    }
    Ok((session::settle(line, &step, answer), step))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_console_keeps_its_own_pages_and_sends_the_rest_to_the_browser() {
        let c = "https://pacenote-admin.bodco.pm";
        assert_eq!(console_nav("https://pacenote-admin.bodco.pm/org/1", c), ConsoleNav::Allow);
        assert_eq!(console_nav("about:blank", c), ConsoleNav::Allow);
        assert_eq!(console_nav("https://pacenote-admin.bodco.pm.evil.example.org/", c), ConsoleNav::Browser);
        assert_eq!(console_nav("https://evil.example.org/?u=https://pacenote-admin.bodco.pm", c), ConsoleNav::Browser);
        assert_eq!(console_nav("https://mike@pacenote-admin.bodco.pm/", c), ConsoleNav::Allow);
        assert_eq!(console_nav("http://pacenote-admin.bodco.pm/", c), ConsoleNav::Browser, "the console is https only");
        assert_eq!(console_nav("mailto:emily@example.com", c), ConsoleNav::Browser);
        assert_eq!(console_nav("file:///C:/Windows", c), ConsoleNav::Ignore);
        assert_eq!(console_nav("https://pacenote-admin.bodco.pm/", ""), ConsoleNav::Browser, "a line without a console");
    }

    #[test]
    fn the_page_never_sets_the_session_and_only_known_requests_run() {
        let r = request(&json!({"op": "status", "session": {"refresh_token": "forged"}}), None, "MIKE-PC").unwrap();
        assert!(r.get("session").is_none());
        assert_eq!(r["device_name"], "MIKE-PC");
        let r = request(&json!({"op": "status", "session": {"email": "emily@example.com"}}), Some(&json!({"email": "mike@example.com", "access": "shell"})), "").unwrap();
        assert_eq!(r["session"]["email"], "mike@example.com");
        assert!(request(&json!({"op": "refresh"}), None, "").is_err(), "the refresh is the shell's own");
        assert!(request(&json!({"op": "drop_tables"}), None, "").is_err());
        assert!(request(&json!("login"), None, "").is_err());
    }

    #[test]
    fn only_a_sign_in_brings_a_new_session_and_it_leaves_the_answer() {
        let (s, a) = outcome(json!({"ok": true, "session": {"refresh_token": "pnr_2", "email": "mike@example.com"}, "account": {}}));
        assert_eq!(s.unwrap()["refresh_token"], "pnr_2");
        assert!(a.get("session").is_none() && a["ok"] == true);
        assert!(outcome(json!({"ok": true, "session": {"email": "mike@example.com", "access": "shell"}})).0.is_none());
        assert!(outcome(json!({"ok": true, "session": {"refresh_token": ""}})).0.is_none());
        assert!(outcome(json!({"ok": false, "error": {"key": "account.err.network"}})).0.is_none());
        assert!(outcome(json!({"ok": true, "ended": true, "session": {"refresh_token": "pnr_3"}})).0.is_none());
    }

    #[test]
    fn google_starts_only_in_the_shell_and_cancel_finds_only_the_loopback() {
        // the page cannot send op google (its ID token comes from the shell's own sign-in), only the link password
        assert!(request(&json!({"op": "google", "id_token": "a.b.c"}), None, "").is_err());
        assert!(request_from(&json!({"op": "google", "id_token": "a.b.c"}), None, "", true).is_ok());
        assert_eq!(request(&json!({"op": "google_link", "link_id": "lk-1"}), None, "").unwrap()["link_id"], "lk-1");
        let u = "https://accounts.google.com/o/oauth2/v2/auth?client_id=c&redirect_uri=http%3A%2F%2F127.0.0.1%3A50123&scope=openid";
        assert_eq!(loopback_of(u).as_deref(), Some("http://127.0.0.1:50123"));
        assert_eq!(loopback_of("https://accounts.google.com/x?redirect_uri=http%3A%2F%2Fevil.example%3A80"), None);
        assert_eq!(loopback_of("https://accounts.google.com/x?redirect_uri=http%3A%2F%2F127.0.0.1%3A1%2Fpath"), None);
        assert_eq!(loopback_of("https://accounts.google.com/x"), None);
    }

    #[test]
    fn the_target_is_per_line() {
        assert_eq!(session_target("Pacenote Dev"), "Pacenote Dev/pacenote_session");
        assert_ne!(session_target("Pacenote Dev"), crate::secret::target("Pacenote Dev"));
    }
}
