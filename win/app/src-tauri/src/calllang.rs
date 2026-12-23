//! PB-266 on Windows: the languages a call starts with. The last pick for a project (in Start call, or in the tips
//! window during a call) is kept in `<data>\state\call-langs.json` by the project's folder, as the Mac's
//! LiveTipsCore/CallLanguageDefaults.swift keeps `callLangs.<slug>`; a change in Settings > Projects forgets it, so the
//! newest choice wins. The page makes the start request's languages of it (src/calllang.ts).

use serde_json::{json, Map, Value};
use std::path::{Path, PathBuf};

pub const MAX: usize = 5;
const KEEP: usize = 500;

/// CallLanguageDefaults.codes: two or three letter codes of "uk+en", "en-US" or the legacy "mix"; no repeats, at most five.
pub fn codes(value: &str) -> Vec<String> {
    let v = value.trim().to_lowercase();
    let mut out: Vec<String> = vec![];
    for p in (if v == "mix" { "uk+en" } else { v.as_str() }).split(['+', ',', ' ']) {
        let c = p.split(['-', '_']).next().unwrap_or("");
        if (2..=3).contains(&c.len()) && c.bytes().all(|b| b.is_ascii_lowercase()) && !out.iter().any(|o| o == c) {
            out.push(c.to_string());
        }
    }
    out.truncate(MAX);
    out
}

/// CallLanguageDefaults.request: the microphone may switch between the call's languages only when Ukrainian and English
/// are both there; else it stays on the first.
pub fn me_langs(langs: &[String]) -> Vec<String> {
    let has = |c: &str| langs.iter().any(|l| l == c);
    if has("uk") && has("en") { langs.to_vec() } else { langs.iter().take(1).cloned().collect() }
}

fn path(data: &Path) -> PathBuf {
    data.join("state").join("call-langs.json")
}

/// A project's key: its folder, whatever the case and the slashes (two projects may share a folder name).
fn key(root: &str) -> String {
    root.replace('\\', "/").trim_end_matches('/').to_lowercase()
}

fn load(data: &Path) -> Map<String, Value> {
    std::fs::read(path(data)).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()).and_then(|v| v.as_object().cloned()).unwrap_or_default()
}

fn save(data: &Path, m: Map<String, Value>) -> Result<(), String> {
    let p = path(data);
    if let Some(d) = p.parent() {
        std::fs::create_dir_all(d).map_err(|e| e.to_string())?;
    }
    let tmp = p.with_extension("tmp");
    std::fs::write(&tmp, serde_json::to_vec_pretty(&Value::Object(m)).map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
    std::fs::rename(&tmp, &p).map_err(|e| e.to_string())
}

/// The languages last picked for this project ("uk+en"), None when none.
pub fn remembered(data: &Path, root: &str) -> Option<String> {
    let c = codes(load(data).get(&key(root))?.get("langs")?.as_str()?);
    (!c.is_empty()).then(|| c.join("+"))
}

/// Keeps a pick; a value that names no language, or no project, keeps nothing new.
pub fn remember(data: &Path, value: &str, root: &str) -> Result<(), String> {
    let (c, k) = (codes(value), key(root));
    if c.is_empty() || k.is_empty() {
        return Ok(());
    }
    let mut m = load(data);
    let at = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis() as u64).unwrap_or(0);
    m.insert(k, json!({ "langs": c.join("+"), "at": at }));
    while m.len() > KEEP {
        let oldest = m.iter().min_by_key(|(_, v)| v.get("at").and_then(|a| a.as_u64()).unwrap_or(0)).map(|(k, _)| k.clone());
        match oldest {
            Some(o) => { m.remove(&o); }
            None => break,
        }
    }
    save(data, m)
}

/// Settings > Projects set the project's languages: the older pick no longer counts.
pub fn forget(data: &Path, root: &str) -> Result<(), String> {
    let mut m = load(data);
    if m.remove(&key(root)).is_none() {
        return Ok(());
    }
    save(data, m)
}

/// A language switch in the tips window (`call_lang`), kept for the project of the running call.
pub fn picked_in_call(data: &Path, value: &str) -> Result<(), String> {
    let start: Value = std::fs::read(data.join("control").join("start.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    remember(data, value, start["project_dir"].as_str().unwrap_or(""))
}

/// The languages remembered for the current project ("uk+en" or null); with `langs` they are remembered first.
#[tauri::command]
pub fn pn_call_langs(app: tauri::AppHandle, langs: Option<Vec<String>>) -> Result<Option<String>, String> {
    let data = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
    let root = crate::project_dir(&app)?.display().to_string();
    if let Some(l) = langs {
        remember(&data, &l.join("+"), &root)?;
    }
    Ok(remembered(&data, &root))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn codes_and_the_microphones_languages_follow_the_mac() {
        assert_eq!(codes("en-US, UK+yue en x 12"), ["en", "uk", "yue"]);
        assert_eq!(codes("mix"), ["uk", "en"]);
        assert_eq!(codes("uk+en+de+fr+es+it").len(), 5);
        assert!(codes("english!").is_empty());
        let l = |s: &str| me_langs(&codes(s));
        assert_eq!(l("de+uk+en"), ["de", "uk", "en"]);
        assert_eq!(l("en+es"), ["en"]);
        assert_eq!(l("pl"), ["pl"]);
    }

    #[test]
    fn the_last_pick_is_kept_per_project_folder_until_settings_change_it() {
        let d = std::env::temp_dir().join(format!("pn-calllang-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        let (acme, other) = (r"C:\Users\Mike\work\Acme", r"C:\Users\Mike\old\Acme");
        assert_eq!(remembered(&d, acme), None);
        remember(&d, "pl+en", acme).unwrap();
        assert_eq!(remembered(&d, "c:/users/mike/work/acme/").as_deref(), Some("pl+en"));
        assert_eq!(remembered(&d, other), None, "the same folder name is not the same project");
        remember(&d, "??", acme).unwrap();
        remember(&d, "de", "").unwrap();
        assert_eq!(load(&d).len(), 1);
        std::fs::create_dir_all(d.join("control")).unwrap();
        std::fs::write(d.join("control").join("start.json"), json!({ "project_dir": acme }).to_string()).unwrap();
        picked_in_call(&d, "uk+en+de").unwrap();
        assert_eq!(remembered(&d, acme).as_deref(), Some("uk+en+de"));
        forget(&d, acme).unwrap();
        assert_eq!(remembered(&d, acme), None);
        let _ = std::fs::remove_dir_all(&d);
    }
}
