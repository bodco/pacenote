//! C9: the Google Meet record after a call (the Mac's MeetAfterCall.swift; rules/voices.yaml > meet). The work is the
//! core's `livetips_m0.gmeet` (the Meet API, `<stem>.meet.md`, the voices named in `<stem>.speakers.json`); this file
//! decides when to ask: after a saved call whose calendar event has a Meet link, only with a Google account that
//! allowed the Meet scope (Settings > Google > Allow Meet record), 1.5, 4, 10 and 20 minutes after the end, until
//! Meet's transcript is there. The tries live in this app, as on the Mac: a closed app asks no more, and the call
//! page's Google Meet record reads it later on a click. Logs carry counts only, never names or tokens.

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use tauri::{AppHandle, Emitter, Manager, State};

use crate::gcal;

/// rules/google.yaml > scopes.meet (gcal.EXTRA["meet"] of the core, GoogleScopes.meet on the Mac).
pub const MEET_SCOPE: &str = "https://www.googleapis.com/auth/meetings.space.readonly";
/// Seconds between the tries: 1.5, 4, 10 and 20 minutes after the end (MeetAfterCall.waits).
pub const WAITS: [u64; 4] = [90, 150, 360, 600];
const KEEP: usize = 200;

pub fn has_meet(a: &gcal::Account) -> bool {
    a.scopes.iter().any(|x| x == MEET_SCOPE)
}

/// The calendar event a call was started from, as much as the Meet read needs.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct CallEvent {
    #[serde(default)]
    pub link: Option<String>,
    #[serde(default)]
    pub start_ms: Option<i64>,
    #[serde(default)]
    pub end_ms: Option<i64>,
}

/// "abc-defg-hij" from a meet.google.com link (GoogleEvent.meetCode).
pub fn meet_code(link: &str) -> Option<String> {
    let i = link.find("meet.google.com/")? + "meet.google.com/".len();
    let c: String = link[i..].chars().take(12).collect();
    let b = c.as_bytes();
    let ok = c.len() == 12 && b[3] == b'-' && b[8] == b'-'
        && c.char_indices().all(|(k, ch)| k == 3 || k == 8 || ch.is_ascii_lowercase());
    ok.then_some(c)
}

/// A Zoom or Teams call has no Meet record (MeetAfterCall.schedule's guard).
pub fn is_meet(link: Option<&str>) -> bool {
    link.map(|l| meet_code(l).is_some() || l.contains("meet.google.com")).unwrap_or(false)
}

/// Whether the read after the call is due at all: a Meet link and a Google account with the Meet scope.
pub fn due(ev: &CallEvent, accounts: &[gcal::Account]) -> bool {
    is_meet(ev.link.as_deref()) && accounts.iter().any(has_meet)
}

/// After one try: stop when Meet gave its transcript, or on the last try (the transcript may come later than the
/// participants, so a record without it is asked again).
pub fn done_after(answer: &Value, i: usize) -> bool {
    (answer["found"].as_bool() == Some(true) && answer["transcript"].as_bool() == Some(true)) || i + 1 >= WAITS.len()
}

fn iso(ms: i64) -> Option<String> {
    let secs = ms.div_euclid(1000);
    let days = secs.div_euclid(86400);
    let rem = secs.rem_euclid(86400);
    // civil date from days since 1970 (Howard Hinnant's algorithm)
    let z = days + 719468;
    let era = z.div_euclid(146097);
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + i64::from(m <= 2);
    (0..=9999).contains(&y).then(|| format!("{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}Z", rem / 3600, rem / 60 % 60, rem % 60))
}

/// The core's arguments for one read of `md`. `end` is the later of the event's end and the moment the call ended
/// (MeetAfterCall: max(e.end, Date())).
pub fn args_for(md: &Path, ev: Option<&CallEvent>, ended_ms: Option<i64>, title: &str, lang: &str, data: &Path) -> Vec<String> {
    let mut a = vec!["read".into(), "--transcript".into(), md.display().to_string()];
    if let Some(e) = ev {
        if let Some(l) = e.link.as_deref().filter(|l| l.starts_with("https://")) {
            a.extend(["--link".into(), l.to_string()]);
        }
        if let Some(s) = e.start_ms.and_then(iso) {
            a.extend(["--start".into(), s]);
        }
        let end = match (e.end_ms, ended_ms) {
            (Some(x), Some(y)) => Some(x.max(y)),
            (x, y) => x.or(y),
        };
        if let Some(s) = end.filter(|_| e.start_ms.is_some()).and_then(iso) {
            a.extend(["--end".into(), s]);
        }
    }
    if !title.trim().is_empty() {
        a.extend(["--title".into(), title.trim().to_string()]);
    }
    a.extend(["--lang".into(), if lang == "uk" { "uk" } else { "en" }.into(), "--data".into(), data.display().to_string()]);
    a
}

/// One line for logs/app.log: counts and the outcome only.
pub fn log_line(i: usize, v: &Result<Value, String>) -> String {
    match v {
        Ok(v) if v["found"].as_bool() == Some(true) => format!(
            "meet: try {} found {} participants, {} voices named, transcript {}",
            i + 1, v["participants"].as_u64().unwrap_or(0), v["named"].as_u64().unwrap_or(0), v["transcript"].as_bool().unwrap_or(false)),
        Ok(v) if v["ok"].as_bool() == Some(true) => format!("meet: try {}: {}", i + 1, v["reason"].as_str().unwrap_or("nothing")),
        Ok(v) => format!("meet: try {}: {} {}", i + 1, v["error"].as_str().unwrap_or("error"), v["status"].as_i64().unwrap_or(0)),
        Err(_) => format!("meet: try {}: the core did not answer", i + 1),
    }
}

// --- the calls' events, for the call page's read later ---

fn events_path(data: &Path) -> PathBuf {
    data.join("state").join("meet-events.json")
}

pub fn remember(data: &Path, md: &Path, ev: &CallEvent) {
    let mut m: BTreeMap<String, (u64, CallEvent)> = std::fs::read(events_path(data)).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    let n = m.values().map(|(k, _)| *k).max().unwrap_or(0) + 1;
    m.insert(md.display().to_string(), (n, ev.clone()));
    while m.len() > KEEP {
        let old = m.iter().min_by_key(|(_, (k, _))| *k).map(|(f, _)| f.clone());
        match old {
            Some(f) => { m.remove(&f); }
            None => break,
        }
    }
    let _ = std::fs::create_dir_all(data.join("state"));
    if let Ok(b) = serde_json::to_vec(&m) {
        let _ = std::fs::write(events_path(data), b);
    }
}

pub fn recalled(data: &Path, md: &Path) -> Option<CallEvent> {
    let m: BTreeMap<String, (u64, CallEvent)> = serde_json::from_slice(&std::fs::read(events_path(data)).ok()?).ok()?;
    m.get(&md.display().to_string()).map(|(_, e)| e.clone())
}

// --- running the core ---

fn read(bundled: Option<PathBuf>, args: &[String]) -> Result<Value, String> {
    let client = gcal::client().ok_or("Google sign-in is off in this build")?;
    let core = crate::sidecar::probe_here(bundled)?;
    let data = gcal::data_dir()?;
    let accounts: Vec<gcal::Account> = gcal::load(&data).into_iter().filter(has_meet).collect();
    let req = crate::drive::request(&client, &gcal::with_tokens(accounts));
    let a: Vec<&str> = args.iter().map(String::as_str).collect();
    gcal::run_core(gcal::module_cmd(&core.python, &core.root, &data, "livetips_m0.gmeet", &a), &req, |_| {}).map(crate::drive::clean)
}

fn now_ms() -> i64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis() as i64).unwrap_or(0)
}

/// After a saved call (MeetAfterCall.schedule): nothing without a Meet link and a Meet account; otherwise a thread
/// of its own tries four times and tells the page when the voices got names.
pub fn after_call(app: &AppHandle, data: &Path, md: &Path, ev: Option<CallEvent>, title: &str, lang: &str) {
    let Some(ev) = ev else { return };
    remember(data, md, &ev);
    if gcal::client().is_none() || !due(&ev, &gcal::load(data)) {
        return;
    }
    let args = args_for(md, Some(&ev), Some(now_ms()), title, lang, data);
    let (app, data, md) = (app.clone(), data.to_path_buf(), md.to_path_buf());
    let bundled = app.try_state::<crate::Bundled>().and_then(|b| b.0.clone());
    std::thread::spawn(move || {
        for (i, w) in WAITS.iter().enumerate() {
            std::thread::sleep(std::time::Duration::from_secs(*w));
            let r = read(bundled.clone(), &args);
            crate::tips::log_window(&data, &log_line(i, &r));
            let v = r.unwrap_or(Value::Null);
            if v["found"].as_bool() == Some(true) {
                let _ = app.emit("pn://call-meet", serde_json::json!({ "file": md.display().to_string(), "result": v }));
            }
            if done_after(&v, i) {
                break;
            }
        }
    });
}

/// Settings > Google: Allow Meet record for one account (a second consent with the Meet scope; the calendar and the
/// other groups stay, include_granted_scopes).
#[tauri::command]
pub async fn pn_google_allow_meet(bundled: State<'_, crate::Bundled>, email: Option<String>) -> Result<gcal::AccountView, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || gcal::signin(bundled, email, &["meet"])).await.map_err(|e| e.to_string())?
}

/// The call page's Google Meet record (CallPage.getMeet): the same read on a click, with the call's calendar event when
/// this app remembers it; then `<stem>.meet.md` opens.
#[tauri::command]
pub async fn pn_meet_read(app: AppHandle, bundled: State<'_, crate::Bundled>, id: String, title: Option<String>, lang: Option<String>) -> Result<Value, String> {
    let bundled = bundled.0.clone();
    let md = crate::calls::transcript(&crate::project_dir(&app)?, &id)?;
    let data = gcal::data_dir()?;
    if !gcal::load(&data).iter().any(has_meet) {
        return Ok(serde_json::json!({ "ok": true, "found": false, "reason": "no_account" }));
    }
    let ev = recalled(&data, &md);
    let args = args_for(&md, ev.as_ref(), None, title.as_deref().unwrap_or(""), lang.as_deref().unwrap_or("en"), &data);
    let v = tauri::async_runtime::spawn_blocking(move || read(bundled, &args)).await.map_err(|e| e.to_string())??;
    if let Some(f) = v["file"].as_str().filter(|f| f.ends_with(".meet.md") && Path::new(f).is_file()) {
        let _ = std::process::Command::new("explorer.exe").arg(f).spawn();
    }
    Ok(v)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn acct(scopes: &[&str]) -> gcal::Account {
        gcal::Account { email: "emily@example.com".into(), scopes: scopes.iter().map(|s| s.to_string()).collect(), ..Default::default() }
    }

    #[test]
    fn meet_codes_and_other_links() {
        assert_eq!(meet_code("https://meet.google.com/xyz-abcd-efg?authuser=1").as_deref(), Some("xyz-abcd-efg"));
        assert_eq!(meet_code("https://meet.google.com/lookup/abc"), None);
        assert!(is_meet(Some("https://meet.google.com/lookup/abc")));
        assert!(!is_meet(Some("https://zoom.us/j/1")) && !is_meet(Some("https://teams.microsoft.com/l/x")) && !is_meet(None));
    }

    #[test]
    fn due_only_for_a_meet_link_and_an_account_with_the_scope() {
        let ev = CallEvent { link: Some("https://meet.google.com/abc-defg-hij".into()), start_ms: Some(0), end_ms: Some(0) };
        assert!(due(&ev, &[acct(&[MEET_SCOPE])]));
        assert!(!due(&ev, &[acct(&["https://www.googleapis.com/auth/calendar.events.readonly"])]), "missing scope");
        assert!(!due(&ev, &[]), "no Google account");
        let zoom = CallEvent { link: Some("https://zoom.us/j/1".into()), ..ev.clone() };
        assert!(!due(&zoom, &[acct(&[MEET_SCOPE])]), "a non-Meet call");
        assert!(!due(&CallEvent::default(), &[acct(&[MEET_SCOPE])]), "a call without a calendar event");
    }

    #[test]
    fn tries_go_on_until_the_transcript_or_the_last_one() {
        assert_eq!(WAITS.iter().sum::<u64>(), 1200, "the last try is 20 minutes after the end");
        let none = json!({"ok": true, "found": false, "reason": "no_record"});
        let people = json!({"ok": true, "found": true, "participants": 3, "named": 0, "transcript": false});
        let all = json!({"ok": true, "found": true, "participants": 3, "named": 2, "transcript": true});
        let err = json!({"ok": false, "error": "google", "status": 500});
        assert!(!done_after(&none, 0) && !done_after(&people, 1) && !done_after(&err, 2) && !done_after(&Value::Null, 0));
        assert!(done_after(&all, 0), "the transcript came: no more tries");
        assert!(done_after(&people, 3) && done_after(&none, 3), "the fourth try is the last");
    }

    #[test]
    fn args_carry_the_event_and_the_later_end() {
        let ev = CallEvent { link: Some("https://meet.google.com/abc-defg-hij".into()), start_ms: Some(1_798_020_000_000), end_ms: Some(1_798_021_800_000) };
        let a = args_for(Path::new("C:/p/x.app.md"), Some(&ev), Some(1_798_022_000_000), " Weekly sync ", "uk", Path::new("C:/d"));
        assert_eq!(a, vec!["read", "--transcript", "C:/p/x.app.md", "--link", "https://meet.google.com/abc-defg-hij",
            "--start", "2026-12-23T10:00:00Z", "--end", "2026-12-23T10:33:20Z", "--title", "Weekly sync", "--lang", "uk", "--data", "C:/d"]);
        let b = args_for(Path::new("x.md"), None, None, "", "fr", Path::new("d"));
        assert_eq!(b, vec!["read", "--transcript", "x.md", "--lang", "en", "--data", "d"], "the call page without an event: the core takes the transcript's times");
        let odd = CallEvent { link: Some("javascript:alert(1)".into()), ..Default::default() };
        assert!(!args_for(Path::new("x.md"), Some(&odd), None, "", "en", Path::new("d")).contains(&"--link".to_string()));
    }

    #[test]
    fn logs_carry_counts_only() {
        let ok = Ok(json!({"ok": true, "found": true, "participants": 3, "named": 2, "transcript": true, "file": "C:/p/Mike Brown.meet.md"}));
        let l = log_line(1, &ok);
        assert_eq!(l, "meet: try 2 found 3 participants, 2 voices named, transcript true");
        assert!(!l.contains("Mike"));
        assert_eq!(log_line(0, &Ok(json!({"ok": true, "found": false, "reason": "no_record"}))), "meet: try 1: no_record");
        assert_eq!(log_line(2, &Ok(json!({"ok": false, "error": "no_scope", "status": 403}))), "meet: try 3: no_scope 403");
        assert_eq!(log_line(3, &Err("token rt-secret".into())), "meet: try 4: the core did not answer");
    }

    #[test]
    fn the_calls_event_is_remembered_for_the_call_page() {
        let d = std::env::temp_dir().join(format!("pn-meet-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        let ev = CallEvent { link: Some("https://meet.google.com/abc-defg-hij".into()), start_ms: Some(1), end_ms: Some(2) };
        remember(&d, Path::new("C:/p/a.app.md"), &ev);
        assert_eq!(recalled(&d, Path::new("C:/p/a.app.md")), Some(ev.clone()));
        assert_eq!(recalled(&d, Path::new("C:/p/b.app.md")), None);
        for i in 0..(KEEP + 5) {
            remember(&d, Path::new(&format!("C:/p/c{i}.app.md")), &ev);
        }
        assert_eq!(recalled(&d, Path::new("C:/p/a.app.md")), None, "the oldest goes first");
        assert!(recalled(&d, Path::new(&format!("C:/p/c{}.app.md", KEEP + 4))).is_some());
        let _ = std::fs::remove_dir_all(&d);
    }
}
