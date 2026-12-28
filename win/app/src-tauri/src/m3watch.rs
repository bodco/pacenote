//! G8: the folder watcher of a project kept as Pacenote server and a copy on this PC (M3), the Mac's
//! ProjectFolderWatcher and M3Host. Every `EVERY` the folder of each M3 project is read into one fingerprint (each
//! file's path, size, write time and read-only flag); a change, or the first look after the app starts, runs one pass of
//! the copy (`livetips_m0.sx3_drive` op `mirror`): a copy file changed outside Pacenote is restored, a new own file is
//! uploaded, and the window hears the removed list and the restore notices (`pn://sx3-copy`).
//!
//! No loop: a pass writes into the folder itself (a restore moves a file in and makes it read-only). The fingerprint
//! taken before the pass is the one kept, so the pass's own writes cause at most one follow-up pass, which changes
//! nothing more (the Mac's "runs once more, never in parallel"). The engine's reserved `.sx3-tmp`, `.git` and
//! `node_modules` are not read. A pass the core says is paused (a call, battery under 20%, a metered network: PB-279)
//! or that failed stays due and is asked again later, after `BACKOFF`. Signed out, nothing runs.

use serde_json::{json, Value};
use std::collections::hash_map::DefaultHasher;
use std::collections::HashMap;
use std::hash::{Hash, Hasher};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, UNIX_EPOCH};

pub const EVERY: Duration = Duration::from_secs(20);
pub const BACKOFF: Duration = Duration::from_secs(60);
/// A folder with more entries than this is read only this far (the rest is seen at the next pass after a change).
pub const MAX_ENTRIES: usize = 200_000;
const SKIP: &[&str] = &[".sx3-tmp", ".git", "node_modules"];

/// The M3 projects of projects.json with a folder: (slug, root).
pub fn m3_projects(data: &Path) -> Vec<(String, PathBuf)> {
    let Ok(t) = std::fs::read_to_string(data.join("projects.json")) else { return vec![] };
    let v: Value = serde_json::from_str(&t).unwrap_or_default();
    v["projects"].as_array().cloned().unwrap_or_default().iter().filter_map(|p| {
        let slug = p["slug"].as_str()?;
        let root = p["root"].as_str().or(p["path"].as_str()).filter(|r| !r.is_empty())?;
        (p["storage_mode"] == "server_copy").then(|| (slug.to_string(), PathBuf::from(root)))
    }).collect()
}

/// One number for the folder's content; None when the folder cannot be read (a missing drive is not a change).
pub fn fingerprint(root: &Path) -> Option<u64> {
    let mut h = DefaultHasher::new();
    let mut rows: Vec<(String, u64, u128, bool)> = Vec::new();
    let mut stack = vec![(root.to_path_buf(), String::new())];
    std::fs::read_dir(root).ok()?;
    while let Some((dir, rel)) = stack.pop() {
        let Ok(rd) = std::fs::read_dir(&dir) else { continue };
        for e in rd.flatten() {
            if rows.len() >= MAX_ENTRIES {
                break;
            }
            let name = e.file_name().to_string_lossy().to_string();
            let r = if rel.is_empty() { name.clone() } else { format!("{rel}/{name}") };
            let Ok(md) = e.metadata() else { continue };
            if md.file_type().is_symlink() {
                continue;
            }
            if md.is_dir() {
                if !SKIP.iter().any(|s| name.eq_ignore_ascii_case(s)) {
                    rows.push((format!("{r}/"), 0, 0, false));
                    stack.push((e.path(), r));
                }
                continue;
            }
            let at = md.modified().ok().and_then(|t| t.duration_since(UNIX_EPOCH).ok()).map(|d| d.as_nanos()).unwrap_or(0);
            rows.push((r, md.len(), at, md.permissions().readonly()));
        }
    }
    rows.sort();
    rows.hash(&mut h);
    Some(h.finish())
}

#[derive(Default)]
pub struct Slot {
    pub last: Option<u64>,
    pub due: bool,
    pub not_before: Option<Instant>,
    pub started: bool,
}

/// What one look at a project asks for: nothing, or a pass with its trigger.
pub fn decide(slot: &mut Slot, now_fp: Option<u64>, now: Instant) -> Option<&'static str> {
    let Some(fp) = now_fp else { return None };
    if slot.not_before.is_some_and(|t| now < t) {
        return None;
    }
    if !slot.started {
        return Some("app_start");
    }
    (slot.due || slot.last != Some(fp)).then_some("watcher")
}

/// After a pass: the fingerprint taken before it is kept (so its own writes cause one follow-up); a paused or failed
/// pass stays due and waits `BACKOFF`.
pub fn after(slot: &mut Slot, before: u64, answer: &Result<Value, String>, now: Instant) {
    slot.started = true;
    slot.last = Some(before);
    let done = matches!(answer, Ok(a) if a["ok"] == true || a["skipped"].is_string());
    let signed_out = matches!(answer, Ok(a) if a["signed_in"] == false || a["error"] == "locked");
    slot.due = !done && !signed_out;
    slot.not_before = if done || signed_out { None } else { Some(now + BACKOFF) };
}

/// The words of a restore notice (the Mac's `storage.m3.restored.notice` and `.several`).
pub fn restored_text(files: &[String], days: u64, uk: bool) -> Option<String> {
    match files {
        [] => None,
        [f] if uk => Some(format!("{f} змінили поза Pacenote. Pacenote відновив його із сервера, а вашу версію зберіг на {days} днів у «Замінених версіях».")),
        [f] => Some(format!("{f} was changed outside Pacenote. Pacenote restored it from the server and kept your version for {days} days in Replaced versions.")),
        _ if uk => Some(format!("Файлів, змінених поза Pacenote: {}. Pacenote відновив їх із сервера, а ваші версії зберіг на {days} днів у «Замінених версіях».", files.len())),
        _ => Some(format!("{} files were changed outside Pacenote. Pacenote restored them from the server and kept your versions for {days} days in Replaced versions.", files.len())),
    }
}

/// The new restore notices of a pass's answer: their files and the keep time.
pub fn new_restores(answer: &Value) -> (Vec<String>, u64) {
    let c = &answer["copy"];
    let files = c["new_notices"].as_array().cloned().unwrap_or_default().iter()
        .filter_map(|n| n["file"].as_str().map(String::from)).collect();
    (files, c["keep_days"].as_u64().unwrap_or(30))
}

/// Starts the watcher thread. `pass(slug, trigger)` runs one `mirror` op; `heard(slug, answer)` tells the window.
pub fn start(data: PathBuf, mut pass: impl FnMut(&str, &str) -> Result<Value, String> + Send + 'static,
             mut heard: impl FnMut(&str, &Value) + Send + 'static) {
    std::thread::spawn(move || {
        let mut slots: HashMap<String, Slot> = HashMap::new();
        loop {
            let projects = m3_projects(&data);
            slots.retain(|s, _| projects.iter().any(|(p, _)| p == s));  // leaving M3 stops watching
            for (slug, root) in projects {
                let slot = slots.entry(slug.clone()).or_default();
                let fp = fingerprint(&root);
                let now = Instant::now();
                let Some(trigger) = decide(slot, fp, now) else { continue };
                let a = pass(&slug, trigger);
                after(slot, fp.unwrap_or_default(), &a, Instant::now());
                if let Ok(v) = &a {
                    heard(&slug, v);
                }
            }
            std::thread::sleep(EVERY);
        }
    });
}

pub fn event(slug: &str, answer: &Value) -> Value {
    json!({ "slug": slug, "copy": answer["copy"], "paused": answer["paused"] })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-m3watch-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn a_change_of_content_name_or_read_only_flag_changes_the_fingerprint_and_skipped_folders_do_not() {
        let d = tmp("fp");
        std::fs::write(d.join("a.md"), "one").unwrap();
        let f0 = fingerprint(&d).unwrap();
        assert_eq!(fingerprint(&d), Some(f0));
        std::fs::write(d.join("a.md"), "one two").unwrap();
        let f1 = fingerprint(&d).unwrap();
        assert_ne!(f0, f1);
        let mut p = std::fs::metadata(d.join("a.md")).unwrap().permissions();
        p.set_readonly(true);
        std::fs::set_permissions(d.join("a.md"), p.clone()).unwrap();
        let f2 = fingerprint(&d).unwrap();
        assert_ne!(f1, f2);
        for s in SKIP {
            std::fs::create_dir_all(d.join(s)).unwrap();
            std::fs::write(d.join(s).join("x"), "x").unwrap();
        }
        assert_eq!(fingerprint(&d), Some(f2));
        std::fs::create_dir_all(d.join("sub")).unwrap();
        std::fs::write(d.join("sub").join("b.txt"), "b").unwrap();
        assert_ne!(fingerprint(&d), Some(f2));
        p.set_readonly(false);
        std::fs::set_permissions(d.join("a.md"), p).unwrap();
        assert_eq!(fingerprint(&d.join("missing")), None);
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn the_first_look_is_the_app_start_then_only_a_change_or_a_due_pass_runs() {
        let t0 = Instant::now();
        let mut s = Slot::default();
        assert_eq!(decide(&mut s, None, t0), None);                     // an unreadable folder is not a change
        assert_eq!(decide(&mut s, Some(1), t0), Some("app_start"));
        after(&mut s, 1, &Ok(json!({ "ok": true })), t0);
        assert_eq!(decide(&mut s, Some(1), t0), None);
        assert_eq!(decide(&mut s, Some(2), t0), Some("watcher"));       // the pass's own writes: one follow-up
        after(&mut s, 2, &Ok(json!({ "ok": true })), t0);
        assert_eq!(decide(&mut s, Some(2), t0), None);                  // and it settles
    }

    #[test]
    fn a_paused_or_failed_pass_stays_due_after_a_backoff_and_signed_out_waits_for_a_change() {
        let t0 = Instant::now();
        let mut s = Slot { started: true, last: Some(1), ..Default::default() };
        for a in [Ok(json!({ "ok": false, "paused": "call" })), Ok(json!({ "ok": false, "error": "offline" })), Err("storage: no output".to_string())] {
            after(&mut s, 2, &a, t0);
            assert_eq!(decide(&mut s, Some(2), t0), None);              // not before the backoff
            assert_eq!(decide(&mut s, Some(2), t0 + BACKOFF), Some("watcher"));
        }
        after(&mut s, 2, &Ok(json!({ "ok": false, "error": "not signed in", "signed_in": false })), t0);
        assert_eq!(decide(&mut s, Some(2), t0), None);
        after(&mut s, 2, &Ok(json!({ "ok": true, "skipped": "not_m3" })), t0);
        assert_eq!(decide(&mut s, Some(2), t0), None);
    }

    #[test]
    fn only_m3_projects_with_a_folder_are_watched() {
        let d = tmp("reg");
        std::fs::write(d.join("projects.json"), r#"{"projects":[{"slug":"a","root":"C:/a","storage_mode":"server_copy"},
            {"slug":"b","root":"C:/b","storage_mode":"server"},{"slug":"c","root":"","storage_mode":"server_copy"},
            {"slug":"d","path":"C:/d","storage_mode":"server_copy"},{"slug":"e","root":"C:/e"}]}"#).unwrap();
        let got: Vec<String> = m3_projects(&d).into_iter().map(|(s, _)| s).collect();
        assert_eq!(got, vec!["a", "d"]);
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn restore_notices_say_one_file_by_name_and_several_by_count() {
        let a = json!({ "copy": { "new_notices": [{ "file": "brief.md", "days": 30 }], "keep_days": 30 } });
        let (f, days) = new_restores(&a);
        assert_eq!(restored_text(&f, days, false).unwrap(), "brief.md was changed outside Pacenote. Pacenote restored it from the server and kept your version for 30 days in Replaced versions.");
        assert!(restored_text(&["a".into(), "b".into()], 30, true).unwrap().starts_with("Файлів, змінених поза Pacenote: 2."));
        assert_eq!(restored_text(&[], 30, false), None);
        assert_eq!(new_restores(&json!({ "ok": false, "paused": "call" })).0.len(), 0);
    }
}
