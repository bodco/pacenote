//! W15 (parity B26, PB-250): the call type a call starts with, as the Mac's LiveTipsCore/CallModeDefaults.swift. The
//! type picked in the tips window (client call, client stand-up, internal daily, PM stand-up, 1:1, rehearsal) is kept
//! for the whole meeting series (the project and the title key, as CommitmentRegister.seriesKey) in
//! `<data>\state\call-kinds.json`; the window's reset ("auto") forgets it, and the engine works the type out again
//! (livetips_m0/call_mode.py). The start request sends the kept type, else "auto".

use serde_json::{Map, Value};
use std::path::Path;

pub const KINDS: [&str; 6] = ["client_call", "client_standup", "internal_daily", "pm_standup", "one_on_one", "rehearsal"];

/// CallSeriesBook.titleKey: lower case, letters and digits only (any script).
pub fn title_key(title: &str) -> String {
    title.to_lowercase().chars().filter(|c| c.is_alphanumeric()).collect()
}

/// CommitmentRegister.seriesKey: "<project>|<title key>".
pub fn series_key(project: &str, title: &str) -> String {
    format!("{project}|{}", title_key(title))
}

/// A type as the engine takes it, else None.
pub fn clean(v: &str) -> Option<&'static str> {
    let v = v.trim().to_lowercase();
    KINDS.iter().copied().find(|k| *k == v)
}

fn path(data: &Path) -> std::path::PathBuf {
    data.join("state").join("call-kinds.json")
}

fn load(data: &Path) -> Map<String, Value> {
    std::fs::read(path(data)).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()).and_then(|v| v.as_object().cloned()).unwrap_or_default()
}

/// The type kept for this series, None when none (or the call has no project or title).
pub fn remembered(data: &Path, project: &str, title: &str) -> Option<&'static str> {
    if project.is_empty() || title_key(title).is_empty() {
        return None;
    }
    load(data).get(&series_key(project, title)).and_then(|v| v.as_str()).and_then(clean)
}

/// What the start request sends as `call_kind`: the series' type, else "auto".
pub fn request(data: &Path, project: &str, title: &str) -> &'static str {
    remembered(data, project, title).unwrap_or("auto")
}

/// Remembers a type picked in the tips window for this series; "auto" (the reset) or an unknown value forgets it.
pub fn remember(data: &Path, value: &str, project: &str, title: &str) -> Result<(), String> {
    if project.is_empty() || title_key(title).is_empty() {
        return Ok(());
    }
    let mut m = load(data);
    let k = series_key(project, title);
    match clean(value) {
        Some(v) => {
            m.insert(k, Value::String(v.into()));
        }
        None => {
            m.remove(&k);
        }
    }
    let p = path(data);
    if let Some(d) = p.parent() {
        std::fs::create_dir_all(d).map_err(|e| e.to_string())?;
    }
    let tmp = p.with_extension("tmp");
    std::fs::write(&tmp, serde_json::to_vec_pretty(&Value::Object(m)).map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
    std::fs::rename(&tmp, &p).map_err(|e| e.to_string())
}

/// The series' project of a call: the project folder's name (Windows has one project per line for now).
pub fn project_of(req: &Value) -> String {
    req.get("project_dir")
        .and_then(|v| v.as_str())
        .and_then(|p| Path::new(p).file_name().map(|n| n.to_string_lossy().into_owned()))
        .unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_picked_type_is_kept_for_the_series_and_the_reset_forgets_it() {
        let d = std::env::temp_dir().join(format!("pn-callkind-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        assert_eq!(series_key("Pacenote", "Weekly sync: Mike & Emily"), "Pacenote|weeklysyncmikeemily");
        assert_eq!(title_key("Щотижнева зустріч 2"), "щотижневазустріч2");
        assert_eq!(request(&d, "Pacenote", "Weekly sync"), "auto");
        remember(&d, "PM_Standup", "Pacenote", "Weekly sync").unwrap();
        assert_eq!(request(&d, "Pacenote", "weekly SYNC!"), "pm_standup", "the same series by its title key");
        assert_eq!(request(&d, "Other", "Weekly sync"), "auto", "another project is another series");
        remember(&d, "auto", "Pacenote", "Weekly sync").unwrap();
        assert_eq!(request(&d, "Pacenote", "Weekly sync"), "auto");
        remember(&d, "client_call", "", "Weekly sync").unwrap();
        remember(&d, "client_call", "Pacenote", " !! ").unwrap();
        assert!(load(&d).is_empty(), "no project or no title keeps nothing");
        assert_eq!(clean("nonsense"), None);
        let _ = std::fs::remove_dir_all(&d);
    }
}
