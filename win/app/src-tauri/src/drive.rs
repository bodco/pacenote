//! The call's recording copied to the user's own Google Drive (parity A21). The work is the core's
//! (`python -m livetips_m0.gdrive`: the Pacenote folder by its id, the resumable upload, the transcript file, the
//! stamps in `<stem>.recording.json`); the shell only hands it the Google client and the refresh tokens of the accounts
//! (from Credential Manager, on stdin) and asks for the drive.file scope on the person's click (a second consent of
//! the same Google account, `gcal::signin` with the "drive" group). Settings live in the recording's settings
//! (`drive` manual | auto, `driveAccount`, `transcriptDrive`), the folder ids in `<data>/drive-folders.json`.

use crate::gcal;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use tauri::{AppHandle, Emitter, Manager, State};

/// The request every networked step gets: the client and the accounts with their tokens (only for the core).
pub fn request(client: &(String, String), accounts: &[(gcal::Account, Option<String>)]) -> Value {
    json!({
        "client": { "client_id": client.0, "client_secret": client.1 },
        "accounts": accounts.iter().map(|(a, t)| json!({
            "email": a.email, "scopes": a.scopes, "refresh_token": t.clone().unwrap_or_default(),
        })).collect::<Vec<_>>(),
    })
}

/// A Drive link the page may open: https on drive.google.com or docs.google.com only.
pub fn drive_url(u: &str) -> bool {
    ["https://drive.google.com/", "https://docs.google.com/"].iter().any(|p| u.starts_with(p)) && !u.contains(['"', '<', '>', ' ', '\n'])
}

/// The answer a page gets: the core's JSON line without anything token-like (the core never prints one; belt and braces).
pub fn clean(mut v: Value) -> Value {
    if let Some(o) = v.as_object_mut() {
        o.retain(|k, _| !k.contains("token"));
    }
    v
}

fn step(bundled: Option<PathBuf>, args: &[&str], on_line: impl FnMut(&Value)) -> Result<Value, String> {
    let client = gcal::client().ok_or("Google sign-in is off in this build")?;
    let core = crate::sidecar::probe_here(bundled)?;
    let data = gcal::data_dir()?;
    let mut a: Vec<&str> = args.to_vec();
    let d = data.display().to_string();
    a.extend(["--data", d.as_str()]);
    let req = request(&client, &gcal::with_tokens(gcal::load(&data)));
    gcal::run_core(gcal::module_cmd(&core.python, &core.root, &data, "livetips_m0.gdrive", &a), &req, on_line).map(clean)
}

fn transcript_of(app: &AppHandle, id: &str) -> Result<PathBuf, String> {
    crate::calls::transcript(&crate::project_dir(app)?, id)
}

/// Settings > Call recording > Google Drive: the Google accounts and which allowed Drive.
#[tauri::command]
pub fn pn_drive_status() -> Result<Value, String> {
    let data = gcal::data_dir()?;
    let accounts: Vec<gcal::AccountView> = gcal::load(&data).iter().map(gcal::view).collect();
    Ok(json!({ "enabled": gcal::client().is_some(), "accounts": accounts }))
}

/// Allow Drive for an account (or a new one): the same Google sign-in with drive.file added.
#[tauri::command]
pub async fn pn_drive_allow(bundled: State<'_, crate::Bundled>, email: Option<String>) -> Result<gcal::AccountView, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || gcal::signin(bundled, email, &["drive"])).await.map_err(|e| e.to_string())?
}

/// Each Drive account's Pacenote folder as Drive answers now.
#[tauri::command]
pub async fn pn_drive_roots(bundled: State<'_, crate::Bundled>) -> Result<Value, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || step(bundled, &["root"], |_| {})).await.map_err(|e| e.to_string())?
}

/// Use default: forget the account's folders (the next upload finds or makes My Drive > Pacenote again).
#[tauri::command]
pub async fn pn_drive_reset(bundled: State<'_, crate::Bundled>, email: String) -> Result<Value, String> {
    let bundled = bundled.0.clone();
    let email = gcal::clean_email(&email)?;
    tauri::async_runtime::spawn_blocking(move || {
        let core = crate::sidecar::probe_here(bundled)?;
        let data = gcal::data_dir()?;
        let d = data.display().to_string();
        gcal::run_core(gcal::module_cmd(&core.python, &core.root, &data, "livetips_m0.gdrive", &["reset", "--data", &d, "--email", &email]), &json!({}), |_| {})
    })
    .await
    .map_err(|e| e.to_string())?
}

/// The call page's Drive line, from the call's files only.
#[tauri::command]
pub async fn pn_drive_call(app: AppHandle, bundled: State<'_, crate::Bundled>, id: String) -> Result<Value, String> {
    let md = transcript_of(&app, &id)?;
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let core = crate::sidecar::probe_here(bundled)?;
        let data = gcal::data_dir()?;
        let (d, m) = (data.display().to_string(), md.display().to_string());
        gcal::run_core(gcal::module_cmd(&core.python, &core.root, &data, "livetips_m0.gdrive", &["view", "--data", &d, "--transcript", &m]), &json!({}), |_| {})
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Copy to Drive (or Create a new folder with `recreate`) from the call page; progress goes out as `pn://drive-progress`.
#[tauri::command]
pub async fn pn_drive_upload(app: AppHandle, bundled: State<'_, crate::Bundled>, id: String, recreate: Option<bool>) -> Result<Value, String> {
    let md = transcript_of(&app, &id)?;
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || run_upload(&app, bundled, &md, recreate.unwrap_or(false))).await.map_err(|e| e.to_string())?
}

fn run_upload(app: &AppHandle, bundled: Option<PathBuf>, md: &Path, recreate: bool) -> Result<Value, String> {
    let m = md.display().to_string();
    let file = m.clone();
    let r = step(bundled, &[if recreate { "recreate" } else { "upload" }, "--transcript", &m], |v| {
        if let Some(p) = v.get("progress") {
            let _ = app.emit("pn://drive-progress", json!({ "file": file, "progress": p }));
        }
    })?;
    let _ = app.emit("pn://drive-done", json!({ "file": m, "result": r }));
    Ok(r)
}

/// Opens a Drive link in the default browser.
#[tauri::command]
pub fn pn_drive_open(url: String) -> Result<(), String> {
    if !drive_url(&url) {
        return Err("not a Google Drive link".into());
    }
    gcal::open_url(&url)
}

/// After a call (its notes are written): the copy goes up by itself when Settings say "automatically", or only the
/// transcript when "Transcript in Drive" is "For every call". Waits 40 s first, as the Mac does, for the speaker names
/// (`<stem>.named.md`). Nothing happens without a Google account that allowed Drive.
pub fn after_call(app: &AppHandle, data: &Path, md: &Path) {
    let s: Value = std::fs::read(data.join("recording.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or(Value::Null);
    let auto = s["drive"].as_str() == Some("auto");
    let every = s["transcriptDrive"].as_str() == Some("every_call");
    if !(auto || every) || gcal::client().is_none() || !gcal::load(data).iter().any(|a| a.scopes.iter().any(|x| x == gcal::DRIVE_SCOPE)) {
        return;
    }
    let (app, md) = (app.clone(), md.to_path_buf());
    let bundled = app.try_state::<crate::Bundled>().and_then(|b| b.0.clone());
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_secs(40));
        let r = if auto {
            run_upload(&app, bundled, &md, false)
        } else {
            let m = md.display().to_string();
            step(bundled, &["transcript", "--transcript", &m, "--create"], |_| {})
        };
        if let Ok(data) = gcal::data_dir() {
            let line = match &r { Ok(v) => format!("drive: {}", v), Err(e) => format!("drive: {e}") };
            crate::tips::log_window(&data, &line);
        }
    });
}

/// A Word file made into a Google Doc in My Drive of the Drive account (the core's `livetips_m0.gdocs`), then opened
/// in the browser. Answers the core's line: {ok, link, account} or {ok: false, error}.
pub fn google_doc(core: &crate::sidecar::Core, data: &Path, docx: &Path, title: &str) -> Result<Value, String> {
    let client = gcal::client().ok_or("Google sign-in is off in this build")?;
    let (d, f) = (data.display().to_string(), docx.display().to_string());
    let req = request(&client, &gcal::with_tokens(gcal::load(data)));
    let v = clean(gcal::run_core(gcal::module_cmd(&core.python, &core.root, data, "livetips_m0.gdocs", &["export", "--data", &d, "--file", &f, "--title", title]), &req, |_| {})?);
    if let Some(link) = v["link"].as_str().filter(|l| drive_url(l)) {
        let _ = gcal::open_url(link);
    }
    Ok(v)
}

/// Export > Google Doc of a call's notes (C3): the edited export text as Word, made into a Google Doc.
#[tauri::command]
pub async fn pn_google_doc(bundled: State<'_, crate::Bundled>, text: String, title: String) -> Result<Value, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let core = crate::sidecar::probe_here(bundled)?;
        let data = gcal::data_dir()?;
        let dir = data.join("tmp").join(format!("gdoc-{}-{}", std::process::id(), gcal::now_s()));
        std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
        let docx = dir.join("notes.docx");
        let mut c = crate::history::module_cmd(&core.python, &core.root, &data, "livetips_m0.doc_export");
        c.args(["save", "--format", "docx", "--title", &title]).arg("--path").arg(&docx);
        let r = crate::winact::run_text(c, &text).and_then(|_| google_doc(&core, &data, &docx, &title));
        let _ = std::fs::remove_dir_all(&dir);
        r
    })
    .await
    .map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_drive_links_open() {
        assert!(drive_url("https://drive.google.com/file/d/abc/view"));
        assert!(drive_url("https://docs.google.com/document/d/abc/edit"));
        assert!(!drive_url("http://drive.google.com/x"));
        assert!(!drive_url("https://drive.google.com.evil.example/x"));
        assert!(!drive_url("https://evil.example/?https://drive.google.com/"));
        assert!(!drive_url("https://drive.google.com/x\" onload"));
    }

    #[test]
    fn the_request_carries_tokens_and_answers_do_not() {
        let a = gcal::Account { email: "mike@example.com".into(), scopes: vec![gcal::DRIVE_SCOPE.into()], ..Default::default() };
        let r = request(&("cid".into(), "cs".into()), &[(a, Some("rt".into()))]);
        assert_eq!(r["accounts"][0]["refresh_token"], "rt");
        assert_eq!(r["client"]["client_id"], "cid");
        let c = clean(json!({"ok": true, "link": "https://drive.google.com/x", "refresh_token": "rt", "access_token": "at"}));
        assert_eq!(c, json!({"ok": true, "link": "https://drive.google.com/x"}));
    }

    #[test]
    fn an_account_view_says_whether_drive_was_allowed() {
        let a = gcal::Account { email: "mike@example.com".into(), scopes: vec![gcal::DRIVE_SCOPE.into()], ..Default::default() };
        assert!(gcal::view(&a).drive);
        assert!(!gcal::view(&gcal::Account { email: "e@x.com".into(), ..Default::default() }).drive);
    }
}
