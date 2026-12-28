//! Outlook calendar on Windows (PB-456, parity D7): Microsoft accounts next to the Google ones of `gcal.rs`, read
//! only through Microsoft Graph (Calendars.Read and offline_access, rules/microsoft.yaml). The work is the core's
//! (`python -m livetips_m0.mscal signin`, and the `microsoft` part of `gcal events`); the shell keeps the refresh token
//! of each account in Credential Manager (`<credentialTarget>/microsoft/<email>`) and the account list without any
//! secret in `<data>/microsoft/accounts.json`. Tokens reach the core on stdin only.
//!
//! The client id of the Pacenote app registration (a public client: no secret) comes from the build machine's
//! environment, PACENOTE_MS_CLIENT_ID. Without it nothing about Outlook is shown and the core is never asked.

use crate::gcal::{self, Account};
use serde::Serialize;
use std::path::{Path, PathBuf};

pub const CLIENT_VAR: &str = "PACENOTE_MS_CLIENT_ID";

/// A client id as the build gives it: trimmed, and nothing for an empty one.
pub fn client_from(v: Option<&str>) -> Option<String> {
    v.map(str::trim).filter(|s| !s.is_empty()).map(str::to_string)
}

pub fn client() -> Option<String> {
    client_from(option_env!("PACENOTE_MS_CLIENT_ID"))
}

pub fn accounts_path(data: &Path) -> PathBuf {
    data.join("microsoft").join("accounts.json")
}

pub fn load(data: &Path) -> Vec<Account> {
    gcal::load_from(&accounts_path(data))
}

pub fn save(data: &Path, list: &[Account]) -> Result<(), String> {
    gcal::save_to(&accounts_path(data), list)
}

pub fn token_target(credential_target: &str, email: &str) -> String {
    format!("{credential_target}/microsoft/{email}")
}

fn cred() -> String {
    crate::line::current().credential_target
}

fn clean_email(s: &str) -> Result<String, String> {
    gcal::clean_email(s).map_err(|_| "Microsoft returned an address Pacenote cannot use".to_string())
}

/// The `microsoft` part of a `gcal events` request, or None (no client, or no account: nothing is asked).
pub fn request_part(client: Option<&str>, accounts: &[(Account, Option<String>)]) -> Option<serde_json::Value> {
    let id = client?;
    if accounts.is_empty() {
        return None;
    }
    Some(serde_json::json!({
        "client": { "client_id": id },
        "accounts": accounts.iter().map(|(a, t)| serde_json::json!({
            "email": a.email, "scopes": a.scopes, "calendars": a.calendars, "refresh_token": t.clone().unwrap_or_default(),
        })).collect::<Vec<_>>(),
    }))
}

/// This PC's part: the accounts with their refresh tokens from Credential Manager.
pub fn part_here(data: &Path) -> Option<serde_json::Value> {
    let client = client()?;
    let list = load(data);
    if list.is_empty() {
        return None;
    }
    request_part(Some(&client), &with_tokens(list))
}

pub fn with_tokens(accounts: Vec<Account>) -> Vec<(Account, Option<String>)> {
    #[cfg(windows)]
    return accounts.into_iter().map(|a| { let t = crate::secret::get(&token_target(&cred(), &a.email)).ok().flatten(); (a, t) }).collect();
    #[cfg(not(windows))]
    accounts.into_iter().map(|a| (a, None)).collect()
}

/// Takes the rotated refresh tokens out of a `gcal events` answer: (email, token) of connected accounts only. The
/// answer that is left holds no token and may go to the page.
pub fn take_renewed(out: &mut serde_json::Value, accounts: &[Account]) -> Vec<(String, String)> {
    let Some(r) = out.as_object_mut().and_then(|o| o.remove("renew")) else { return vec![] };
    r.as_array().into_iter().flatten().filter_map(|x| {
        let e = clean_email(x["email"].as_str()?).ok()?;
        let t = x["refresh_token"].as_str().filter(|t| !t.is_empty())?;
        accounts.iter().any(|a| a.email == e).then(|| (e, t.to_string()))
    }).collect()
}

/// Keeps the rotated tokens in Credential Manager (a failed write keeps the old token, which still works for a while).
pub fn keep_renewed(out: &mut serde_json::Value, data: &Path) {
    let renewed = take_renewed(out, &load(data));
    #[cfg(windows)]
    for (email, token) in renewed {
        let _ = crate::secret::set(&token_target(&cred(), &email), &email, &token);
    }
    #[cfg(not(windows))]
    let _ = renewed;
}

/// Only Microsoft's sign-in page opens in the browser from here.
pub fn open_browser(url: &str) -> Result<(), String> {
    if !url.starts_with("https://login.microsoftonline.com/") {
        return Err("refused to open a non-Microsoft sign-in page".into());
    }
    gcal::open_url(url)
}

// ------------------------------------------------------------------ commands

#[derive(Serialize)]
pub struct AccountView {
    pub email: String,
    /// The account allowed Calendars.Read.
    pub calendar: bool,
}

#[derive(Serialize)]
pub struct Status {
    /// False when this build has no client id: the page shows nothing about Outlook.
    enabled: bool,
    accounts: Vec<AccountView>,
}

pub fn has_calendar(a: &Account) -> bool {
    a.scopes.iter().any(|s| s == "https://graph.microsoft.com/Calendars.Read" || s.eq_ignore_ascii_case("calendars.read"))
}

pub fn view(a: &Account) -> AccountView {
    AccountView { email: a.email.clone(), calendar: has_calendar(a) }
}

/// The status for the page; without a client id no file is read either.
pub fn status_for(enabled: bool, data: &Path) -> Status {
    Status { enabled, accounts: if enabled { load(data).iter().map(view).collect() } else { vec![] } }
}

#[tauri::command]
pub fn pn_outlook_status() -> Result<Status, String> {
    Ok(status_for(client().is_some(), &gcal::data_dir()?))
}

/// One Microsoft sign-in in the default browser: the core listens on 127.0.0.1, the person picks the account and
/// allows reading the calendar, the core hands back the refresh token, which goes straight to Credential Manager.
#[tauri::command]
pub async fn pn_outlook_signin(bundled: tauri::State<'_, crate::Bundled>, hint: Option<String>) -> Result<AccountView, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || signin(bundled, hint)).await.map_err(|e| e.to_string())?
}

fn signin(bundled: Option<PathBuf>, hint: Option<String>) -> Result<AccountView, String> {
    let client = client().ok_or("outlook_no_client")?;
    let core = crate::sidecar::probe_here(bundled)?;
    let data = gcal::data_dir()?;
    let input = serde_json::json!({ "client": { "client_id": client }, "hint": hint });
    let mut open_err = None;
    let r = gcal::run_core(gcal::module_cmd(&core.python, &core.root, &data, "livetips_m0.mscal", &["signin"]), &input, |v| {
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
        return Err(format!("outlook_{why}"));
    }
    let email = clean_email(r.get("email").and_then(|e| e.as_str()).unwrap_or(""))?;
    let token = r.get("refresh_token").and_then(|t| t.as_str()).filter(|t| !t.is_empty()).ok_or("Microsoft gave no refresh token")?;
    let scopes: Vec<String> = r.get("scopes").and_then(|s| serde_json::from_value(s.clone()).ok()).unwrap_or_default();
    #[cfg(windows)]
    crate::secret::set(&token_target(&cred(), &email), &email, token)?;
    #[cfg(not(windows))]
    let _ = token;
    let list = gcal::upsert(load(&data), &email, scopes);
    save(&data, &list)?;
    Ok(view(list.iter().find(|a| a.email == email).unwrap()))
}

/// Disconnect: the token leaves Credential Manager and the account leaves the list. Microsoft has no revoke for one
/// token of a public client; the app stays under the account's app permissions until the person removes it there.
#[tauri::command]
pub fn pn_outlook_remove(email: String) -> Result<(), String> {
    let email = clean_email(&email)?;
    let data = gcal::data_dir()?;
    #[cfg(windows)]
    crate::secret::delete(&token_target(&cred(), &email))?;
    save(&data, &load(&data).into_iter().filter(|a| a.email != email).collect::<Vec<_>>())
}

#[tauri::command]
pub fn pn_outlook_calendar_set(email: String, id: String, on: bool) -> Result<(), String> {
    let data = gcal::data_dir()?;
    if id.is_empty() || id.len() > 1024 {
        return Err("bad calendar id".into());
    }
    save(&data, &gcal::set_calendar(load(&data), &clean_email(&email)?, &id, on).map_err(|_| "This Microsoft account is not connected".to_string())?)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-mscal-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn without_a_client_id_nothing_is_asked_or_shown() {
        assert_eq!(client_from(None), None);
        assert_eq!(client_from(Some("  ")), None);
        assert_eq!(client_from(Some(" abc ")).as_deref(), Some("abc"));
        let a = Account { email: "mike@example.com".into(), ..Default::default() };
        assert!(request_part(None, &[(a.clone(), Some("rt".into()))]).is_none());
        assert!(request_part(Some("cid"), &[]).is_none());
        let d = tmp("off");
        save(&d, &[a]).unwrap();
        let s = status_for(false, &d);
        assert!(!s.enabled && s.accounts.is_empty());
        assert_eq!(status_for(true, &d).accounts.len(), 1);
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn the_part_carries_the_tokens_for_the_core_only() {
        let a = Account { email: "mike@example.com".into(), scopes: vec!["https://graph.microsoft.com/Calendars.Read".into()], ..Default::default() };
        let p = request_part(Some("cid"), &[(a.clone(), Some("rt".into())), (a, None)]).unwrap();
        assert_eq!(p["client"]["client_id"], "cid");
        assert!(p["client"].get("client_secret").is_none());
        assert_eq!(p["accounts"][0]["refresh_token"], "rt");
        assert_eq!(p["accounts"][1]["refresh_token"], "");
    }

    #[test]
    fn rotated_tokens_leave_the_answer() {
        let accounts = vec![Account { email: "mike@example.com".into(), ..Default::default() }];
        let mut out = serde_json::json!({"accounts": [], "events": [], "renew": [
            {"email": "Mike@Example.com", "refresh_token": "rt-new"},
            {"email": "emily@example.com", "refresh_token": "rt-other"},
            {"email": "mike@example.com", "refresh_token": ""}]});
        let r = take_renewed(&mut out, &accounts);
        assert_eq!(r, vec![("mike@example.com".to_string(), "rt-new".to_string())]);
        assert!(out.get("renew").is_none() && !out.to_string().contains("rt-"));
        assert!(take_renewed(&mut serde_json::json!({"events": []}), &accounts).is_empty());
    }

    #[test]
    fn accounts_live_apart_from_google_and_hold_no_secret() {
        let d = tmp("acc");
        let l = gcal::upsert(vec![], "mike@example.com", vec!["https://graph.microsoft.com/Calendars.Read".into()]);
        let l = gcal::set_calendar(l, "mike@example.com", "AAMkAD/x+y=", true).unwrap();
        save(&d, &l).unwrap();
        assert_eq!(load(&d), l);
        assert!(gcal::load(&d).is_empty());
        assert!(view(&l[0]).calendar && !view(&Account::default()).calendar);
        assert!(!std::fs::read_to_string(accounts_path(&d)).unwrap().contains("token"));
        assert_eq!(token_target("Pacenote Dev", "mike@example.com"), "Pacenote Dev/microsoft/mike@example.com");
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn only_microsoft_sign_in_pages_open() {
        assert!(open_browser("https://evil.example/").is_err());
        assert!(open_browser("https://accounts.google.com/").is_err());
        assert!(open_browser("http://login.microsoftonline.com/").is_err());
    }
}
