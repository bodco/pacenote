//! Slice 4 (parity F2, C8): Notion, the shell's half. The logic is the core's `livetips_m0.notion_link` (Connect with
//! Notion through the Pacenote server, the Mac's NotionAuth; the pasted integration key under Advanced) and
//! `livetips_m0.wrapup_notion` (the call's page in the Meetings database after the notes). This file keeps the OAuth
//! pair and the pasted key in Credential Manager (`<credentialTarget>/notion_oauth`, `/notion_token`, the Keychain items
//! notionOAuth and notionToken on the Mac), the choices without secrets in `<data>/state/notion.json`, and hands a
//! token to the core over stdin, or to wrapup_notion as NOTION_TOKEN in its own environment only.

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

/// What Settings chose, without a secret.
#[derive(Serialize, Deserialize, Clone, Debug, PartialEq)]
pub struct Choice {
    #[serde(default)]
    pub workspace: String,
    #[serde(default)]
    pub meetings_db: String,
    #[serde(default)]
    pub meetings_name: String,
    /// After a call, write its page to the Meetings database (the Mac's "Write to Notion after the call").
    #[serde(default = "yes")]
    pub after_call: bool,
}

fn yes() -> bool {
    true
}

impl Default for Choice {
    fn default() -> Self {
        Choice { workspace: String::new(), meetings_db: String::new(), meetings_name: String::new(), after_call: true }
    }
}

pub fn choice_path(data: &Path) -> PathBuf {
    data.join("state").join("notion.json")
}

pub fn load(data: &Path) -> Choice {
    std::fs::read(choice_path(data)).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default()
}

pub fn save(data: &Path, c: &Choice) -> Result<(), String> {
    let p = choice_path(data);
    std::fs::create_dir_all(p.parent().unwrap()).map_err(|e| e.to_string())?;
    let tmp = p.with_extension("json.tmp");
    std::fs::write(&tmp, serde_json::to_vec_pretty(c).map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
    std::fs::rename(&tmp, &p).map_err(|e| e.to_string())
}

pub fn oauth_target(cred: &str) -> String {
    format!("{cred}/notion_oauth")
}

pub fn key_target(cred: &str) -> String {
    format!("{cred}/notion_token")
}

/// A Notion data source id as Notion gives it (32 hex, dashes allowed).
pub fn clean_id(s: &str) -> Result<String, String> {
    let t = s.trim();
    let hex: String = t.chars().filter(|c| *c != '-').collect();
    if hex.len() == 32 && hex.chars().all(|c| c.is_ascii_hexdigit()) {
        Ok(t.to_string())
    } else {
        Err("bad Notion database id".into())
    }
}

/// The core's answer, split: the record, the session to keep (rotated or ended) and the rest for the page.
pub struct Split {
    pub record: Option<String>,
    pub session: crate::account::Keep,
    pub page: Value,
}

pub fn split(mut answer: Value) -> Split {
    let record = answer.get("record").filter(|r| r.get("access_token").and_then(|t| t.as_str()).is_some_and(|t| !t.is_empty())).map(|r| r.to_string());
    if let Some(o) = answer.as_object_mut() {
        o.remove("record");
        o.remove("token");
    }
    let (session, page) = crate::account::outcome(answer);
    Split { record, session, page }
}

/// Only Notion's own consent page opens in the browser.
pub fn notion_url(url: &str) -> bool {
    url.strip_prefix("https://").and_then(|r| r.split('/').next()).is_some_and(|h| h == "api.notion.com" || h.ends_with(".notion.com"))
}

pub fn core_cmd(python: &Path, root: &Path, data: &Path, api: &str, sub: &str) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.notion_link"]);
    if !api.is_empty() {
        c.args(["--api", api]);
    }
    c.arg(sub).current_dir(root.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("NOTION_TOKEN").env("PYTHONDONTWRITEBYTECODE", "1").stdin(Stdio::piped());
    c
}

/// `python -m livetips_m0.wrapup_notion --md <transcript> --lt <python> <data>/bin/lt --meetings-db <id> [--notes
/// failed]`, NOTION_TOKEN in this child's environment only, as CallEngine.writeToNotionNow on the Mac.
pub fn wrapup(python: &Path, core: &Path, data: &Path, md: &Path, meetings_db: &str, notes_ok: bool, token: &str) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.wrapup_notion", "--md"]).arg(md).arg("--lt").arg(python).arg(data.join("bin").join("lt"));
    c.args(["--meetings-db", meetings_db]);
    if !notes_ok {
        c.args(["--notes", "failed"]);
    }
    c.current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").env("NOTION_TOKEN", token).env("PYTHONDONTWRITEBYTECODE", "1");
    c
}

/// The page line of wrapup_notion's last JSON line: (ok, url, error).
pub fn wrapup_result(out: &str) -> (bool, Option<String>, Option<String>) {
    let v = out.lines().rev().find_map(|l| serde_json::from_str::<Value>(l.trim()).ok().filter(|v| v.is_object()));
    match v {
        Some(v) => {
            let ok = v.get("ok").and_then(|b| b.as_bool()) == Some(true);
            let url = v.get("url").and_then(|u| u.as_str()).filter(|u| u.starts_with("https://")).map(String::from);
            let err = v.get("error").and_then(|e| e.as_str()).map(|e| e.chars().take(200).collect());
            (ok, url, err)
        }
        None => (false, None, Some("Notion: no answer (see logs/notion.log)".into())),
    }
}

// ------------------------------------------------------------------ commands

/// Pacenote's root page in Notion (from the Connect with Notion record, never a secret by itself), for the local copy.
pub fn root_page() -> Option<String> {
    let line = crate::line::current();
    let rec = get(&oauth_target(&line.credential_target)).and_then(|s| serde_json::from_str::<Value>(&s).ok())?;
    rec.get("root_page_id").and_then(|v| v.as_str()).filter(|s| !s.is_empty()).map(String::from)
}

fn data_dir() -> Result<PathBuf, String> {
    let d = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
    std::fs::create_dir_all(&d).map_err(|e| e.to_string())?;
    Ok(d)
}

#[cfg(windows)]
fn get(t: &str) -> Option<String> {
    crate::secret::get(t).ok().flatten()
}
#[cfg(not(windows))]
fn get(_t: &str) -> Option<String> {
    None
}
#[cfg(windows)]
fn set(t: &str, v: &str) -> Result<(), String> {
    crate::secret::set(t, &crate::line::current().product_name, v)
}
#[cfg(not(windows))]
fn set(_t: &str, _v: &str) -> Result<(), String> {
    Ok(())
}
#[cfg(windows)]
fn del(t: &str) -> Result<(), String> {
    crate::secret::delete(t)
}
#[cfg(not(windows))]
fn del(_t: &str) -> Result<(), String> {
    Ok(())
}

/// Keeps what an answer of the core carries: a new pair, a rotated or ended Pacenote session.
fn keep(s: &Split) -> Result<(), String> {
    let line = crate::line::current();
    if let Some(r) = &s.record {
        set(&oauth_target(&line.credential_target), r)?;
    }
    let st = crate::account::session_target(&line.credential_target);
    match &s.session {
        crate::account::Keep::Save(v) => set(&st, v)?,
        crate::account::Keep::Forget => del(&st)?,
        crate::account::Keep::Leave => {}
    }
    Ok(())
}

fn request(extra: Value) -> Value {
    let line = crate::line::current();
    let mut r = extra.as_object().cloned().unwrap_or_default();
    let session = get(&crate::account::session_target(&line.credential_target)).and_then(|s| serde_json::from_str::<Value>(&s).ok());
    if let Some(s) = session.filter(|v| v.is_object()) {
        r.insert("session".into(), s);
    }
    if let Some(rec) = get(&oauth_target(&line.credential_target)).and_then(|s| serde_json::from_str::<Value>(&s).ok()) {
        r.insert("record".into(), rec);
    }
    if let Some(k) = get(&key_target(&line.credential_target)) {
        r.insert("manual".into(), json!(k));
    }
    Value::Object(r)
}

#[derive(Serialize)]
pub struct Status {
    /// False when this build has no Pacenote server: Connect with Notion needs it, the pasted key still works.
    server: bool,
    signed_in: bool,
    /// oauth | manual | none
    source: String,
    choice: Choice,
}

fn status_now() -> Result<Status, String> {
    let line = crate::line::current();
    let cred = &line.credential_target;
    let source = if get(&oauth_target(cred)).is_some() {
        "oauth"
    } else if get(&key_target(cred)).is_some() {
        "manual"
    } else {
        "none"
    };
    Ok(Status {
        server: !line.api.is_empty(),
        signed_in: get(&crate::account::session_target(cred)).is_some(),
        source: source.into(),
        choice: load(&data_dir()?),
    })
}

#[tauri::command]
pub fn pn_notion_status() -> Result<Status, String> {
    status_now()
}

/// Connect with Notion: the core opens a receiver on 127.0.0.1, asks the server for Notion's consent page, the shell
/// opens it in the default browser, the core claims the pair and makes the Pacenote page and Meetings database.
#[tauri::command]
pub async fn pn_notion_connect(bundled: tauri::State<'_, crate::Bundled>) -> Result<Value, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let core = crate::sidecar::probe_here(bundled)?;
        let data = data_dir()?;
        let line = crate::line::current();
        let mut c = load(&data);
        let req = request(json!({ "meetings_db": c.meetings_db }));
        let mut open_err = None;
        let r = crate::gcal::run_core(core_cmd(&core.python, &core.root, &data, &line.api, "connect"), &req, |v| {
            if let Some(u) = v.get("open").and_then(|u| u.as_str()) {
                open_err = if notion_url(u) { crate::gcal::open_url(u).err() } else { Some("refused to open a non-Notion page".into()) };
            }
        })?;
        if let Some(e) = open_err {
            return Err(e);
        }
        let s = split(r);
        keep(&s)?;
        let p = &s.page;
        if p.get("ok").and_then(|b| b.as_bool()) != Some(true) {
            return Err(format!("notion_{}", p.get("error").and_then(|e| e.as_str()).unwrap_or("failed")));
        }
        c.workspace = p.get("workspace").and_then(|w| w.as_str()).unwrap_or("").into();
        if let Some(db) = p.get("meetings_db").and_then(|d| d.as_str()).filter(|d| !d.is_empty()) {
            c.meetings_db = db.into();
            c.meetings_name = p.get("meetings_name").and_then(|d| d.as_str()).unwrap_or("Meetings").into();
        }
        save(&data, &c)?;
        Ok(s.page)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// The pasted integration key (Advanced): checked with Notion first, then kept in Credential Manager.
#[tauri::command]
pub async fn pn_notion_key(bundled: tauri::State<'_, crate::Bundled>, key: String) -> Result<Value, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let core = crate::sidecar::probe_here(bundled)?;
        let data = data_dir()?;
        let r = crate::gcal::run_core(core_cmd(&core.python, &core.root, &data, "", "key"), &json!({ "token": key.trim() }), |_| {})?;
        if r.get("ok").and_then(|b| b.as_bool()) != Some(true) {
            return Err(format!("notion_{}", r.get("error").and_then(|e| e.as_str()).unwrap_or("failed")));
        }
        set(&key_target(&crate::line::current().credential_target), key.trim())?;
        let mut c = load(&data);
        c.workspace = r.get("workspace").and_then(|w| w.as_str()).unwrap_or("").into();
        save(&data, &c)?;
        Ok(r)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// A token for a Notion step now: the OAuth one (checked, refreshed through the server) or the pasted key.
pub fn token_now(python: &Path, root: &Path, data: &Path) -> Result<(String, bool), String> {
    let line = crate::line::current();
    let r = crate::gcal::run_core(core_cmd(python, root, data, &line.api, "token"), &request(json!({})), |_| {})?;
    let tok = r.get("token").and_then(|t| t.as_str()).map(String::from);
    let oauth = r.get("source").and_then(|s| s.as_str()) == Some("oauth");
    let s = split(r);
    keep(&s)?;
    match tok {
        Some(t) if s.page.get("ok").and_then(|b| b.as_bool()) == Some(true) => Ok((t, oauth)),
        _ => Err(format!("notion_{}", s.page.get("error").and_then(|e| e.as_str()).unwrap_or("failed"))),
    }
}

/// The databases the connection can see, for the Meetings picker.
#[tauri::command]
pub async fn pn_notion_databases(bundled: tauri::State<'_, crate::Bundled>) -> Result<Value, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let core = crate::sidecar::probe_here(bundled)?;
        let data = data_dir()?;
        let (tok, oauth) = token_now(&core.python, &core.root, &data)?;
        let r = crate::gcal::run_core(core_cmd(&core.python, &core.root, &data, "", "databases"), &json!({ "token": tok, "oauth": oauth }), |_| {})?;
        if r.get("ok").and_then(|b| b.as_bool()) != Some(true) {
            return Err(format!("notion_{}", r.get("error").and_then(|e| e.as_str()).unwrap_or("failed")));
        }
        Ok(r.get("databases").cloned().unwrap_or(json!([])))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
pub fn pn_notion_set(meetings_db: Option<String>, meetings_name: Option<String>, after_call: Option<bool>) -> Result<(), String> {
    let data = data_dir()?;
    let mut c = load(&data);
    if let Some(db) = meetings_db {
        c.meetings_db = if db.is_empty() { db } else { clean_id(&db)? };
        c.meetings_name = meetings_name.unwrap_or_default().chars().take(200).collect();
    }
    if let Some(a) = after_call {
        c.after_call = a;
    }
    save(&data, &c)
}

/// Disconnect: both secrets go from Credential Manager and the choices from the line's folder. Pacenote's access in
/// Notion itself is removed in Notion (Settings > Connections), as on the Mac.
#[tauri::command]
pub fn pn_notion_disconnect() -> Result<(), String> {
    let cred = crate::line::current().credential_target;
    del(&oauth_target(&cred))?;
    del(&key_target(&cred))?;
    let data = data_dir()?;
    let _ = std::fs::remove_file(choice_path(&data));
    Ok(())
}

/// Notion pages the after-call line may open (wrapup_notion's url): Notion's own hosts over https only.
pub fn page_url(url: &str) -> bool {
    url.strip_prefix("https://").and_then(|r| r.split(['/', '?', '#']).next()).is_some_and(|h| {
        h == "notion.so" || h.ends_with(".notion.so") || h == "notion.site" || h.ends_with(".notion.site")
    })
}

#[tauri::command]
pub fn pn_notion_open(url: String) -> Result<(), String> {
    if !page_url(&url) {
        return Err("not a Notion page".into());
    }
    crate::gcal::open_url(&url)
}

/// The last JSON object line of a core run.
pub fn last_line(out: &str) -> Option<String> {
    out.lines().rev().map(str::trim).find(|l| serde_json::from_str::<Value>(l).map(|v| v.is_object()).unwrap_or(false)).map(String::from)
}

/// W15 (C11): one step of the core's `livetips_m0.call_delete_notion` (remember, plan, delete) for a call.
pub fn delete_cmd(python: &Path, core: &Path, data: &Path, op: &str, md: &Path) -> Command {
    let mut c = crate::history::module_cmd(python, core, data, "livetips_m0.call_delete_notion");
    c.arg(op).arg("--md").arg(md);
    c
}

/// W15 (C11, PB-6 4.4): the Notion step of Delete call with a fresh token in this child only; never logged.
/// `op` "delete" is the call's page, "extras" the decision and risk pages made from the call.
pub fn delete_now(python: &Path, core: &Path, data: &Path, op: &str, md: &Path) -> Command {
    let mut c = delete_cmd(python, core, data, op, md);
    if let Ok((tok, _)) = token_now(python, core, data) {
        c.env("NOTION_TOKEN", tok);
    } else {
        c.env_remove("NOTION_TOKEN");
    }
    c
}

#[derive(Serialize, Clone)]
pub struct NotionDone {
    pub ok: bool,
    pub url: Option<String>,
    pub error: Option<String>,
}

/// After a call's notes: its page in the Meetings database, when Notion is connected, a database is chosen and the
/// after-call write is on. None when nothing was to be written.
pub fn after_call(python: &Path, core: &Path, data: &Path, md: &Path, notes_ok: bool) -> Option<NotionDone> {
    let c = load(data);
    if !c.after_call || c.meetings_db.is_empty() {
        return None;
    }
    let tok = match token_now(python, core, data) {
        Ok((t, _)) => t,
        Err(e) if e == "notion_not_connected" => return None,
        Err(e) => return Some(NotionDone { ok: false, url: None, error: Some(e) }),
    };
    let out = wrapup(python, core, data, md, &c.meetings_db, notes_ok, &tok).output();
    let _ = std::fs::create_dir_all(data.join("logs"));
    match out {
        Ok(o) => {
            let _ = std::fs::write(data.join("logs").join("notion.log"), &o.stderr);
            let out = String::from_utf8_lossy(&o.stdout);
            let (ok, url, error) = wrapup_result(&out);
            if ok {
                // W15 (C11): the call's page is remembered for Delete call (url, page_id, created)
                if let Some(line) = last_line(&out) {
                    let mut c = delete_cmd(python, core, data, "remember", md);
                    c.arg("--result").arg(line);
                    let _ = c.output();
                }
            }
            Some(NotionDone { ok, url, error })
        }
        Err(e) => Some(NotionDone { ok: false, url: None, error: Some(format!("Notion: {e}")) }),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-notion-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn the_last_json_line_is_the_result() {
        assert_eq!(last_line("log\n{\"ok\":true,\"url\":\"https://x\"}\n\n").as_deref(), Some(r#"{"ok":true,"url":"https://x"}"#));
        assert_eq!(last_line("nothing"), None);
    }

    #[test]
    fn the_choice_file_holds_no_secret_and_defaults_to_writing_after_the_call() {
        let d = tmp("choice");
        assert_eq!(load(&d), Choice::default());
        assert!(load(&d).after_call);
        let c = Choice { workspace: "Acme".into(), meetings_db: "0123456789abcdef0123456789abcdef".into(), meetings_name: "Meetings".into(), after_call: false };
        save(&d, &c).unwrap();
        assert_eq!(load(&d), c);
        let t = fs::read_to_string(choice_path(&d)).unwrap();
        assert!(!t.contains("token") && !t.contains("ntn_"));
    }

    #[test]
    fn ids_targets_and_pages() {
        assert!(clean_id("01234567-89ab-cdef-0123-456789abcdef").is_ok());
        assert!(clean_id("../x").is_err() && clean_id("0123").is_err());
        assert_eq!(oauth_target("Pacenote Dev"), "Pacenote Dev/notion_oauth");
        assert_eq!(key_target("Pacenote Dev"), "Pacenote Dev/notion_token");
        assert!(notion_url("https://api.notion.com/v1/oauth/authorize?x=1"));
        assert!(!notion_url("https://evil.example.com/api.notion.com") && !notion_url("http://api.notion.com/x"));
        assert!(page_url("https://www.notion.so/acme/Weekly-0123") && page_url("https://acme.notion.site/x"));
        assert!(!page_url("https://notion.so.evil.example.com/x") && !page_url("http://www.notion.so/x"));
    }

    #[test]
    fn the_page_never_sees_the_pair_or_the_session() {
        let s = split(json!({"ok": true, "record": {"access_token": "ntn_a", "refresh_token": "r"}, "session": {"refresh_token": "pnr_2"}, "token": "ntn_a", "workspace": "Acme"}));
        assert!(s.record.unwrap().contains("ntn_a"));
        assert_eq!(s.session, crate::account::Keep::Save(json!({"refresh_token": "pnr_2"}).to_string()));
        assert_eq!(s.page, json!({"ok": true, "workspace": "Acme"}));
        let s = split(json!({"ok": false, "error": "sign_in", "ended": true}));
        assert!(s.record.is_none() && s.session == crate::account::Keep::Forget);
    }

    #[test]
    fn wrapup_gets_the_token_by_env_only_and_reads_its_last_line() {
        let d = tmp("wrap");
        let c = wrapup(Path::new("python"), &d, &d, &d.join("call.md"), "ds1", false, "ntn_secret");
        let args: Vec<String> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert!(!args.iter().any(|a| a.contains("ntn_secret")));
        assert!(args.windows(2).any(|w| w[0] == "--meetings-db" && w[1] == "ds1"));
        assert!(args.windows(2).any(|w| w[0] == "--notes" && w[1] == "failed"));
        let env: Vec<_> = c.get_envs().filter(|(k, _)| *k == "NOTION_TOKEN").collect();
        assert_eq!(env.len(), 1);
        assert_eq!(wrapup_result("log\n{\"ok\": true, \"url\": \"https://www.notion.so/x\"}\n"), (true, Some("https://www.notion.so/x".into()), None));
        assert_eq!(wrapup_result("{\"ok\": false, \"error\": \"no db\"}").2.as_deref(), Some("no db"));
        assert!(!wrapup_result("").0);
    }
}
