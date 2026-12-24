//! G8 (M2, the Pacenote server alone): a call of such a project records into the temporary workspace
//! `<data>\workspace\<projectID>` (the core's `livetips_m0.workspace_m2`, the Mac's WorkspaceService). Its files stay
//! `pending` until the server confirmed and read them back; only then does the after-call pass remove them, each one
//! hashed again first. Nothing here waits on the network: a call starts and ends with the server down.
use serde_json::{json, Value};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::Mutex;
use std::time::Duration;

/// D6: a pass every 5 minutes while anything waits (WorkspaceService.uploadEvery).
pub const UPLOAD_EVERY: Duration = Duration::from_secs(300);
/// A day of passes at most per thread; the next call or the next start asks again.
pub const UPLOAD_MAX: u32 = 288;

/// One run of `livetips_m0.workspace_m2`: one JSON request on stdin, one JSON line back.
pub fn run(python: &Path, core: &Path, data: &Path, req: &Value) -> Result<Value, String> {
    let mut c = crate::history::module_cmd(python, core, data, "livetips_m0.workspace_m2");
    c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut child = c.spawn().map_err(|e| format!("workspace: {e}"))?;
    let _ = crate::job::adopt(&child);
    if let Some(mut i) = child.stdin.take() {
        i.write_all(format!("{req}\n").as_bytes()).map_err(|e| format!("workspace: {e}"))?;
    }
    let out = child.wait_with_output().map_err(|e| format!("workspace: {e}"))?;
    let text = String::from_utf8_lossy(&out.stdout);
    let last = text.lines().rev().find(|l| !l.trim().is_empty()).unwrap_or("");
    serde_json::from_str(last).map_err(|_| "workspace: the core did not answer".to_string())
}

/// The folder a call of `slug` records into when the project is kept on the server alone, created; None otherwise
/// (the project's own folder, as before). A failure to make the folder is an error: the call does not start in
/// the wrong place.
pub fn place(python: &Path, core: &Path, data: &Path, slug: &str) -> Result<Option<PathBuf>, String> {
    let a = run(python, core, data, &json!({ "op": "place", "slug": slug }))?;
    place_of(&a)
}

pub fn place_of(a: &Value) -> Result<Option<PathBuf>, String> {
    if a["ok"].as_bool() != Some(true) {
        return match a["error"].as_str() {
            Some("unknown_project") => Ok(None),
            Some(e) => Err(format!("workspace: {e}")),
            None => Err("workspace: no answer".into()),
        };
    }
    Ok(a["dir"].as_str().filter(|d| !d.is_empty()).map(PathBuf::from))
}

/// After the recorder ended (before the notes): the call's files are pending. Logged, never fatal: the crash scan
/// and every pass register them again.
pub fn register(python: &Path, core: &Path, data: &Path, md: &Path) -> Value {
    run(python, core, data, &json!({ "op": "register", "md": md.display().to_string() }))
        .unwrap_or_else(|e| json!({ "ok": false, "error": e }))
}

/// The project of a call file: its root first, then its workspace folder. None for an unknown place.
pub fn slug_of(python: &Path, core: &Path, data: &Path, path: &Path) -> Option<String> {
    let a = run(python, core, data, &json!({ "op": "of_path", "path": path.display().to_string() })).ok()?;
    a["slug"].as_str().filter(|s| !s.is_empty()).map(String::from)
}

/// How many files of a project still wait for the server, from an after-call answer.
pub fn waiting_of(answer: &Value) -> u64 {
    answer["waiting"]["files"].as_u64().unwrap_or(0)
}

/// Home's list of calls may have changed (a pass removed a call, the index was rebuilt): the window reads it again
/// (`pn://m2-calls`, App.tsx). Set once at start with the app's handle.
static CHANGED: std::sync::OnceLock<Box<dyn Fn() + Send + Sync>> = std::sync::OnceLock::new();

pub fn on_changed(f: impl Fn() + Send + Sync + 'static) {
    let _ = CHANGED.set(Box::new(f));
}

pub fn changed() {
    if let Some(f) = CHANGED.get() {
        f();
    }
}

/// For the window log: the code of an answer that is not ok (QA of 7736983c: an `ok: false` was never logged). Only
/// the core's own short code (letters, digits, `_`, `-`, space, at most 60), never a server text or a path.
pub fn refusal(a: &Value) -> Option<String> {
    if a["ok"].as_bool() == Some(true) && a["down"] != true {
        return None;
    }
    let plain = |e: &str| !e.is_empty() && e.len() <= 60 && e.chars().all(|c| c.is_ascii_alphanumeric() || " _-".contains(c));
    // where it stopped (m2_calls: context, list, index, call_list, pick, fetch, open), the counts, the download reasons
    let mut tail = String::new();
    if let Some(s) = a["stage"].as_str().filter(|s| plain(s)) {
        tail += &format!(" at {s}");
    }
    for k in ["objects", "picks", "text", "named"] {
        if let Some(n) = a[k].as_u64() {
            tail += &format!(" {k}={n}");
        }
    }
    let reasons: Vec<&str> = a["reasons"].as_array().map(|r| r.iter().filter_map(|x| x.as_str()).filter(|x| plain(x)).take(5).collect()).unwrap_or_default();
    if !reasons.is_empty() {
        tail += &format!(" reasons={}", reasons.join(","));
    }
    if a["down"] == true || a["offline"] == true {
        return Some(format!("down{tail}"));
    }
    let e = a["error"].as_str().unwrap_or("");
    let code = a["code"].as_i64().map(|c| format!(" {c}")).unwrap_or_default();
    Some(format!("{}{code}{tail}", if plain(e) { e } else { "error" }))
}

/// The calls whose every file the server confirmed that stay on this PC only for their Continue offer (60 minutes).
pub fn held_of(answer: &Value) -> u64 {
    answer["waiting"]["held"].as_u64().unwrap_or(0)
}

/// A pass is asked again: paused (PB-279), files still waiting, a call held for its Continue offer (the pass after the
/// offer removes it), or no answer from the server (offline, an error).
/// Signed out or locked asks nothing: the next sign-in, call or start does.
pub fn again(answer: &Result<Value, String>) -> bool {
    match answer {
        Err(_) => true,
        Ok(a) if a["signed_in"].as_bool() == Some(false) || a["error"].as_str() == Some("locked") => false,
        Ok(a) if a["skipped"].is_string() => false,
        Ok(a) => crate::sx3::paused_of(a).is_some() || waiting_of(a) > 0 || held_of(a) > 0 || a["ok"].as_bool() != Some(true),
    }
}

static UPLOADING: Mutex<Vec<String>> = Mutex::new(Vec::new());

/// One thread per project: an after-call pass every `UPLOAD_EVERY` until nothing waits (or `UPLOAD_MAX`).
pub fn keep_uploading(python: PathBuf, core: PathBuf, data: PathBuf, version: String, slug: String, mut on_event: impl FnMut(Value) + Send + 'static) {
    {
        let mut r = UPLOADING.lock().unwrap_or_else(|e| e.into_inner());
        if r.contains(&slug) {
            return;
        }
        r.push(slug.clone());
    }
    std::thread::spawn(move || {
        for _ in 0..UPLOAD_MAX {
            std::thread::sleep(UPLOAD_EVERY);
            let a = crate::sx3::run(&python, &core, &data, &crate::line::current(), &version, "after_call", &slug, &json!({}), &mut on_event);
            changed();
            if !again(&a) {
                break;
            }
        }
        UPLOADING.lock().unwrap_or_else(|e| e.into_inner()).retain(|s| s != &slug);
    });
}

/// The `live` folders of the temporary workspace (`<data>\workspace\<projectID>\live`): the judge's leftovers and the
/// hourly analytics read the calls there too. Opened copies (`.open`) and service folders are not calls.
pub fn live_folders(data: &Path) -> Vec<PathBuf> {
    let Ok(rd) = std::fs::read_dir(data.join("workspace")) else { return vec![] };
    let mut out: Vec<PathBuf> = rd
        .filter_map(|e| e.ok())
        .filter(|e| !e.file_name().to_string_lossy().starts_with('.'))
        .map(|e| e.path().join("live"))
        .filter(|p| p.is_dir())
        .collect();
    out.sort();
    out
}

/// A file of the temporary workspace (`<data>\workspace\...`), not of a project folder.
pub fn in_workspace(data: &Path, file: &Path) -> bool {
    file.starts_with(data.join("workspace"))
}

/// WorkspaceService.projectID, as `workspace_m2.project_id`: `evidence_uid`, else the slug; letters, digits, `-` and
/// `_` only, at most 80; "project" when nothing is left.
pub fn project_id(p: &Value) -> String {
    let raw = p["evidence_uid"].as_str().or(p["evidenceUid"].as_str()).filter(|s| !s.is_empty()).or(p["slug"].as_str()).unwrap_or("");
    let id: String = raw.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-' || *c == '_').take(80).collect();
    if id.chars().all(|c| c == '-' || c == '_') { "project".into() } else { id }
}

/// Does a call start need the core's `place` for this project: only a project kept on the server alone, or when
/// projects.json cannot be read (the core then answers as before). Review of 53f7eb92: every start ran the core, about
/// 0.4 s, and any error of it stopped the start of a local project too.
pub fn needs_place(data: &Path, slug: &str) -> bool {
    let reg: Option<Value> = std::fs::read(data.join("projects.json")).ok().and_then(|b| serde_json::from_slice(&b).ok());
    match reg {
        None => true,
        Some(r) => r["projects"].as_array().and_then(|ps| ps.iter().find(|p| p["slug"] == slug)).is_some_and(|p| p["storage_mode"] == "server"),
    }
}

fn project(data: &Path, slug: &str) -> Option<Value> {
    let reg: Value = std::fs::read(data.join("projects.json")).ok().and_then(|b| serde_json::from_slice(&b).ok())?;
    reg["projects"].as_array()?.iter().find(|p| p["slug"] == slug).cloned()
}

/// The project's folder in the temporary workspace (`<data>\workspace\<projectID>`), when it has one: the calls of a
/// project kept on the server alone wait there for the upload. A project that left M2 keeps reading it until it is empty.
pub fn folder_of(data: &Path, slug: &str) -> Option<PathBuf> {
    let d = data.join("workspace").join(project_id(&project(data, slug)?));
    d.is_dir().then_some(d)
}

/// The project's own calls whose files left this PC after a verified upload (`state/m2-calls.json`, rows with
/// `removed`): the list shows them as kept on the server; their page brings the text back first (`m2_calls open`).
pub fn removed_rows(data: &Path, slug: &str) -> Vec<crate::calls::CallRow> {
    let doc: Value = std::fs::read(data.join("state").join("m2-calls.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    let Some(calls) = doc["calls"].as_object() else { return vec![] };
    calls
        .values()
        .filter(|r| r["slug"] == slug && r["removed"].as_str().is_some_and(|s| !s.is_empty()))
        .filter_map(|r| crate::calls::server_row(r["id"].as_str()?, r["title"].as_str().unwrap_or("")))
        .collect()
}

/// The folders where a call's transcript may be besides the project's own `live`: the workspace's calls and the
/// copies opened from the server (`.open/<call>/<name>`, flat).
pub fn lookup_folders(data: &Path) -> Vec<PathBuf> {
    let mut out = live_folders(data);
    let open = data.join("workspace").join(".open");
    if open.is_dir() {
        if let Ok(rd) = std::fs::read_dir(&open) {
            let mut o: Vec<PathBuf> = rd.filter_map(|e| e.ok()).map(|e| e.path()).filter(|p| p.is_dir()).collect();
            o.sort();
            out.extend(o);
        }
    }
    out
}

/// The projects kept on the server alone that have files waiting (for the passes at app start).
pub fn waiting_projects(data: &Path) -> Vec<String> {
    let reg: Value = std::fs::read(data.join("projects.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    reg["projects"]
        .as_array()
        .map(|ps| ps.iter().filter(|p| p["storage_mode"] == "server").filter_map(|p| p["slug"].as_str().map(String::from)).collect())
        .unwrap_or_default()
}

/// QA live (0.36.1 e9f7b76d): the core keeps a workspace call without notes on this PC at most this long
/// (`workspace_m2.NOTES_HOLD_S`), and the shell writes its notes at start within the same time.
pub const NOTES_HOLD: Duration = Duration::from_secs(24 * 3600);

/// The workspace calls whose app stopped after the transcript and before the notes: a transcript (`<stem>.app.md` in a
/// call folder) with text, no notes (`tips::find_notes`) and written less than NOTES_HOLD ago, oldest first. The same
/// rule as `workspace_m2.notes_pending`, which holds such a call here meanwhile.
pub fn notes_left(data: &Path, now: std::time::SystemTime) -> Vec<PathBuf> {
    let mut out: Vec<(std::time::SystemTime, PathBuf)> = vec![];
    for live in live_folders(data) {
        let Ok(calls) = std::fs::read_dir(&live) else { continue };
        for call in calls.filter_map(|e| e.ok()).map(|e| e.path()).filter(|p| p.is_dir()) {
            let Ok(files) = std::fs::read_dir(&call) else { continue };
            for f in files.filter_map(|e| e.ok()).map(|e| e.path()) {
                let name = f.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
                if !name.ends_with(".app.md") || crate::tips::find_notes(&f).is_some() {
                    continue;
                }
                let Ok(m) = f.metadata() else { continue };
                let Ok(t) = m.modified() else { continue };
                if m.len() == 0 || now.duration_since(t).map(|d| d > NOTES_HOLD).unwrap_or(false) {
                    continue;
                }
                out.push((t, f));
            }
        }
    }
    out.sort();
    out.into_iter().map(|(_, f)| f).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_workspace_call_without_notes_is_found_and_others_are_not() {
        let d = std::env::temp_dir().join(format!("pn-notes-left-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        let call = d.join("workspace").join("orbit").join("live").join("2026-12-24-release-call");
        std::fs::create_dir_all(call.join(".work")).unwrap();
        let bare = call.join("2026-12-24-1000-release-call.app.md");
        std::fs::write(&bare, "[10:00:01] Mike (en): ship it, Emily\n").unwrap();
        let done = call.join("2026-12-24-1100-review.app.md");
        std::fs::write(&done, "[11:00:01] Emily (en): ok\n").unwrap();
        std::fs::write(call.join(".work").join("2026-12-24-1100-review.app.notes.md"), "## Notes\n").unwrap();
        std::fs::write(call.join("2026-12-24-1200-empty.app.md"), "").unwrap();
        let opened = d.join("workspace").join(".open").join("x").join("live").join("c");
        std::fs::create_dir_all(&opened).unwrap();
        std::fs::write(opened.join("2026-12-20-0900-opened.app.md"), "text\n").unwrap();     // an opened copy: never
        let now = std::time::SystemTime::now();
        assert_eq!(notes_left(&d, now), vec![bare.clone()]);
        assert!(notes_left(&d, now + NOTES_HOLD + Duration::from_secs(60)).is_empty());     // past the hold: left as is
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn a_project_on_the_server_alone_records_in_its_workspace_folder() {
        assert_eq!(place_of(&json!({ "ok": true, "dir": "C:\\d\\workspace\\orbit" })).unwrap(), Some(PathBuf::from("C:\\d\\workspace\\orbit")));
        assert_eq!(place_of(&json!({ "ok": true, "dir": null, "mode": "local" })).unwrap(), None);
        assert_eq!(place_of(&json!({ "ok": false, "error": "unknown_project" })).unwrap(), None);
        assert!(place_of(&json!({ "ok": false, "error": "no_workspace" })).is_err());     // never the wrong folder
        assert!(place_of(&json!({})).is_err());
    }

    #[test]
    fn a_pass_is_asked_again_while_files_wait_and_stops_when_none_do() {
        assert!(again(&Err("offline".into())));
        assert!(again(&Ok(json!({ "ok": true, "paused": "battery", "waiting": { "files": 3 } }))));
        assert!(again(&Ok(json!({ "ok": true, "waiting": { "files": 2 } }))));
        assert!(again(&Ok(json!({ "ok": false, "error": "offline", "offline": true }))));
        assert!(!again(&Ok(json!({ "ok": true, "waiting": { "files": 0 } }))));
        // QA of 7736983c: a confirmed call kept only by its Continue offer is asked again, so it leaves after the offer
        assert!(again(&Ok(json!({ "ok": true, "waiting": { "files": 0, "held": 1 } }))));
        assert!(!again(&Ok(json!({ "ok": true, "waiting": { "files": 0, "held": 0 } }))));
    }

    #[test]
    fn a_refusal_is_logged_by_its_code_only() {
        assert_eq!(refusal(&json!({ "ok": true, "down": false })), None);
        assert_eq!(refusal(&json!({ "ok": true, "down": true })).as_deref(), Some("down"));
        assert_eq!(refusal(&json!({ "ok": false, "error": "not_on_server" })).as_deref(), Some("not_on_server"));
        assert_eq!(refusal(&json!({ "ok": false, "error": "http_403", "code": 403 })).as_deref(), Some("http_403 403"));
        assert_eq!(refusal(&json!({ "ok": false, "error": "Forbidden", "code": 403, "stage": "context" })).as_deref(), Some("Forbidden 403 at context"));
        assert_eq!(refusal(&json!({ "ok": false, "error": "not_on_server", "stage": "pick", "objects": 6, "picks": 6, "text": 0, "named": 0 })).as_deref(),
                   Some("not_on_server at pick objects=6 picks=6 text=0 named=0"));
        assert_eq!(refusal(&json!({ "ok": false, "error": "fetch", "stage": "fetch", "reasons": ["http_403", "C:\\x"] })).as_deref(),
                   Some("fetch at fetch reasons=http_403"));
        assert_eq!(refusal(&json!({ "ok": true, "down": true, "stage": "list" })).as_deref(), Some("down at list"));
        // a server's own words or a path never reach the log
        assert_eq!(refusal(&json!({ "ok": false, "error": "C:\\Users\\mike\\x.md: denied" })).as_deref(), Some("error"));
        assert!(!again(&Ok(json!({ "ok": false, "error": "not signed in", "signed_in": false }))));
        assert!(!again(&Ok(json!({ "ok": false, "error": "locked" }))));
        assert!(!again(&Ok(json!({ "ok": true, "skipped": "local" }))));
        assert!(UPLOAD_EVERY == Duration::from_secs(300));
    }

    #[test]
    fn only_projects_on_the_server_alone_are_asked_at_start() {
        let d = std::env::temp_dir().join(format!("pn-m2-{}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(d.join("projects.json"), r#"{"projects":[{"slug":"a","storage_mode":"server"},{"slug":"b","storage_mode":"server_copy"},{"slug":"c"}]}"#).unwrap();
        assert!(needs_place(&d, "a") && !needs_place(&d, "b") && !needs_place(&d, "c") && !needs_place(&d, "nope"));
        assert_eq!(waiting_projects(&d), vec!["a".to_string()]);
        for f in ["workspace/orbit/live", "workspace/.open/x/live", "workspace/.sx3-tmp", "workspace/empty"] {
            std::fs::create_dir_all(d.join(f)).unwrap();
        }
        assert_eq!(live_folders(&d), vec![d.join("workspace").join("orbit").join("live")]);
        assert_eq!(lookup_folders(&d), vec![d.join("workspace").join("orbit").join("live"), d.join("workspace").join(".open").join("x")]);
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn a_workspace_file_is_told_from_a_project_file() {
        let d = Path::new("C:\\data");
        assert!(in_workspace(d, Path::new("C:\\data\\workspace\\u1\\live\\a.app.md")));
        assert!(!in_workspace(d, Path::new("C:\\proj\\live\\a.app.md")));
        assert!(!in_workspace(d, Path::new("C:\\data\\workspace-open\\s\\a.md")));
    }

    #[test]
    fn the_folder_rule_is_the_cores() {
        assert_eq!(project_id(&json!({ "slug": "orbit", "evidence_uid": "u-1_x" })), "u-1_x");
        assert_eq!(project_id(&json!({ "slug": "Big Plan!", "evidence_uid": "" })), "BigPlan");
        assert_eq!(project_id(&json!({ "slug": "--" })), "project");
        assert_eq!(project_id(&json!({})), "project");
        assert_eq!(project_id(&json!({ "slug": "x".repeat(90) })).len(), 80);
    }

    #[test]
    fn a_call_removed_after_the_upload_stays_in_the_list_as_kept_on_the_server() {
        let d = std::env::temp_dir().join(format!("pn-m2-rows-{}", std::process::id()));
        std::fs::create_dir_all(d.join("state")).unwrap();
        std::fs::write(d.join("projects.json"), r#"{"projects":[{"slug":"orbit","evidence_uid":"u1","storage_mode":"server"}]}"#).unwrap();
        std::fs::write(d.join("state").join("m2-calls.json"), r#"{"calls":{
            "u1/live/2026-12-23-weekly/2026-12-23-1000-weekly.app.md":{"slug":"orbit","id":"2026-12-23-1000-weekly.app.md","title":"Weekly","removed":"2026-12-23T11:00:00Z"},
            "u1/live/2026-12-22-demo/2026-12-22-0900-demo.app.md":{"slug":"orbit","id":"2026-12-22-0900-demo.app.md","title":"Demo","removed":null},
            "u2/live/2026-12-21-x/2026-12-21-0900-x.app.md":{"slug":"other","id":"2026-12-21-0900-x.app.md","title":"X","removed":"2026-12-21T11:00:00Z"},
            "u1/live/bad/../x.md":{"slug":"orbit","id":"../x.md","removed":"2026-12-21T11:00:00Z"}}}"#).unwrap();
        let rows = removed_rows(&d, "orbit");
        assert_eq!(rows.len(), 1);
        assert_eq!((rows[0].id.as_str(), rows[0].title.as_str(), rows[0].date.as_str(), rows[0].on_server), ("2026-12-23-1000-weekly.app.md", "Weekly", "2026-12-23", true));
        assert_eq!(rows[0].time.as_deref(), Some("10:00"));
        assert!(folder_of(&d, "orbit").is_none());
        std::fs::create_dir_all(d.join("workspace").join("u1")).unwrap();
        assert_eq!(folder_of(&d, "orbit"), Some(d.join("workspace").join("u1")));
        std::fs::write(d.join("state").join("m2-calls.json"), "{broken").unwrap();
        assert!(removed_rows(&d, "orbit").is_empty());              // a broken index: the start's rebuild brings them back
        let _ = std::fs::remove_dir_all(&d);
    }
}
