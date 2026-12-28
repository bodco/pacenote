//! Prepare my call from the phone (PB-453, parity H21 and H22; the Mac's LiveTips/PhonePrepSync.swift). This PC asks
//! the server for the phone's preparation requests, claims one with its device id, prepares it through the same run as
//! Prepare (`run_prep`, one preparation at a time: a running one answers `busy`), lets the phone calendar sync upload
//! the sheet and tells the server complete or failed with a code. The rules, the bodies and the codes are the core's
//! (`livetips_m0.phone_prep`); this file holds the gates, the order of one pass and the wait between passes.
//!
//! Nothing runs signed out, during a live call, without a device id or with Show my calls on the phone off for this
//! account: those are checked here before any core starts, so a PC that does not use the phone spends nothing. The
//! poll's `server_preps` (H22) stay in memory; the page asks `pn_phone_prep_notices` which rows show "A preparation
//! from the phone exists" with Open. Log lines carry statuses only, never a title, a link or an error text.
use serde_json::{json, Value};
use std::path::Path;
use std::sync::atomic::Ordering;
use std::sync::Mutex;
use tauri::{AppHandle, Emitter, Manager};

pub const MODULE: &str = "livetips_m0.phone_prep";
/// The wait while a gate is closed (the core's state says the wait after a poll).
pub const GATED_S: u64 = 10;
const MIN_S: u64 = 5;
const MAX_S: u64 = 600;

/// The preparations the server made from the phone (PB-365), from the last good poll: ids and a time only.
static PREPS: Mutex<Option<Value>> = Mutex::new(None);

fn lock<T>(m: &'static Mutex<T>) -> std::sync::MutexGuard<'static, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

/// The list the page's notices are made from (an empty list when none).
pub fn preps() -> Value {
    lock(&PREPS).clone().filter(|v| v.is_array()).unwrap_or_else(|| json!([]))
}

/// Keeps a new list; true when it changed.
pub fn set_preps(v: Value) -> bool {
    let mut g = lock(&PREPS);
    let v = if v.is_array() { v } else { json!([]) };
    if g.as_ref() == Some(&v) {
        return false;
    }
    *g = Some(v);
    true
}

/// Show my calls on the phone, for this account (calendar_share's `phone.enabled`, off until turned on).
pub fn phone_on(data: &Path, email: &str) -> bool {
    let Ok(t) = std::fs::read_to_string(data.join("state").join("calendar-share.json")) else { return false };
    let v: Value = serde_json::from_str(&t).unwrap_or_default();
    let me = email.trim().to_lowercase();
    !me.is_empty() && v["phone"]["enabled"][me.as_str()] == json!(true)
}

/// Any account of this PC with the phone switch on (read before the session, so an unused switch costs one file read).
pub fn any_phone_on(data: &Path) -> bool {
    let Ok(t) = std::fs::read_to_string(data.join("state").join("calendar-share.json")) else { return false };
    let v: Value = serde_json::from_str(&t).unwrap_or_default();
    v["phone"]["enabled"].as_object().is_some_and(|o| o.values().any(|x| *x == json!(true)))
}

/// The gates of a pass (PhonePrep.mayPoll, and on Windows the phone switch).
#[derive(Clone, Copy, Debug, Default)]
pub struct Gate {
    pub signed_in: bool,
    pub call_on: bool,
    pub device: bool,
    pub phone_on: bool,
}

pub fn may_poll(g: &Gate) -> bool {
    g.signed_in && !g.call_on && g.device && g.phone_on
}

/// What a pass needs from the app (fakes in the tests).
pub trait Shell {
    /// One core step of `MODULE` with the saved session.
    fn step(&mut self, op: &str, args: Value) -> Result<Value, String>;
    /// The calendar rows of the phone's 7-day window, or an empty list when they cannot be read.
    fn events(&mut self) -> Value;
    /// A preparation with these arguments: `{"prepared": true}` or `{"prepared": false, "cause": ...}` (`busy` when
    /// another preparation or a call holds the slot).
    fn prepare(&mut self, args: &Value) -> Value;
    /// The phone calendar sync after a preparation (it uploads the new sheet).
    fn sync(&mut self);
    fn log(&mut self, line: &str);
    fn preps_changed(&mut self);
}

fn logs(sh: &mut impl Shell, a: &Value) {
    for l in a["log"].as_array().into_iter().flatten().filter_map(|l| l.as_str()) {
        sh.log(&format!("phone prep: {l}"));
    }
}

/// One pass: poll, then the first request this PC may take: claim, prepare, report. A lost claim ends quietly; one
/// request a pass (the next comes 10 s later), so no request stays claimed while another one prepares. Returns the
/// seconds until the next pass.
pub fn pass(state: &mut Value, sh: &mut impl Shell) -> u64 {
    let a = match sh.step("poll", json!({ "state": state.clone() })) {
        Ok(a) if a["ok"] == json!(true) => a,
        Ok(a) => {
            sh.log(&format!("phone prep: poll {}", if a["signed_in"] == json!(false) { "signed out" } else if a["offline"] == json!(true) { "offline" } else { "refused" }));
            return 60;
        }
        Err(_) => {
            sh.log("phone prep: poll did not run");
            return 60;
        }
    };
    logs(sh, &a);
    if a["state"].is_object() {
        *state = a["state"].clone();
    }
    if !a["server_preps"].is_null() && set_preps(a["server_preps"].clone()) {
        sh.preps_changed();
    }
    let delay = state["delay"].as_u64().unwrap_or(GATED_S).clamp(MIN_S, MAX_S);
    let Some(c) = a["candidates"].as_array().and_then(|l| l.first()).cloned() else { return delay };
    let events = sh.events();
    let r = match sh.step("claim", json!({ "id": c["id"], "event_key": c["event_key"], "state": state.clone(), "events": events })) {
        Ok(r) if r["ok"] == json!(true) => r,
        _ => {
            sh.log("phone prep: claim did not run");
            return delay;
        }
    };
    logs(sh, &r);
    if r["state"].is_object() {
        *state = r["state"].clone();
    }
    if r["claim"] != json!("won") {
        return delay;
    }
    let mut report = if r["args"].is_null() {
        json!({ "outcome": "no_event" })
    } else {
        let p = sh.prepare(&r["args"]);
        if p["prepared"] == json!(true) {
            sh.sync();
            json!({ "outcome": "prepared", "event_key": c["event_key"], "sheet_before": r["sheet_before"] })
        } else if p["cause"] == json!("busy") {
            json!({ "outcome": "busy" })
        } else {
            json!({ "outcome": "failed", "cause": p["cause"] })
        }
    };
    report["id"] = c["id"].clone();
    match sh.step("report", report) {
        Ok(x) => logs(sh, &x),
        Err(_) => sh.log("phone prep: report did not run"),
    }
    delay
}

// ------------------------------------------------------------------ the app's side

struct App<'a> {
    app: &'a AppHandle,
    core: &'a crate::sidecar::Core,
    data: &'a Path,
    version: &'a str,
}

impl Shell for App<'_> {
    fn step(&mut self, op: &str, args: Value) -> Result<Value, String> {
        crate::server::shell_run(&self.core.python, &self.core.root, self.data, &crate::line::current(), self.version, MODULE, op, &args)
    }
    fn events(&mut self) -> Value {
        crate::gcal::events_for_share(&self.core.python, &self.core.root, self.data).unwrap_or_else(|| json!([]))
    }
    fn prepare(&mut self, args: &Value) -> Value {
        // a live call or a preparation already running: this one does not start (the server hears `busy`)
        if crate::call_live(self.app) {
            return json!({ "prepared": false, "cause": "busy" });
        }
        let slot = self.app.state::<crate::Prepping>().0.clone();
        if slot.swap(true, Ordering::SeqCst) {
            return json!({ "prepared": false, "cause": "busy" });
        }
        let out = crate::run_prep(self.app, self.app.state::<crate::Bundled>().0.clone(), args);
        slot.store(false, Ordering::SeqCst);
        match out {
            Ok(v) => json!({ "prepared": v["prepared"] == json!(true), "cause": v["cause"] }),
            Err(_) => json!({ "prepared": false, "cause": "other" }),
        }
    }
    fn sync(&mut self) {
        if let Err(_e) = crate::server::calendar_sync(&self.core.python, &self.core.root, self.data, &crate::line::current(), self.version, "sync") {
            crate::tips::log_window(self.data, "phone prep: calendar sync did not run");
        }
    }
    fn log(&mut self, line: &str) {
        crate::tips::log_window(self.data, line);
    }
    fn preps_changed(&mut self) {
        let _ = self.app.emit("pn://phone-preps", ());
    }
}

/// The gates now, and the account they are for.
fn gate(app: &AppHandle, data: &Path) -> (Gate, String) {
    // no account of this PC shows its calls on the phone: no session read at all
    if !any_phone_on(data) {
        return (Gate::default(), String::new());
    }
    let l = crate::line::current();
    let saved = crate::session::begin(&l).ok().and_then(|(_, s)| s);
    let email = saved.as_ref().and_then(|s| s["email"].as_str()).unwrap_or("").to_string();
    let device = saved.as_ref().and_then(|s| s["device_id"].as_str()).is_some_and(|d| !d.is_empty());
    let locked = crate::hello::lock_on(&l.credential_target) && !crate::hello::unlocked();
    let g = Gate { signed_in: saved.is_some() && !locked, call_on: crate::call_live(app), device, phone_on: phone_on(data, &email) };
    (g, email.to_lowercase())
}

/// The worker while the app runs: a pass when every gate is open, else the same short wait again.
pub fn start_worker(app: AppHandle, core: crate::sidecar::Core, data: std::path::PathBuf, version: String) {
    std::thread::spawn(move || {
        let mut state = Value::Null;
        let mut account = String::new();
        let mut wait = GATED_S;
        loop {
            std::thread::sleep(std::time::Duration::from_secs(wait));
            let (g, who) = gate(&app, &data);
            if who != account {
                // another account: its own state, and no notice of the last one
                state = Value::Null;
                account = who;
                if set_preps(json!([])) {
                    let _ = app.emit("pn://phone-preps", ());
                }
            }
            if !may_poll(&g) {
                wait = GATED_S;
                continue;
            }
            let mut sh = App { app: &app, core: &core, data: &data, version: &version };
            wait = pass(&mut state, &mut sh);
        }
    });
}

/// The phone app's page (`<server>/m/#/event/<64 hex>` or `#/call/<uuid>`) of this line's server, nothing else.
pub fn open_ok(url: &str, api: &str) -> bool {
    let base = api.trim_end_matches('/');
    let Some(rest) = url.strip_prefix(&format!("{base}/m/#/")) else { return false };
    if !url.starts_with("https://") {
        return false;
    }
    if let Some(k) = rest.strip_prefix("event/") {
        return k.len() == 64 && k.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b));
    }
    if let Some(c) = rest.strip_prefix("call/") {
        let parts: Vec<&str> = c.split('-').collect();
        let lens = [8, 4, 4, 4, 12];
        return parts.len() == 5 && parts.iter().zip(lens).all(|(p, n)| p.len() == n && p.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)));
    }
    false
}

/// H22: which of the page's items (Up next rows, a call page) show "A preparation from the phone exists", with the
/// address Open goes to. No core starts while the server made nothing (always, until its P4 switch is on).
#[tauri::command]
pub async fn pn_phone_prep_notices(app: AppHandle, items: Value) -> Result<Value, String> {
    let preps = preps();
    if preps.as_array().is_none_or(|l| l.is_empty()) || !items.is_array() {
        return Ok(json!({}));
    }
    let core = crate::sidecar::probe_here(app.state::<crate::Bundled>().0.clone())?;
    let data = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
    let version = app.package_info().version.to_string();
    tauri::async_runtime::spawn_blocking(move || {
        let r = crate::server::shell_run(&core.python, &core.root, &data, &crate::line::current(), &version, MODULE, "notices",
            &json!({ "server_preps": preps, "items": items }))?;
        Ok(r.get("notices").cloned().filter(|n| n.is_object()).unwrap_or_else(|| json!({})))
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Open: the phone app's page of that call in the browser. Nothing is copied into this PC's sheet.
#[tauri::command]
pub fn pn_phone_prep_open(url: String) -> Result<(), String> {
    if !open_ok(&url, &crate::line::current().api) {
        return Err("Not a page of the phone app".into());
    }
    crate::gcal::open_url(&url)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::VecDeque;

    #[derive(Default)]
    struct Fake {
        answers: VecDeque<Value>,
        steps: Vec<(String, Value)>,
        prepared: Vec<Value>,
        prepare_answer: Value,
        synced: usize,
        logs: Vec<String>,
        changed: usize,
    }

    impl Shell for Fake {
        fn step(&mut self, op: &str, args: Value) -> Result<Value, String> {
            self.steps.push((op.to_string(), args));
            self.answers.pop_front().ok_or_else(|| "no answer".to_string())
        }
        fn events(&mut self) -> Value {
            json!([{ "uid": "u1" }])
        }
        fn prepare(&mut self, args: &Value) -> Value {
            self.prepared.push(args.clone());
            self.prepare_answer.clone()
        }
        fn sync(&mut self) {
            self.synced += 1;
        }
        fn log(&mut self, line: &str) {
            self.logs.push(line.to_string());
        }
        fn preps_changed(&mut self) {
            self.changed += 1;
        }
    }

    fn poll(cands: Value) -> Value {
        // null: keeps the list another test may be checking (the list is one for the app)
        json!({ "ok": true, "state": { "seen": [], "delay": 15 }, "candidates": cands, "server_preps": null })
    }

    fn ops(f: &Fake) -> Vec<&str> {
        f.steps.iter().map(|(o, _)| o.as_str()).collect()
    }

    #[test]
    fn nothing_runs_signed_out_in_a_call_without_a_device_or_with_the_phone_off() {
        let open = Gate { signed_in: true, call_on: false, device: true, phone_on: true };
        assert!(may_poll(&open));
        assert!(!may_poll(&Gate { signed_in: false, ..open }));
        assert!(!may_poll(&Gate { call_on: true, ..open }));
        assert!(!may_poll(&Gate { device: false, ..open }));
        assert!(!may_poll(&Gate { phone_on: false, ..open }));
    }

    #[test]
    fn the_phone_switch_is_this_accounts_and_off_until_turned_on() {
        let d = std::env::temp_dir().join(format!("pn-phoneprep-{}", std::process::id()));
        std::fs::create_dir_all(d.join("state")).unwrap();
        assert!(!phone_on(&d, "mike@example.com") && !any_phone_on(&d));
        std::fs::write(d.join("state").join("calendar-share.json"), r#"{"phone":{"enabled":{"mike@example.com":true}}}"#).unwrap();
        assert!(phone_on(&d, "Mike@Example.com") && !phone_on(&d, "emily@example.com") && !phone_on(&d, ""));
        assert!(any_phone_on(&d));
        std::fs::write(d.join("state").join("calendar-share.json"), r#"{"team":{"calendars":{"mike@example.com":["g:x"]}}}"#).unwrap();
        assert!(!phone_on(&d, "mike@example.com") && !any_phone_on(&d));
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn a_won_claim_prepares_once_syncs_and_reports_complete() {
        let mut f = Fake { prepare_answer: json!({ "prepared": true }), ..Default::default() };
        f.answers.extend([
            poll(json!([{ "id": "r1", "event_key": "k" }])),
            json!({ "ok": true, "claim": "won", "state": { "seen": ["r1"], "delay": 15 }, "args": { "title": "Pricing" }, "sheet_before": "h0" }),
            json!({ "ok": true, "sent": "complete", "log": [] }),
        ]);
        let mut st = Value::Null;
        assert_eq!(pass(&mut st, &mut f), 15);
        assert_eq!(ops(&f), ["poll", "claim", "report"]);
        assert_eq!(f.prepared, vec![json!({ "title": "Pricing" })]);
        assert_eq!(f.synced, 1);
        assert_eq!(f.steps[1].1["events"], json!([{ "uid": "u1" }]));
        assert_eq!(f.steps[2].1, json!({ "id": "r1", "outcome": "prepared", "event_key": "k", "sheet_before": "h0" }));
        assert_eq!(st["seen"], json!(["r1"]));
    }

    #[test]
    fn a_lost_or_undecided_claim_prepares_nothing_and_reports_nothing() {
        for claim in ["lost", "unreachable", "none"] {
            let mut f = Fake::default();
            f.answers.extend([poll(json!([{ "id": "r1", "event_key": "k" }])), json!({ "ok": true, "claim": claim, "state": { "seen": [] } })]);
            pass(&mut Value::Null, &mut f);
            assert_eq!(ops(&f), ["poll", "claim"], "{claim}");
            assert!(f.prepared.is_empty() && f.synced == 0, "{claim}");
        }
    }

    #[test]
    fn a_busy_slot_a_failure_or_a_missing_event_is_reported_with_its_code() {
        let cases = [
            (json!({ "prepared": false, "cause": "busy" }), json!({ "id": "r1", "outcome": "busy" })),
            (json!({ "prepared": false, "cause": "quota" }), json!({ "id": "r1", "outcome": "failed", "cause": "quota" })),
        ];
        for (answer, want) in cases {
            let mut f = Fake { prepare_answer: answer, ..Default::default() };
            f.answers.extend([
                poll(json!([{ "id": "r1", "event_key": "k" }])),
                json!({ "ok": true, "claim": "won", "args": { "title": "Pricing" } }),
                json!({ "ok": true }),
            ]);
            pass(&mut Value::Null, &mut f);
            assert_eq!(f.steps[2].1, want);
            assert_eq!(f.synced, 0);
        }
        let mut f = Fake::default();
        f.answers.extend([poll(json!([{ "id": "r1", "event_key": "k" }])), json!({ "ok": true, "claim": "won", "args": null }), json!({ "ok": true })]);
        pass(&mut Value::Null, &mut f);
        assert!(f.prepared.is_empty());
        assert_eq!(f.steps[2].1, json!({ "id": "r1", "outcome": "no_event" }));
    }

    #[test]
    fn no_request_no_claim_and_a_failed_poll_waits_a_minute() {
        let mut f = Fake::default();
        f.answers.push_back(poll(json!([])));
        assert_eq!(pass(&mut Value::Null, &mut f), 15);
        assert_eq!(ops(&f), ["poll"]);
        let mut f = Fake::default();
        f.answers.push_back(json!({ "ok": false, "signed_in": false }));
        assert_eq!(pass(&mut Value::Null, &mut f), 60);
        assert_eq!(f.logs, ["phone prep: poll signed out"]);
        let mut f = Fake::default();
        assert_eq!(pass(&mut Value::Null, &mut f), 60);
    }

    #[test]
    fn the_server_preps_are_kept_and_a_change_is_told() {
        let mut f = Fake::default();
        let mut p = poll(json!([]));
        p["server_preps"] = json!([{ "event_key": "k", "call_id": null, "made_at": null }]);
        f.answers.push_back(p.clone());
        pass(&mut Value::Null, &mut f);
        assert_eq!(preps(), p["server_preps"]);
        f.answers.push_back(p);
        pass(&mut Value::Null, &mut f);
        assert_eq!(f.changed, 1);
        let mut kept = poll(json!([]));
        kept["server_preps"] = Value::Null; // a failed poll keeps what was known
        f.answers.push_back(kept);
        pass(&mut Value::Null, &mut f);
        assert_eq!(preps().as_array().map(|a| a.len()), Some(1));
        set_preps(json!([]));
    }

    #[test]
    fn open_goes_only_to_the_phone_app_of_this_lines_server() {
        let api = "https://api.example.test";
        let key = "a".repeat(64);
        assert!(open_ok(&format!("{api}/m/#/event/{key}"), api));
        assert!(open_ok(&format!("{api}/m/#/call/6f9619ff-8b86-d011-b42d-00c04fc964ff"), "https://api.example.test/"));
        assert!(!open_ok(&format!("https://evil.example/m/#/event/{key}"), api));
        assert!(!open_ok(&format!("{api}/m/#/event/short"), api));
        assert!(!open_ok(&format!("{api}/m/#/call/not-a-uuid"), api));
        assert!(!open_ok(&format!("{api}/m/#/event/{key}?x"), api));
        assert!(!open_ok(&format!("http://api.example.test/m/#/event/{key}"), "http://api.example.test"));
    }
}
