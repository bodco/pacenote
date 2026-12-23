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

/// A pass is asked again: paused (PB-279), files still waiting, or no answer from the server (offline, an error).
/// Signed out or locked asks nothing: the next sign-in, call or start does.
pub fn again(answer: &Result<Value, String>) -> bool {
    match answer {
        Err(_) => true,
        Ok(a) if a["signed_in"].as_bool() == Some(false) || a["error"].as_str() == Some("locked") => false,
        Ok(a) if a["skipped"].is_string() => false,
        Ok(a) => crate::sx3::paused_of(a).is_some() || waiting_of(a) > 0 || a["ok"].as_bool() != Some(true),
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

/// The projects kept on the server alone that have files waiting (for the passes at app start).
pub fn waiting_projects(data: &Path) -> Vec<String> {
    let reg: Value = std::fs::read(data.join("projects.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    reg["projects"]
        .as_array()
        .map(|ps| ps.iter().filter(|p| p["storage_mode"] == "server").filter_map(|p| p["slug"].as_str().map(String::from)).collect())
        .unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;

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
        assert_eq!(waiting_projects(&d), vec!["a".to_string()]);
        for f in ["workspace/orbit/live", "workspace/.open/x/live", "workspace/.sx3-tmp", "workspace/empty"] {
            std::fs::create_dir_all(d.join(f)).unwrap();
        }
        assert_eq!(live_folders(&d), vec![d.join("workspace").join("orbit").join("live")]);
        let _ = std::fs::remove_dir_all(&d);
    }
}
