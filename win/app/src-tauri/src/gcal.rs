//! Google Calendar on Windows (parity D7, D8). Windows has no EventKit, so the calendar is the user's Google account,
//! connected in Pacenote with the read-only calendar scopes, the way the Mac connects one (rules/google.yaml). The
//! work is the core's (`python -m livetips_m0.gcal`): the loopback sign-in, the calendars, the events and the Up next
//! places. The shell only keeps things: the refresh token of each account in Credential Manager
//! (`<credentialTarget>/google/<email>`), the account list without any secret in `<data>/google/accounts.json`, and the
//! keys of the events a call was started from in `<data>/state/upnext-started.json`. Tokens reach the core on stdin,
//! never by a file, an argument or the page.

use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{SystemTime, UNIX_EPOCH};

/// The Pacenote Desktop OAuth client, from the build machine's environment like the Mac's google_oauth.json
/// (app/buildtools/bundle.sh). Google does not treat a Desktop client secret as confidential; it is never in git.
/// Without it this build has no Google sign-in.
pub fn client() -> Option<(String, String)> {
    let id = option_env!("PACENOTE_GOOGLE_CLIENT_ID").unwrap_or("").trim();
    let secret = option_env!("PACENOTE_GOOGLE_CLIENT_SECRET").unwrap_or("").trim();
    (!id.is_empty() && !secret.is_empty()).then(|| (id.to_string(), secret.to_string()))
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Default)]
pub struct Account {
    pub email: String,
    #[serde(default)]
    pub scopes: Vec<String>,
    /// Calendar id -> ticked. A calendar not here follows the default (primary on, others off).
    #[serde(default)]
    pub calendars: BTreeMap<String, bool>,
}

pub fn accounts_path(data: &Path) -> PathBuf {
    data.join("google").join("accounts.json")
}

pub fn load(data: &Path) -> Vec<Account> {
    load_from(&accounts_path(data))
}

pub fn save(data: &Path, list: &[Account]) -> Result<(), String> {
    save_to(&accounts_path(data), list)
}

/// An account list file (Google's here, Outlook's in `mscal.rs`).
pub fn load_from(p: &Path) -> Vec<Account> {
    std::fs::read(p).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default()
}

pub fn save_to(p: &Path, list: &[Account]) -> Result<(), String> {
    let p = p.to_path_buf();
    std::fs::create_dir_all(p.parent().unwrap()).map_err(|e| e.to_string())?;
    let tmp = p.with_extension("json.tmp");
    std::fs::write(&tmp, serde_json::to_vec_pretty(list).map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
    std::fs::rename(&tmp, &p).map_err(|e| e.to_string())
}

/// An email as Google returns it, safe in a credential name: lower case, one `@`, no separators or spaces.
pub fn clean_email(s: &str) -> Result<String, String> {
    let e = s.trim().to_lowercase();
    let ok = e.len() <= 254
        && e.matches('@').count() == 1
        && !e.starts_with('@')
        && !e.ends_with('@')
        && !e.chars().any(|c| c.is_whitespace() || c.is_control() || matches!(c, '/' | '\\' | '"' | '<' | '>'));
    if ok { Ok(e) } else { Err("Google returned an address Pacenote cannot use".into()) }
}

pub fn token_target(credential_target: &str, email: &str) -> String {
    format!("{credential_target}/google/{email}")
}

/// The account list after a sign-in: the same address keeps its ticks and takes the new scopes; a new one is added.
pub fn upsert(mut list: Vec<Account>, email: &str, scopes: Vec<String>) -> Vec<Account> {
    match list.iter_mut().find(|a| a.email == email) {
        Some(a) => a.scopes = scopes,
        None => list.push(Account { email: email.to_string(), scopes, calendars: BTreeMap::new() }),
    }
    list
}

pub fn set_calendar(mut list: Vec<Account>, email: &str, id: &str, on: bool) -> Result<Vec<Account>, String> {
    let a = list.iter_mut().find(|a| a.email == email).ok_or("This Google account is not connected")?;
    a.calendars.insert(id.to_string(), on);
    Ok(list)
}

// ------------------------------------------------------------------ started calls

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Started {
    pub key: String,
    /// Unix seconds when the call was started.
    pub at: u64,
}

/// Three days is more than the calendar window (3 h back) plus the grace time, so nothing shown is forgotten.
pub const STARTED_KEEP_S: u64 = 3 * 86_400;

pub fn started_path(data: &Path) -> PathBuf {
    data.join("state").join("upnext-started.json")
}

pub fn now_s() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

pub fn load_started(data: &Path, now: u64) -> Vec<Started> {
    let v: Vec<Started> = std::fs::read(started_path(data)).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    v.into_iter().filter(|s| s.at + STARTED_KEEP_S > now).collect()
}

pub fn add_started(mut v: Vec<Started>, key: &str, now: u64) -> Vec<Started> {
    v.retain(|s| s.key != key);
    v.push(Started { key: key.to_string(), at: now });
    let n = v.len();
    v.into_iter().skip(n.saturating_sub(200)).collect()
}

/// An event key from the core (`<uid>@<unix start>`): one line, no path characters, not huge.
pub fn clean_key(k: &str) -> Result<String, String> {
    let ok = !k.is_empty() && k.len() <= 512 && k.contains('@') && !k.chars().any(|c| c.is_control() || matches!(c, '/' | '\\'));
    if ok { Ok(k.to_string()) } else { Err("bad event key".into()) }
}

// ------------------------------------------------------------------ the core

/// What `gcal events` gets on stdin: the client, every account with its refresh token (None when Credential Manager
/// has none: the core then says "sign in again"), and the started keys.
pub fn events_request(client: &(String, String), accounts: &[(Account, Option<String>)], started: &[Started]) -> serde_json::Value {
    serde_json::json!({
        "client": { "client_id": client.0, "client_secret": client.1 },
        "accounts": accounts.iter().map(|(a, t)| serde_json::json!({
            "email": a.email, "scopes": a.scopes, "calendars": a.calendars, "refresh_token": t.clone().unwrap_or_default(),
        })).collect::<Vec<_>>(),
        "started": started.iter().map(|s| s.key.clone()).collect::<Vec<_>>(),
    })
}

pub fn core_cmd(python: &Path, root: &Path, data: &Path, sub: &str) -> Command {
    module_cmd(python, root, data, "livetips_m0.gcal", &[sub])
}

/// `python -m <module> <args>` in the core's folder with its environment and a stdin for the request.
pub fn module_cmd(python: &Path, root: &Path, data: &Path, module: &str, args: &[&str]) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", module]).args(args).current_dir(root.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env("PYTHONDONTWRITEBYTECODE", "1").stdin(Stdio::piped());
    c
}

/// Runs one core step with `input` on stdin and returns its last JSON line. `on_line` sees every line first.
pub fn run_core(mut c: Command, input: &serde_json::Value, mut on_line: impl FnMut(&serde_json::Value)) -> Result<serde_json::Value, String> {
    let mut child = c.spawn().map_err(|e| format!("core: {e}"))?;
    let _ = crate::job::adopt(&child);
    {
        let mut stdin = child.stdin.take().ok_or("core: no stdin")?;
        stdin.write_all(input.to_string().as_bytes()).map_err(|e| format!("core: {e}"))?;
    } // closing stdin ends the request
    let out = child.stdout.take().ok_or("core: no stdout")?;
    let mut last = None;
    for line in BufReader::new(out).lines().map_while(Result::ok) {
        if let Ok(v) = serde_json::from_str::<serde_json::Value>(&line) {
            on_line(&v);
            last = Some(v);
        }
    }
    let mut err = String::new();
    if let Some(mut e) = child.stderr.take() {
        let _ = std::io::Read::read_to_string(&mut e, &mut err);
    }
    let status = child.wait().map_err(|e| e.to_string())?;
    match last {
        Some(v) => Ok(v),
        None => Err(format!("core gcal: exit {:?} {}", status.code(), tail(&err))),
    }
}

/// The end of the core's error output for Details, with nothing token-like in it.
fn tail(s: &str) -> String {
    let t: String = s.lines().rev().take(3).collect::<Vec<_>>().into_iter().rev().collect::<Vec<_>>().join(" ");
    t.split_whitespace().map(|w| if w.len() >= 24 && w.chars().all(|c| c.is_ascii_alphanumeric() || "-_./".contains(c)) { "..." } else { w })
        .collect::<Vec<_>>().join(" ").chars().take(300).collect()
}

/// Opens a URL in the default browser (the sign-in page). Only https URLs of Google's sign-in.
pub fn open_browser(url: &str) -> Result<(), String> {
    if !url.starts_with("https://accounts.google.com/") {
        return Err("refused to open a non-Google sign-in page".into());
    }
    open_url(url)
}

/// The default browser at an https URL the caller has checked (rundll32, no console window, no shell parsing).
pub fn open_url(url: &str) -> Result<(), String> {
    if !url.starts_with("https://") {
        return Err("refused to open a non-https page".into());
    }
    Command::new("rundll32.exe").args(["url.dll,FileProtocolHandler", url]).spawn().map(|_| ()).map_err(|e| format!("browser: {e}"))
}

// ------------------------------------------------------------------ commands

pub fn data_dir() -> Result<PathBuf, String> {
    let d = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
    std::fs::create_dir_all(&d).map_err(|e| e.to_string())?;
    Ok(d)
}

fn cred() -> String {
    crate::line::current().credential_target
}

#[derive(Serialize)]
pub struct AccountView {
    pub email: String,
    pub calendar: bool,
    /// The account allowed drive.file (the recording's copy, the Google Doc export).
    pub drive: bool,
    /// The account allowed reading Google Docs, Sheets and Slides links into a preparation (F1).
    pub links: bool,
    /// C9: the account allowed reading the Google Meet record after a call (meetings.space.readonly).
    #[serde(default)]
    pub meet: bool,
}

#[derive(Serialize)]
pub struct Status {
    /// False when this build has no Google client: the page then says Google is off in this build.
    enabled: bool,
    accounts: Vec<AccountView>,
}

const CALENDAR_SCOPES: [&str; 2] = [
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
    "https://www.googleapis.com/auth/calendar.events.readonly",
];

pub const DRIVE_SCOPE: &str = "https://www.googleapis.com/auth/drive.file";
/// gcal.EXTRA["links"] of the core: what a preparation needs to read Google links (rules/google.yaml > links).
pub const LINKS_SCOPES: [&str; 3] = [
    "https://www.googleapis.com/auth/documents.readonly",
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/presentations.readonly",
];

pub fn has_links(a: &Account) -> bool {
    LINKS_SCOPES.iter().all(|s| a.scopes.iter().any(|x| x == s))
}

/// The value of PN_GOOGLE for one preparation (F1): the client and only the accounts that allowed reading links,
/// with their refresh tokens. Set on that child's environment, never written to a file; the core removes it at once.
pub fn links_env(data: &Path) -> Option<String> {
    let client = client()?;
    let accounts: Vec<Account> = load(data).into_iter().filter(has_links).collect();
    if accounts.is_empty() {
        return None;
    }
    Some(crate::drive::request(&client, &with_tokens(accounts)).to_string())
}

/// Settings > Google: Allow reading Google links for one account (a second consent with the "links" scopes).
#[tauri::command]
pub async fn pn_google_allow_links(bundled: tauri::State<'_, crate::Bundled>, email: Option<String>) -> Result<AccountView, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || signin(bundled, email, &["links"])).await.map_err(|e| e.to_string())?
}

pub fn view(a: &Account) -> AccountView {
    AccountView {
        email: a.email.clone(),
        calendar: CALENDAR_SCOPES.iter().all(|s| a.scopes.iter().any(|x| x == s)),
        drive: a.scopes.iter().any(|x| x == DRIVE_SCOPE),
        links: has_links(a),
        meet: crate::gmeet::has_meet(a),
    }
}

#[tauri::command]
pub fn pn_google_status() -> Result<Status, String> {
    let data = data_dir()?;
    Ok(Status { enabled: client().is_some(), accounts: load(&data).iter().map(view).collect() })
}

/// One Google sign-in: the core listens on 127.0.0.1 and names the page, the shell opens it in the default browser,
/// the person chooses the account and allows read-only calendar access, the core exchanges the code and hands back
/// the refresh token, which goes straight to Credential Manager.
#[tauri::command]
pub async fn pn_google_signin(bundled: tauri::State<'_, crate::Bundled>, hint: Option<String>) -> Result<AccountView, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || signin(bundled, hint, &[])).await.map_err(|e| e.to_string())?
}

/// The sign-in itself, also for a second consent that adds a scope group (`extra`: "drive", "links") to an account:
/// Google keeps the scopes it already gave (include_granted_scopes) and hands back one new refresh token for all.
pub fn signin(bundled: Option<PathBuf>, hint: Option<String>, extra: &[&str]) -> Result<AccountView, String> {
    let client = client().ok_or("Google sign-in is off in this build")?;
    let core = crate::sidecar::probe_here(bundled)?;
    let data = data_dir()?;
    let input = serde_json::json!({ "client": { "client_id": client.0, "client_secret": client.1 }, "hint": hint, "extra": extra });
    let mut open_err = None;
    let r = run_core(core_cmd(&core.python, &core.root, &data, "signin"), &input, |v| {
        if let Some(u) = v.get("open").and_then(|u| u.as_str()) {
            if let Err(e) = open_browser(u) {
                open_err = Some(e);
            }
        }
    })?;
    if let Some(e) = open_err {
        return Err(e);
    }
    if r.get("ok").and_then(|b| b.as_bool()) != Some(true) {
        let why = r.get("error").and_then(|e| e.as_str()).unwrap_or("failed");
        return Err(format!("google_{why}"));
    }
    let email = clean_email(r.get("email").and_then(|e| e.as_str()).unwrap_or(""))?;
    let token = r.get("refresh_token").and_then(|t| t.as_str()).filter(|t| !t.is_empty()).ok_or("Google gave no refresh token")?;
    let scopes: Vec<String> = r.get("scopes").and_then(|s| serde_json::from_value(s.clone()).ok()).unwrap_or_default();
    #[cfg(windows)]
    crate::secret::set(&token_target(&cred(), &email), &email, token)?;
    #[cfg(not(windows))]
    let _ = token;
    let list = upsert(load(&data), &email, scopes);
    save(&data, &list)?;
    Ok(view(list.iter().find(|a| a.email == email).unwrap()))
}

/// Each account with its refresh token from Credential Manager (None when it is not there), for a core step.
pub fn with_tokens(accounts: Vec<Account>) -> Vec<(Account, Option<String>)> {
    #[cfg(windows)]
    return accounts.into_iter().map(|a| { let t = crate::secret::get(&token_target(&cred(), &a.email)).ok().flatten(); (a, t) }).collect();
    #[cfg(not(windows))]
    accounts.into_iter().map(|a| (a, None)).collect()
}

/// Forget an account here and revoke its token at Google (rules/google.yaml > auth.remove). A failed revoke still
/// forgets it here.
#[tauri::command]
pub async fn pn_google_remove(bundled: tauri::State<'_, crate::Bundled>, email: String) -> Result<(), String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let email = clean_email(&email)?;
        let data = data_dir()?;
        #[cfg(windows)]
        {
            let target = token_target(&cred(), &email);
            if let Ok(Some(t)) = crate::secret::get(&target) {
                if let Ok(core) = crate::sidecar::probe_here(bundled) {
                    let _ = run_core(core_cmd(&core.python, &core.root, &data, "revoke"), &serde_json::json!({ "token": t }), |_| {});
                }
            }
            crate::secret::delete(&target)?;
        }
        #[cfg(not(windows))]
        let _ = bundled;
        let list: Vec<Account> = load(&data).into_iter().filter(|a| a.email != email).collect();
        save(&data, &list)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
pub fn pn_calendar_set(email: String, id: String, on: bool) -> Result<(), String> {
    let data = data_dir()?;
    if id.is_empty() || id.len() > 512 {
        return Err("bad calendar id".into());
    }
    save(&data, &set_calendar(load(&data), &clean_email(&email)?, &id, on)?)
}

/// PB-456: is there any calendar to read, Google (with its client) or Outlook (with its client id)? Without one the
/// core is not started.
pub fn any_calendar(data: &Path) -> bool {
    (client().is_some() && !load(data).is_empty()) || (crate::mscal::client().is_some() && !crate::mscal::load(data).is_empty())
}

/// What Up next answers besides the read: whether any calendar sign-in is in this build, and whether Outlook is.
pub fn upnext_flags(google: bool, outlook: bool) -> serde_json::Value {
    serde_json::json!({ "enabled": google || outlook, "outlook": outlook })
}

/// Up next: the calendars and the events in the window with their places, from the core, Google and Outlook in one
/// list (PB-456). Without an account the core is not started. `ahead_h` (PB-403): Home's week reads to its end (the
/// core keeps 1 to 168 hours); without it Up next's 36 hours.
#[tauri::command]
pub async fn pn_upnext(bundled: tauri::State<'_, crate::Bundled>, ahead_h: Option<u32>) -> Result<serde_json::Value, String> {
    let bundled = bundled.0.clone();
    let ahead_h = ahead_h.map(|h| h.clamp(1, 168));
    tauri::async_runtime::spawn_blocking(move || {
        let data = data_dir()?;
        let flags = upnext_flags(client().is_some(), crate::mscal::client().is_some());
        let mut out = if any_calendar(&data) {
            let core = crate::sidecar::probe_here(bundled)?;
            read_events(&core.python, &core.root, &data, ahead_h)?
        } else {
            serde_json::json!({ "accounts": [], "events": [], "empty": "no_account" })
        };
        out["enabled"] = flags["enabled"].clone();
        out["outlook"] = flags["outlook"].clone();
        Ok(out)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// The core's `gcal events` for every connected calendar, the refresh tokens from Credential Manager (Up next, the
/// meeting offer, and G5's team and phone calendar sync). Google's accounts go only with the Google client, as
/// before; Outlook's only with its client id. Outlook's rotated refresh tokens are kept and taken out of the answer
/// here, so no caller ever holds one.
/// `ahead_h`: how far ahead to read (None: Up next's 36 hours; the phone calendar's share read asks 7 days, PB-453).
pub fn read_events(python: &Path, root: &Path, data: &Path, ahead_h: Option<u32>) -> Result<serde_json::Value, String> {
    let (client, accounts) = match client() {
        Some(c) => (c, load(data)),
        None => ((String::new(), String::new()), vec![]),
    };
    let mut req = events_request(&client, &with_tokens(accounts), &load_started(data, now_s()));
    if let Some(h) = ahead_h {
        req["ahead_h"] = serde_json::json!(h);
    }
    if let Some(ms) = crate::mscal::part_here(data) {
        req["microsoft"] = ms;
    }
    let mut out = run_core(core_cmd(python, root, data, "events"), &req, |_| {})?;
    crate::mscal::keep_renewed(&mut out, data);
    Ok(out)
}

/// G5: the events the team calendar sync may send, or None when a calendar could not be read (an empty set must
/// never go because of a network error). No calendar: no events, so a shared set is emptied. PB-453: read 7 days ahead
/// (the phone calendar's window and a phone request's event); the core keeps the team's set at 36 hours.
pub fn events_for_share(python: &Path, root: &Path, data: &Path) -> Option<serde_json::Value> {
    if !share_known(!load(data).is_empty(), client().is_some(), !crate::mscal::load(data).is_empty(), crate::mscal::client().is_some()) {
        return None;
    }
    if !any_calendar(data) {
        return Some(serde_json::json!([]));
    }
    let out = read_events(python, root, data, Some(SHARE_AHEAD_H)).ok()?;
    share_events(&out)
}

/// Can the shared set be known? Not while saved accounts of a provider cannot be read because this build has no
/// client for it (Google before PB-456, and Outlook's the same way): their events would silently leave the set.
pub fn share_known(google_saved: bool, google_client: bool, outlook_saved: bool, outlook_client: bool) -> bool {
    !(google_saved && !google_client) && !(outlook_saved && !outlook_client)
}

/// PB-453: calendar_share READ_AHEAD_H, the phone calendar's 7 days.
pub const SHARE_AHEAD_H: u32 = 168;

pub fn share_events(out: &serde_json::Value) -> Option<serde_json::Value> {
    let all_ok = out["accounts"].as_array().map(|a| a.iter().all(|x| x["status"] == "ok")).unwrap_or(false);
    all_ok.then(|| out["events"].clone()).filter(|e| e.is_array())
}

/// Remembers that a call was started from this Up next event: its recording now counts for the event (PB-197).
#[tauri::command]
pub fn pn_upnext_started(key: String) -> Result<(), String> {
    let data = data_dir()?;
    let key = clean_key(&key)?;
    let now = now_s();
    let v = add_started(load_started(&data, now), &key, now);
    std::fs::create_dir_all(data.join("state")).map_err(|e| e.to_string())?;
    std::fs::write(started_path(&data), serde_json::to_vec(&v).map_err(|e| e.to_string())?).map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn up_next_shows_with_either_calendar_and_names_outlook_only_with_its_id() {
        assert_eq!(upnext_flags(false, false), serde_json::json!({"enabled": false, "outlook": false}));
        assert_eq!(upnext_flags(true, false), serde_json::json!({"enabled": true, "outlook": false}));
        assert_eq!(upnext_flags(false, true), serde_json::json!({"enabled": true, "outlook": true}));
    }

    #[test]
    fn a_provider_without_its_client_keeps_the_shared_set_as_it_is() {
        assert!(share_known(false, false, false, false));
        assert!(share_known(true, true, true, true));
        assert!(share_known(false, false, true, true));
        assert!(!share_known(true, false, false, false)); // as before PB-456
        assert!(!share_known(false, false, true, false));
        assert!(!share_known(true, true, true, false));
    }

    #[test]
    fn a_calendar_that_could_not_be_read_sends_nothing() {
        let ok = serde_json::json!({"accounts": [{"status": "ok"}], "events": [{"title": "A"}]});
        assert_eq!(share_events(&ok).unwrap().as_array().unwrap().len(), 1);
        let bad = serde_json::json!({"accounts": [{"status": "ok"}, {"status": "error"}], "events": []});
        assert!(share_events(&bad).is_none());
    }

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-gcal-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn accounts_keep_ticks_and_no_secret() {
        let d = tmp("acc");
        assert!(load(&d).is_empty());
        let l = upsert(vec![], "mike@example.com", vec!["openid".into()]);
        let l = set_calendar(l, "mike@example.com", "team@group", true).unwrap();
        let l = upsert(l, "mike@example.com", vec!["openid".into(), "x.readonly".into()]);
        let l = upsert(l, "emily@example.com", vec![]);
        save(&d, &l).unwrap();
        let back = load(&d);
        assert_eq!(back, l);
        assert_eq!(back[0].calendars.get("team@group"), Some(&true));
        assert_eq!(back[0].scopes.len(), 2);
        assert!(set_calendar(back, "nobody@example.com", "x", true).is_err());
        let text = std::fs::read_to_string(accounts_path(&d)).unwrap();
        assert!(!text.contains("token"));
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn emails_and_keys_are_checked() {
        assert_eq!(clean_email(" Mike@Example.com ").unwrap(), "mike@example.com");
        for bad in ["", "mike", "a@b@c", "@x", "x@", "a b@c", "a/b@c", "a\\b@c"] {
            assert!(clean_email(bad).is_err(), "{bad}");
        }
        assert_eq!(token_target("Pacenote Dev", "mike@example.com"), "Pacenote Dev/google/mike@example.com");
        assert!(clean_key("abc@google.com@1766052000").is_ok());
        assert!(clean_key("").is_err() && clean_key("no-at").is_err() && clean_key("a@b/c").is_err());
    }

    #[test]
    fn started_keys_expire_and_stay_bounded() {
        let now = 10_000_000;
        let v = add_started(vec![], "a@1", now - STARTED_KEEP_S - 1);
        let v = add_started(v, "b@2", now);
        let v = add_started(v, "b@2", now);
        let d = tmp("started");
        std::fs::create_dir_all(d.join("state")).unwrap();
        std::fs::write(started_path(&d), serde_json::to_vec(&v).unwrap()).unwrap();
        let back = load_started(&d, now);
        assert_eq!(back, vec![Started { key: "b@2".into(), at: now }]);
        let many = (0..250).fold(vec![], |v, i| add_started(v, &format!("k@{i}"), now));
        assert_eq!(many.len(), 200);
        assert_eq!(many.last().unwrap().key, "k@249");
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn the_request_carries_tokens_only_for_the_core() {
        let a = Account { email: "mike@example.com".into(), ..Default::default() };
        let r = events_request(&("cid".into(), "cs".into()), &[(a.clone(), Some("rt".into())), (a, None)], &[Started { key: "k@1".into(), at: 1 }]);
        assert_eq!(r["accounts"][0]["refresh_token"], "rt");
        assert_eq!(r["accounts"][1]["refresh_token"], "");
        assert_eq!(r["started"][0], "k@1");
        assert_eq!(r["client"]["client_id"], "cid");
    }

    #[test]
    fn only_google_sign_in_pages_open() {
        assert!(open_browser("https://evil.example/").is_err());
        assert!(open_browser("http://accounts.google.com/").is_err());
    }

    #[test]
    fn error_tails_hide_token_like_words() {
        let t = tail("Traceback\nGoogleError: 400 ya29.a0AfH6SMBxxxxxxxxxxxxxxxxxxxxxxxx bad");
        assert!(t.contains("...") && !t.contains("ya29"));
    }
}

#[cfg(test)]
mod links_tests {
    use super::*;

    #[test]
    fn links_need_all_three_read_scopes() {
        let mut a = Account { email: "emily@example.com".into(), scopes: LINKS_SCOPES[..2].iter().map(|s| s.to_string()).collect(), ..Default::default() };
        assert!(!has_links(&a) && !view(&a).links);
        a.scopes.push(LINKS_SCOPES[2].into());
        assert!(has_links(&a) && view(&a).links && !view(&a).drive);
    }
}
