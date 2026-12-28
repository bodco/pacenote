//! PB-445: sign-in is required, as on the Mac (PB-443, `LiveTipsCore/WindowGate.swift`, `LiveTips/SignInGate.swift`).
//! Signed out, nothing with calls, tasks, search, projects, people, preparations or settings opens, whatever asked for
//! it: a button, a `pacenote://` link, a shortcut, a tray item, a notification or a second start.
//!
//! The gate stands in the shell, not only in the page: every command goes through `timed_commands` in `lib.rs`, which
//! asks `lets` first, and a command that is not on `OPEN_SIGNED_OUT` answers `SIGNED_OUT` while the gate is closed.
//! - A live call is never cut: its window, tips, strip and shortcuts work signed out; the gate applies after it.
//! - Signed in means a saved session in Credential Manager (and, with the Windows Hello lock on, unlocked in this run).
//!   Offline with a saved session the app opens as before: nobody is locked out by a network failure.
//! - A line with no account server (`api` empty, a developer build) is never closed.
//! - Sign out and a session the server ended (`session.rs` deletes the entry) wake `signin_watch` in lib.rs, which
//!   tells the page (`pn://signin-gate`) and closes every other window (`CLOSE_SIGNED_OUT`: the console, the Pacenote
//!   browser, the tips window with its after-call screen and the call strip). The end of a call wakes it too (`wake`).
//!   Local files are never touched here.
//! - A first run has no speech engine yet, and the account steps run on its Python: `pn_setup` stays open, so the
//!   sign-in screen installs the engine first.
//! - A `pacenote://` link that came signed out waits for the sign-in (`KEEP_FOR_S`), then opens once.
//!
//! Memory and Credential Manager only: the cached answer is read again after every change of the saved session.
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Condvar, Mutex};
use std::time::{Duration, Instant};

/// The answer of a command the gate refused (the page names it with the i18n key of the same name).
pub const SIGNED_OUT: &str = "account.signedOut";

/// How long an asked window (a `pacenote://` link) waits for the sign-in, as WindowGate.keepFor on the Mac.
pub const KEEP_FOR_S: u64 = 180;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Decision {
    Open,
    /// The saved session could not be read yet (Credential Manager did not answer): nothing with calls opens.
    Wait,
    SignIn,
}

impl Decision {
    pub fn as_str(self) -> &'static str {
        match self {
            Decision::Open => "open",
            Decision::Wait => "wait",
            Decision::SignIn => "signIn",
        }
    }
}

/// What happens to a request asked while the gate did not open (WindowGate.Pending).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Pending {
    Run,
    Hold,
    Drop,
}

/// WindowGate.decide: a live call is never cut; before the session is read nothing opens; signed out, or with a
/// required two-factor setup, the sign-in screen comes instead.
pub fn decide(session_known: bool, signed_in: bool, two_factor_setup: bool, call_live: bool) -> Decision {
    if call_live {
        return Decision::Open;
    }
    if !session_known {
        return Decision::Wait;
    }
    if signed_in && !two_factor_setup {
        Decision::Open
    } else {
        Decision::SignIn
    }
}

/// WindowGate.pending: the asked request once the gate answers again.
pub fn pending(d: Decision, keep_through_sign_in: bool, age_s: u64) -> Pending {
    if age_s > KEEP_FOR_S {
        return Pending::Drop;
    }
    match d {
        Decision::Open => Pending::Run,
        Decision::Wait => Pending::Hold,
        Decision::SignIn if keep_through_sign_in => Pending::Hold,
        Decision::SignIn => Pending::Drop,
    }
}

/// The commands that work signed out, each with its reason. Every other command answers `SIGNED_OUT` while the gate
/// is closed. `Some(ops)`: only these values of the request's `op` (or `req.op`) pass.
pub const OPEN_SIGNED_OUT: &[(&str, Option<&[&str]>, &str)] = &[
    ("pn_signin_gate", None, "the gate itself"),
    ("pn_account", None, "sign in, a new account, the email code, two-step sign-in and the password reset (AC 5); the core refuses the requests that need a session"),
    ("pn_account_google", None, "Continue with Google (AC 5)"),
    ("pn_account_google_cancel", None, "Cancel of Continue with Google (AC 5)"),
    ("pn_account_lock", Some(&["get", "unlock"]), "the Windows Hello unlock of the saved session; turning the lock on or off stays signed in"),
    ("pn_overview", None, "the product name and badge of the sign-in screen: the line and the engine, no calls"),
    ("pn_setup", None, "a first run installs the speech engine on the sign-in screen: the account steps run on its Python (AC 5); no calls"),
    ("pn_set_lang", None, "the language of the sign-in screen and the tray"),
    ("pn_ui_mark", None, "the stall watch's screen marks, no data"),
    ("pn_analytics", Some(&["track"]), "the sign-in events (G7): sign_in, signin_failed, screen_view"),
    ("pn_update_check", None, "the update offer, as on the Mac: version text only"),
    ("pn_update_install", None, "the update install, as on the Mac"),
    ("pn_call_state", None, "null with no call; a live call opens the gate (AC 2)"),
];

/// The windows that close when the gate closes (sign-out, a session the server ended, the end of a call signed out):
/// every window but the main one, which covers itself with the sign-in screen. A live call keeps the gate open, so
/// its tips window and strip stay through the call (AC 2) and close after it.
pub const CLOSE_SIGNED_OUT: &[&str] = &["console", "browser", "tips", "strip"];

/// Whether a command may run now. `op`: the request's `op`, when it has one.
pub fn allowed(cmd: &str, op: Option<&str>, d: Decision) -> bool {
    if d == Decision::Open {
        return true;
    }
    OPEN_SIGNED_OUT.iter().any(|(name, ops, _)| *name == cmd && ops.is_none_or(|ops| op.is_some_and(|o| ops.contains(&o))))
}

/// The `op` of an invoke's arguments: `{"op": ...}` or `{"req": {"op": ...}}`.
pub fn op_of(args: &serde_json::Value) -> Option<&str> {
    args.get("op").and_then(|v| v.as_str()).or_else(|| args.pointer("/req/op").and_then(|v| v.as_str()))
}

// ----- the cached state -----

#[derive(Clone, Copy)]
struct Known {
    /// None: not read yet or Credential Manager failed (Wait).
    signed_in: Option<bool>,
}

static KNOWN: Mutex<Known> = Mutex::new(Known { signed_in: None });
/// Set by every change of the saved session (`session.rs`) and of the Hello unlock: the next question reads again.
static DIRTY: AtomicBool = AtomicBool::new(true);
static CHANGES: AtomicU64 = AtomicU64::new(0);
static WAKE: (Mutex<()>, Condvar) = (Mutex::new(()), Condvar::new());

/// The saved session changed (signed in, signed out, ended by the server, or changed by anything else).
pub fn session_moved() {
    DIRTY.store(true, Ordering::SeqCst);
    CHANGES.fetch_add(1, Ordering::SeqCst);
    WAKE.1.notify_all();
}

fn lock<T>(m: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

/// Signed in for the gate: a line without an account server always is; else a saved session that is not waiting for
/// Windows Hello. Err: Credential Manager did not answer.
fn read(line: &crate::line::Line) -> Result<bool, String> {
    if line.api.trim().is_empty() {
        return Ok(true); // AC 6: a build with no account server still opens
    }
    let saved = crate::session::saved(line)?;
    Ok(saved && (crate::hello::unlocked() || !crate::hello::lock_on(&line.credential_target)))
}

/// The gate now. `call_live`: a call runs in this app (its recorder child is there); asked only when the session
/// alone does not open the gate, so a signed-in command never waits for the call's lock.
pub fn now(line: &crate::line::Line, call_live: impl FnOnce() -> bool) -> Decision {
    let signed_in = {
        let mut k = lock(&KNOWN);
        if DIRTY.swap(false, Ordering::SeqCst) || k.signed_in.is_none() {
            k.signed_in = read(line).ok();
        }
        k.signed_in
    };
    if signed_in == Some(true) {
        return Decision::Open;
    }
    decide(signed_in.is_some(), false, false, call_live())
}

/// Read again at once (the page asks after its own sign-in; the watch on every change).
pub fn fresh(line: &crate::line::Line, call_live: impl FnOnce() -> bool) -> Decision {
    DIRTY.store(true, Ordering::SeqCst);
    now(line, call_live)
}

/// Waits for a change of the session or `every`, whichever comes first.
pub fn wait_change(seen: u64, every: Duration) -> u64 {
    let g = lock(&WAKE.0);
    let start = Instant::now();
    let _ = WAKE.1.wait_timeout_while(g, every, |_| CHANGES.load(Ordering::SeqCst) == seen && start.elapsed() < every);
    CHANGES.load(Ordering::SeqCst)
}

/// Something besides the saved session moved the gate (a call ended): the watch looks again at once.
pub fn wake() {
    CHANGES.fetch_add(1, Ordering::SeqCst);
    WAKE.1.notify_all();
}

pub fn changes() -> u64 {
    CHANGES.load(Ordering::SeqCst)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_decision_is_the_macs_window_gate() {
        // the same table as CoreChecks/WindowGateChecks.swift
        for known in [false, true] {
            for signed in [false, true] {
                for tf in [false, true] {
                    assert_eq!(decide(known, signed, tf, true), Decision::Open, "a live call is never cut");
                }
            }
        }
        assert_eq!(decide(false, true, false, false), Decision::Wait);
        assert_eq!(decide(true, false, false, false), Decision::SignIn);
        assert_eq!(decide(true, true, true, false), Decision::SignIn, "a required two-factor setup");
        assert_eq!(decide(true, true, false, false), Decision::Open);
    }

    #[test]
    fn an_asked_request_runs_once_the_gate_opens_and_a_link_waits_through_the_sign_in() {
        assert_eq!(pending(Decision::Open, false, 0), Pending::Run);
        assert_eq!(pending(Decision::Wait, false, 10), Pending::Hold);
        assert_eq!(pending(Decision::SignIn, false, 10), Pending::Drop);
        assert_eq!(pending(Decision::SignIn, true, 10), Pending::Hold);
        assert_eq!(pending(Decision::Open, true, KEEP_FOR_S + 1), Pending::Drop, "too old");
        assert_eq!(KEEP_FOR_S, crate::links::PENDING_MAX_S);
    }

    /// The command names of `generate_handler!` in lib.rs (the last path part of each).
    fn commands() -> Vec<String> {
        let src = include_str!("lib.rs");
        let at = src.find("tauri::generate_handler![").expect("the handler list");
        let rest = &src[at + "tauri::generate_handler![".len()..];
        let list = &rest[..rest.find(']').expect("the end of the handler list")];
        list.split(',').map(|s| s.trim().rsplit("::").next().unwrap_or("").to_string()).filter(|s| !s.is_empty()).collect()
    }

    #[test]
    fn signed_out_only_the_sign_in_commands_run_and_every_allowed_one_exists() {
        let all = commands();
        assert!(all.len() > 150, "the handler list was read ({} commands)", all.len());
        for (name, _, why) in OPEN_SIGNED_OUT {
            assert!(all.iter().any(|c| c == name), "{name} is allowed signed out but is no command");
            assert!(!why.is_empty());
        }
        // the commands that list or open calls, tasks, search, projects, people, preparations or settings
        for c in ["pn_calls_list", "pn_call_page", "pn_call_notes", "pn_calls_search", "pn_calls_ask", "pn_open_call", "pn_open_call_link", "pn_take_link",
            "pn_register", "pn_stats", "pn_tracker", "pn_tasks", "pn_settings_get", "pn_settings_set", "pn_prepare", "pn_series", "pn_call_start",
            "pn_meeting_offer", "pn_notices", "pn_key_status", "pn_server", "pn_memory", "pn_console_open", "pn_browser", "pn_call_export",
            "pn_play_opened", "pn_google_status", "pn_upnext", "pn_m2_open", "pn_transcribe_start", "pn_continue_offer", "pn_dictionary"] {
            assert!(all.iter().any(|x| x == c), "{c} is a command");
            assert!(!allowed(c, None, Decision::SignIn), "{c} answers signed out");
            assert!(!allowed(c, None, Decision::Wait), "{c} waits for the session");
            assert!(allowed(c, None, Decision::Open));
        }
        // every command that is not on the list is refused: a new command is closed until it is named here
        let open: Vec<&String> = all.iter().filter(|c| allowed(c, Some("track"), Decision::SignIn) || allowed(c, Some("get"), Decision::SignIn)).collect();
        assert_eq!(open.len(), OPEN_SIGNED_OUT.len(), "{open:?}");
        // a first run installs the engine before the sign-in (the account steps run on its Python)
        assert!(allowed("pn_setup", None, Decision::SignIn));
        assert!(!allowed("pn_engine_remove", None, Decision::SignIn));
    }

    #[test]
    fn every_window_but_the_main_one_closes_with_the_gate() {
        for label in ["console", crate::browser::LABEL, "tips", crate::strip::LABEL] {
            assert!(CLOSE_SIGNED_OUT.contains(&label), "{label}");
        }
        assert!(!CLOSE_SIGNED_OUT.contains(&"main"));
    }

    #[test]
    fn a_command_with_ops_passes_only_with_those() {
        assert!(allowed("pn_analytics", Some("track"), Decision::SignIn));
        assert!(!allowed("pn_analytics", Some("consent"), Decision::SignIn));
        assert!(!allowed("pn_analytics", None, Decision::SignIn));
        assert!(allowed("pn_account_lock", Some("unlock"), Decision::SignIn));
        assert!(!allowed("pn_account_lock", Some("set"), Decision::SignIn));
        assert_eq!(op_of(&serde_json::json!({"op": "track"})), Some("track"));
        assert_eq!(op_of(&serde_json::json!({"req": {"op": "login"}})), Some("login"));
        assert_eq!(op_of(&serde_json::json!({"id": "x"})), None);
    }

    #[test]
    fn a_line_without_an_account_server_is_never_closed() {
        let mut l = crate::line::current();
        l.api = String::new();
        assert_eq!(fresh(&l, || false), Decision::Open);
        assert_eq!(fresh(&l, || true), Decision::Open);
    }

    #[test]
    fn a_change_wakes_the_watch() {
        let seen = changes();
        let t = std::thread::spawn(move || wait_change(seen, Duration::from_secs(5)));
        std::thread::sleep(Duration::from_millis(50));
        session_moved();
        assert!(t.join().unwrap() > seen);
        let seen = changes();
        let t = std::thread::spawn(move || wait_change(seen, Duration::from_secs(5)));
        std::thread::sleep(Duration::from_millis(50));
        wake(); // the end of a call
        assert!(t.join().unwrap() > seen);
    }
}
