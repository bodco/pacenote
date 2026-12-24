//! The window's read-only view of the call folders (PB-295): the recent-calls list and the text of a call's notes.
//! Layout (rules/call_layout.yaml): <project>/live/<YYYY-MM-DD>-<slug>/<stem>.md with the notes next to it or in
//! `.work/`; a file directly in live/ is the old flat layout. The page only ever names a call by the `id` this list
//! returned (the transcript's file name: one call is one transcript), never by a path.

use serde::Serialize;
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};

/// The list is for "recent": more than this many is a job for the folder, not the window.
pub const MAX_CALLS: usize = 50;
/// A notes file larger than this is not read into the window (the notes of a long call are a few KB).
pub const MAX_NOTES_BYTES: u64 = 1_000_000;

#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct CallRow {
    pub id: String,
    pub title: String,
    /// YYYY-MM-DD
    pub date: String,
    /// HH:MM, when the transcript's name has it.
    pub time: Option<String>,
    /// From <stem>.quality.json (`call.minutes`); None until the call has been summarized.
    pub minutes: Option<u64>,
    /// From <stem>.quality.json (`local.tips_shown`): the cards shown in the call (statistics on Home).
    pub tips: Option<u64>,
    pub has_notes: bool,
    /// G8 (M2): the call's files left this PC after a verified upload; its page brings the text back first.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub on_server: bool,
}

fn is_date(s: &str) -> bool {
    let b = s.as_bytes();
    b.len() == 10 && b.iter().enumerate().all(|(i, c)| if i == 4 || i == 7 { *c == b'-' } else { c.is_ascii_digit() })
}

/// `2026-12-16-2121-weekly-sync.app.md` -> ("2026-12-16", Some("21:21"), "weekly-sync"); a folder name has no time.
fn parse_name(name: &str) -> Option<(String, Option<String>, String)> {
    let date = name.get(..10).filter(|d| is_date(d))?.to_string();
    let rest = name.get(10..)?.strip_prefix('-')?;
    let first = rest.split('.').next().unwrap_or("");
    let (time, slug) = match first.get(..4) {
        Some(t) if t.bytes().all(|c| c.is_ascii_digit()) && first.get(4..5) == Some("-") => {
            (Some(format!("{}:{}", &t[..2], &t[2..])), first[5..].to_string())
        }
        _ => (None, first.to_string()),
    };
    Some((date, time, slug))
}

fn is_transcript(name: &str) -> bool {
    name.ends_with(".md")
        && !name.starts_with("prep-")
        && [".notes.md", ".brief.md", ".sheet.md"].iter().all(|s| !name.ends_with(s))
}

/// The transcript files of a call folder, or the file itself when `path` is one (a call of the old flat layout).
fn transcripts_in(path: &Path) -> Vec<PathBuf> {
    let is_t = |p: &Path| p.is_file() && p.file_name().and_then(|n| n.to_str()).map(is_transcript).unwrap_or(false);
    if path.is_file() {
        return if is_t(path) { vec![path.to_path_buf()] } else { vec![] };
    }
    let Ok(rd) = fs::read_dir(path) else { return vec![] };
    rd.filter_map(|e| e.ok()).map(|e| e.path()).filter(|p| is_t(p)).collect()
}

/// The transcript called `id` (a file name): directly in live/ or in one call folder. A call is the transcript, not
/// its folder: two calls on one day with one title share a folder.
fn find_transcript(live: &Path, id: &str) -> Option<PathBuf> {
    let direct = live.join(id);
    if direct.is_file() {
        return Some(direct);
    }
    fs::read_dir(live)
        .ok()?
        .filter_map(|e| e.ok())
        .map(|e| e.path())
        .filter(|p| p.is_dir())
        .map(|d| d.join(id))
        .find(|p| p.is_file())
}

/// "# Live transcript: <title>" (a call) or "# Transcript: <title>" (a transcribed recording, fromfile.py) on the
/// first line of the transcript.
fn read_title(md: &Path) -> Option<String> {
    let mut buf = vec![0u8; 2048];
    let n = fs::File::open(md).ok()?.read(&mut buf).ok()?;
    let text = String::from_utf8_lossy(&buf[..n]).into_owned();
    let line = text.lines().next()?;
    let t = line.strip_prefix("# Live transcript:").or_else(|| line.strip_prefix("# Transcript:"))?.trim();
    (!t.is_empty()).then(|| t.to_string())
}

/// (minutes, tips shown) from <stem>.quality.json, next to the transcript or in `.work/`.
fn read_numbers(md: &Path) -> (Option<u64>, Option<u64>) {
    let read = || -> Option<serde_json::Value> {
        let name = md.file_name()?.to_str()?;
        let stem = name.strip_suffix(".md").unwrap_or(name);
        let want = format!("{stem}.quality.json");
        let dir = md.parent()?;
        let file = [dir.join(&want), dir.join(".work").join(&want)].into_iter().find(|p| p.exists())?;
        serde_json::from_slice(&fs::read(file).ok()?).ok()
    };
    let Some(v) = read() else { return (None, None) };
    let n = |a: &str, b: &str| v.get(a).and_then(|x| x.get(b)).and_then(|x| x.as_u64());
    (n("call", "minutes"), n("local", "tips_shown"))
}

fn row(md: &Path) -> Option<CallRow> {
    let name = md.file_name()?.to_str()?;
    let folder = md.parent()?.file_name()?.to_str()?;
    let (date, time, slug) = parse_name(name).or_else(|| parse_name(folder))?;
    let (minutes, tips) = read_numbers(md);
    Some(CallRow {
        id: name.to_string(),
        title: read_title(&md).unwrap_or_else(|| slug.replace('-', " ")),
        date,
        time,
        minutes,
        tips,
        has_notes: crate::tips::find_notes(&md).is_some(),
        on_server: false,
    })
}

/// G8 (M2): the row of an own call kept on the server alone, from the index (no file to read). None for a name that
/// is not a call's transcript. `notes` as the index knows it (QA live, 0.36.1); a row from before it says nothing,
/// so it keeps the old answer until the call is opened.
pub fn server_row(id: &str, title: &str, notes: Option<bool>) -> Option<CallRow> {
    if !plain_id(id) || !is_transcript(id) {
        return None;
    }
    let (date, time, slug) = parse_name(id)?;
    let title = title.trim();
    Some(CallRow { id: id.to_string(), title: if title.is_empty() { slug.replace('-', " ") } else { title.to_string() }, date, time,
                   minutes: None, tips: None, has_notes: notes.unwrap_or(true), on_server: true })
}

/// The data folder, for the calls of the temporary workspace (G8, M2): set at start, after a data folder move.
static DATA: std::sync::RwLock<Option<PathBuf>> = std::sync::RwLock::new(None);

pub fn set_data(data: &Path) {
    if let Ok(mut d) = DATA.write() {
        *d = Some(data.to_path_buf());
    }
}

fn data() -> Option<PathBuf> {
    DATA.read().ok().and_then(|d| d.clone())
}

/// The recent calls of a project folder, newest first. A missing folder is an empty list, not an error.
pub fn list(project: &Path) -> Vec<CallRow> {
    merged(rows_in(&project.join("live")), vec![])
}

/// The call rows of one `live` folder, unsorted.
pub fn rows_in(live: &Path) -> Vec<CallRow> {
    let Ok(rd) = fs::read_dir(live) else { return vec![] };
    rd.filter_map(|e| e.ok()).flat_map(|e| transcripts_in(&e.path())).filter_map(|md| row(&md)).collect()
}

/// The rows on this PC first, then those kept on the server alone that are not here, newest first, at most MAX_CALLS.
pub fn merged(mut rows: Vec<CallRow>, server: Vec<CallRow>) -> Vec<CallRow> {
    for r in server {
        if !rows.iter().any(|x| x.id == r.id) {
            rows.push(r);
        }
    }
    rows.sort_by(|a, b| (&b.date, &b.time, &b.id).cmp(&(&a.date, &a.time, &a.id)));
    rows.truncate(MAX_CALLS);
    rows
}

/// A bare file or folder name: no separators, no drive, no parent steps.
fn plain_id(id: &str) -> bool {
    !id.is_empty() && id != "." && id != ".." && !id.contains(['/', '\\', ':', '\0'])
}

/// The transcript of the call `id` (from `list`): a bare transcript name found under <project>/live, else an error.
pub fn transcript(project: &Path, id: &str) -> Result<PathBuf, String> {
    if !plain_id(id) || !is_transcript(id) {
        return Err("Unknown call".into());
    }
    find_transcript(&project.join("live"), id)
        .or_else(|| data().and_then(|d| crate::m2::lookup_folders(&d).iter().find_map(|l| find_transcript(l, id))))
        .ok_or_else(|| "Unknown call".into())
}

/// G8 (M2): what may change a call's files (Delete, Change project): only a call in the project's own folder. A call
/// waiting in the temporary workspace or opened from the server is refused with a sentence, so its only copy, or the
/// server's, is never touched by a step written for the project folder.
/// The window shows its own words for it (`storageWin.keptOnServer`, `refusalText` in storage.tsx), with the way out:
/// Pacenote server and a copy on this PC, then Delete everywhere (spikes/m0/tests/test_g8_m2_delete_way.py).
pub const KEPT_ON_SERVER: &str = "This call is kept on the Pacenote server: to delete or move it on Windows, first keep the project on Pacenote server and a copy on this PC, then choose Delete everywhere";

pub fn local_transcript(project: &Path, id: &str) -> Result<PathBuf, String> {
    if !plain_id(id) || !is_transcript(id) {
        return Err("Unknown call".into());
    }
    match find_transcript(&project.join("live"), id) {
        Some(p) => Ok(p),
        None if transcript(project, id).is_ok() => Err(KEPT_ON_SERVER.into()),
        None => Err("Unknown call".into()),
    }
}

/// G8 (M2): a call opened from the Pacenote server (`<data>\workspace\.open`) is read only on Windows. An edit there
/// would stay in a copy that is never uploaded (the Mac has the same gap), so a step that changes the call's files
/// (`change`) is refused with this sentence; reading it works as for any call.
pub const OPENED_COPY: &str = "This call is opened from the Pacenote server and is read only on this PC";

pub fn for_change(project: &Path, id: &str, change: bool) -> Result<PathBuf, String> {
    let md = transcript(project, id)?;
    if change && opened_copy(&md) {
        return Err(OPENED_COPY.into());
    }
    Ok(md)
}

/// G8 (M3): the notes of a call in the read-only copy of a project on the server. Rewriting them is refused before any
/// AI request: the copy's check would put the server's text back and the new notes would be lost.
pub const READ_ONLY_NOTES: &str =
    "The notes of this call are part of the read-only copy of the Pacenote server, so they cannot be rewritten on this PC";

pub fn notes_read_only(md: &Path) -> bool {
    crate::tips::find_notes(md).and_then(|p| fs::metadata(p).ok()).is_some_and(|m| m.permissions().readonly())
}

/// A transcript opened from the server: under `<data>\workspace\.open`.
pub fn opened_copy(md: &Path) -> bool {
    data().is_some_and(|d| md.starts_with(d.join("workspace").join(".open")))
}

/// The notes text of the call `id` (from `list`). Errors are sentences the window can show.
pub fn notes(project: &Path, id: &str) -> Result<String, String> {
    let md = transcript(project, id)?;
    let file = crate::tips::find_notes(&md).ok_or("The notes of this call are not written yet")?;
    let len = fs::metadata(&file).map_err(|e| e.to_string())?.len();
    if len > MAX_NOTES_BYTES {
        return Err("The notes are too large to show here: open the folder".into());
    }
    fs::read_to_string(&file).map_err(|e| format!("notes: {e}"))
}

/// C3: the file name the Save dialog offers for a call's notes: the transcript's stem and ` notes.md`, with the
/// characters Windows does not allow in a file name replaced. `None` for an id `notes` would refuse.
pub fn save_name(id: &str) -> Option<String> {
    if !plain_id(id) || !is_transcript(id) {
        return None;
    }
    let stem = id.strip_suffix(".md").unwrap_or(id);
    let clean: String = stem.chars().map(|c| if "<>:\"/\\|?*".contains(c) || c.is_control() { '-' } else { c }).collect();
    Some(format!("{} notes.md", clean.trim_matches(|c: char| c == ' ' || c == '.')))
}

/// The tray menu's words in the window's language.
#[derive(Debug, PartialEq)]
pub struct TrayTexts {
    pub open: String,
    pub start: &'static str,
    pub end: &'static str,
    pub folder: &'static str,
    pub quit: &'static str,
}

pub fn tray_texts(lang: &str, product: &str) -> TrayTexts {
    if lang == "uk" {
        TrayTexts { open: format!("Відкрити {product}"), start: "Почати дзвінок...", end: "Завершити дзвінок", folder: "Відкрити папку останнього дзвінка", quit: "Вийти" }
    } else {
        TrayTexts { open: format!("Open {product}"), start: "Start call...", end: "End call", folder: "Open last call folder", quit: "Quit" }
    }
}

/// W15 (B10): the tray menu's status line, the Mac's menu bar panel (a call and its title, or none).
pub fn tray_status(lang: &str, call: Option<&str>) -> String {
    let uk = lang == "uk";
    match call.map(str::trim) {
        Some(t) if !t.is_empty() => format!("{}{}", if uk { "Дзвінок: " } else { "On a call: " }, t.chars().take(48).collect::<String>()),
        Some(_) => (if uk { "Дзвінок іде" } else { "A call is running" }).into(),
        None => (if uk { "Дзвінка немає" } else { "No call running" }).into(),
    }
}

/// W15 (B10): the panel's spending line: this month's Claude spend from the tips engine's ledger against the limit.
pub fn tray_spend(lang: &str, spent: f64, cap: f64) -> String {
    let head = if lang == "uk" { "Claude цього місяця" } else { "Claude this month" };
    if cap > 0.0 {
        format!("{head}: ${spent:.2} {} ${cap:.0}", if lang == "uk" { "з" } else { "of" })
    } else {
        format!("{head}: ${spent:.2}")
    }
}

/// The month's spend in `state/spend.json` (cost.BudgetGuard's counter, a JSON object of YYYY-MM to usd); 0 without it.
pub fn month_spend(data: &Path, month: &str) -> f64 {
    fs::read(data.join("state").join("spend.json"))
        .ok()
        .and_then(|b| serde_json::from_slice::<serde_json::Value>(&b).ok())
        .and_then(|v| v.get(month).and_then(|x| x.as_f64()))
        .unwrap_or(0.0)
}

/// B16: the ids (file names) of the calls hidden on Home, from `<data>\state\hidden-calls.json` (written by the
/// core's `evidence.app hide`); a missing or broken file hides nothing.
pub fn hidden_ids(data: &Path) -> std::collections::HashSet<String> {
    let v: serde_json::Value = fs::read_to_string(data.join("state").join("hidden-calls.json"))
        .ok()
        .and_then(|t| serde_json::from_str(&t).ok())
        .unwrap_or_default();
    v["calls"]
        .as_array()
        .map(|a| {
            a.iter()
                .filter_map(|c| c["file"].as_str())
                .filter_map(|f| f.replace('\\', "/").rsplit('/').next().map(String::from))
                .collect()
        })
        .unwrap_or_default()
}

/// Home's rows without the hidden calls.
pub fn visible(rows: Vec<CallRow>, hidden: &std::collections::HashSet<String>) -> Vec<CallRow> {
    rows.into_iter().filter(|r| !hidden.contains(&r.id)).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_call_kept_on_the_server_alone_lists_once_and_its_transcript_is_found_in_the_workspace() {
        let d = std::env::temp_dir().join(format!("pn-calls-m2-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        let (proj, data) = (d.join("proj"), d.join("data"));
        let waiting = data.join("workspace").join("u1").join("live").join("2026-12-23-weekly");
        let opened = data.join("workspace").join(".open").join("call-7");
        fs::create_dir_all(proj.join("live")).unwrap();
        fs::create_dir_all(&waiting).unwrap();
        fs::create_dir_all(&opened).unwrap();
        fs::write(waiting.join("2026-12-23-1000-weekly.app.md"), "# Live transcript: Weekly\n").unwrap();
        fs::write(opened.join("2026-12-20-0900-demo.app.md"), "# Live transcript: Demo\n").unwrap();
        let here = rows_in(&waiting.parent().unwrap());
        let server = vec![server_row("2026-12-20-0900-demo.app.md", "Demo", None).unwrap(), server_row("2026-12-23-1000-weekly.app.md", "", None).unwrap()];
        let rows = merged(here, server);
        assert_eq!(rows.iter().map(|r| (r.id.as_str(), r.on_server)).collect::<Vec<_>>(),
                   [("2026-12-23-1000-weekly.app.md", false), ("2026-12-20-0900-demo.app.md", true)]);
        assert!(server_row("../x.md", "", None).is_none() && server_row("a.notes.md", "", None).is_none());
        // QA live (0.36.1): Home's tag follows what the index knows of the notes; a row from before says nothing
        assert!(!server_row("2026-12-24-1000-release.app.md", "", Some(false)).unwrap().has_notes);
        assert!(server_row("2026-12-24-1000-release.app.md", "", Some(true)).unwrap().has_notes);
        assert!(server_row("2026-12-24-1000-release.app.md", "", None).unwrap().has_notes);
        assert!(serde_json::to_value(&rows[0]).unwrap().get("onServer").is_none());
        assert_eq!(serde_json::to_value(&rows[1]).unwrap()["onServer"], true);
        set_data(&data);
        assert_eq!(transcript(&proj, "2026-12-23-1000-weekly.app.md").unwrap(), waiting.join("2026-12-23-1000-weekly.app.md"));
        assert_eq!(transcript(&proj, "2026-12-20-0900-demo.app.md").unwrap(), opened.join("2026-12-20-0900-demo.app.md"));
        assert!(transcript(&proj, "2026-12-01-0900-none.app.md").is_err());
        assert_eq!(local_transcript(&proj, "2026-12-23-1000-weekly.app.md").unwrap_err(), KEPT_ON_SERVER);
        assert_eq!(local_transcript(&proj, "2026-12-20-0900-demo.app.md").unwrap_err(), KEPT_ON_SERVER);
        fs::write(proj.join("live").join("2026-12-19-0900-here.app.md"), "# Live transcript: Here\n").unwrap();
        assert!(local_transcript(&proj, "2026-12-19-0900-here.app.md").is_ok());
        assert_eq!(local_transcript(&proj, "2026-12-01-0900-none.app.md").unwrap_err(), "Unknown call");
        assert_eq!(for_change(&proj, "2026-12-20-0900-demo.app.md", true).unwrap_err(), OPENED_COPY);
        assert!(for_change(&proj, "2026-12-20-0900-demo.app.md", false).is_ok());          // reading works
        assert!(for_change(&proj, "2026-12-23-1000-weekly.app.md", true).is_ok());         // a waiting call is not a copy
        assert!(for_change(&proj, "2026-12-19-0900-here.app.md", true).is_ok());
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn the_notes_of_the_read_only_copy_are_not_rewritten() {
        let d = std::env::temp_dir().join(format!("pn-ro-notes-{}", std::process::id()));
        let dir = d.join("live").join("2026-12-23-weekly");
        fs::create_dir_all(&dir).unwrap();
        let md = dir.join("2026-12-23-1000-weekly.app.md");
        fs::write(&md, "# Call\n").unwrap();
        assert!(!notes_read_only(&md));                                         // no notes yet: the first ones are written
        let notes = dir.join("2026-12-23-1000-weekly.app.notes.md");
        fs::write(&notes, "## Meeting notes\n").unwrap();
        assert!(!notes_read_only(&md));
        let mut p = fs::metadata(&notes).unwrap().permissions();
        p.set_readonly(true);
        fs::set_permissions(&notes, p.clone()).unwrap();
        assert!(notes_read_only(&md));
        #[allow(clippy::permissions_set_readonly_false)]
        p.set_readonly(false);
        fs::set_permissions(&notes, p).unwrap();
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn hidden_calls_leave_home() {
        let d = std::env::temp_dir().join(format!("pn-hidden-{}", std::process::id()));
        fs::create_dir_all(d.join("state")).unwrap();
        assert!(hidden_ids(&d).is_empty());
        fs::write(d.join("state").join("hidden-calls.json"),
                  r#"{"calls": [{"file": "C:\\p\\live\\2026-12-01-1000-weekly.md"}, {"file": "/p/live/2026-12-02-1000-intro.md"}]}"#).unwrap();
        let h = hidden_ids(&d);
        assert!(h.contains("2026-12-01-1000-weekly.md") && h.contains("2026-12-02-1000-intro.md"));
        let row = |id: &str| CallRow { id: id.into(), title: String::new(), date: String::new(), time: None, minutes: None, tips: None, has_notes: false, on_server: false };
        let v = visible(vec![row("2026-12-01-1000-weekly.md"), row("2026-12-03-1000-demo.md")], &h);
        assert_eq!(v.len(), 1);
        assert_eq!(v[0].id, "2026-12-03-1000-demo.md");
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn the_tray_says_the_call_and_the_months_spend() {
        assert_eq!(tray_status("en", Some("Weekly sync with Mike")), "On a call: Weekly sync with Mike");
        assert_eq!(tray_status("uk", None), "Дзвінка немає");
        assert_eq!(tray_status("en", Some(" ")), "A call is running");
        assert_eq!(tray_spend("en", 3.456, 100.0), "Claude this month: $3.46 of $100");
        assert_eq!(tray_spend("uk", 0.0, 0.0), "Claude цього місяця: $0.00");
        let d = tmp("ledger");
        fs::create_dir_all(d.join("state")).unwrap();
        fs::write(d.join("state").join("spend-ledger.jsonl"), r#"{"2026-12": 99}"#).unwrap(); // the usage ledger is not the counter
        assert_eq!(month_spend(&d, "2026-12"), 0.0);
        fs::write(d.join("state").join("spend.json"), r#"{"2026-12": 3.5, "2026-11": 9}"#).unwrap();
        assert_eq!(month_spend(&d, "2026-12"), 3.5);
        assert_eq!(month_spend(&d, "2027-01"), 0.0);
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn the_save_dialog_offers_the_stem_and_refuses_odd_ids() {
        assert_eq!(save_name("2026-12-16-2121-weekly.app.md").as_deref(), Some("2026-12-16-2121-weekly.app notes.md"));
        assert_eq!(save_name("..\\secret.md"), None);
        assert_eq!(save_name("notes.txt"), None);
    }

    #[test]
    fn a_transcribed_recording_shows_its_title() {
        let d = tmp("recording-title");
        let md = d.join("2026-12-21-0033-demo-with-mike.md");
        fs::write(&md, "# Transcript: Demo with Mike\n\n- source: file\n").unwrap();
        assert_eq!(read_title(&md).as_deref(), Some("Demo with Mike"));
        fs::write(&md, "# Розшифровка: Демо\n").unwrap();
        assert_eq!(read_title(&md), None, "only the two English headers the recorder writes");
        let _ = fs::remove_dir_all(&d);
    }

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-calls-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(d.join("live")).unwrap();
        d
    }

    fn call(root: &Path, folder: &str, stem: &str, title: &str, minutes: Option<u64>, notes: Option<&str>) {
        let d = root.join("live").join(folder);
        fs::create_dir_all(d.join(".work")).unwrap();
        fs::write(d.join(format!("{stem}.md")), format!("# Live transcript: {title}\n\n[00:01] Mike: hi\n")).unwrap();
        if let Some(m) = minutes {
            fs::write(d.join(".work").join(format!("{stem}.quality.json")), format!("{{\"call\":{{\"minutes\":{m}}}}}")).unwrap();
        }
        if let Some(n) = notes {
            fs::write(d.join(format!("{stem}.notes.md")), n).unwrap();
        }
    }

    #[test]
    fn lists_calls_newest_first_with_title_date_and_length() {
        let root = tmp("list");
        call(&root, "2026-12-15-sync", "2026-12-15-0900-sync.app", "Sync with Emily", Some(12), None);
        call(&root, "2026-12-16-weekly", "2026-12-16-2121-weekly.app", "Weekly sync with Mike", Some(34), Some("# Notes\n- a"));
        let rows = list(&root);
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0].id, "2026-12-16-2121-weekly.app.md");
        assert_eq!(rows[0].title, "Weekly sync with Mike");
        assert_eq!(rows[0].date, "2026-12-16");
        assert_eq!(rows[0].time.as_deref(), Some("21:21"));
        assert_eq!(rows[0].minutes, Some(34));
        assert!(rows[0].has_notes);
        assert!(!rows[1].has_notes);
        assert_eq!(rows[1].minutes, Some(12));
    }

    #[test]
    fn a_call_without_summary_or_header_still_lists() {
        let root = tmp("bare");
        let d = root.join("live").join("2026-12-14-standup");
        fs::create_dir_all(&d).unwrap();
        fs::write(d.join("2026-12-14-1000-standup.app.md"), "no header").unwrap();
        let rows = list(&root);
        assert_eq!(rows[0].title, "standup");
        assert_eq!(rows[0].minutes, None);
    }

    #[test]
    fn old_flat_calls_and_other_files_in_live() {
        let root = tmp("flat");
        fs::write(root.join("live").join("2026-11-01-1000-old.app.md"), "# Live transcript: Old call\n").unwrap();
        fs::write(root.join("live").join("2026-11-01-1000-old.app.notes.md"), "n").unwrap();
        fs::write(root.join("live").join("readme.txt"), "x").unwrap();
        fs::create_dir_all(root.join("live").join("scratch")).unwrap();
        let rows = list(&root);
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].id, "2026-11-01-1000-old.app.md");
        assert!(rows[0].has_notes);
        assert_eq!(notes(&root, &rows[0].id).unwrap(), "n");
    }

    #[test]
    fn no_folder_is_no_calls() {
        assert!(list(&std::env::temp_dir().join("pn-calls-does-not-exist")).is_empty());
    }

    #[test]
    fn notes_come_by_id_only() {
        let root = tmp("notes");
        call(&root, "2026-12-16-weekly", "2026-12-16-2121-weekly.app", "Weekly", None, Some("# Notes\n- Mike sends the plan"));
        call(&root, "2026-12-17-quiet", "2026-12-17-1000-quiet.app", "Quiet", None, None);
        fs::write(root.join("secret.md"), "do not read").unwrap();
        assert_eq!(notes(&root, "2026-12-16-2121-weekly.app.md").unwrap(), "# Notes\n- Mike sends the plan");
        assert!(notes(&root, "2026-12-17-1000-quiet.app.md").unwrap_err().contains("not written yet"));
        for bad in ["", ".", "..", "../secret.md", "..\\secret.md", "C:\\x", "a/b", "nope", "nope.md", "secret.md", "2026-12-16-weekly"] {
            assert!(notes(&root, bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn a_huge_notes_file_is_not_loaded() {
        let root = tmp("huge");
        call(&root, "2026-12-16-big", "2026-12-16-2121-big.app", "Big", None, None);
        let f = root.join("live").join("2026-12-16-big").join("2026-12-16-2121-big.app.notes.md");
        fs::write(&f, vec![b'a'; (MAX_NOTES_BYTES + 1) as usize]).unwrap();
        assert!(notes(&root, "2026-12-16-2121-big.app.md").unwrap_err().contains("too large"));
    }

    #[test]
    fn two_calls_of_one_day_with_one_title_are_two_calls() {
        let root = tmp("twice");
        call(&root, "2026-12-16-sync", "2026-12-16-0900-sync.app", "Sync", Some(5), Some("morning"));
        call(&root, "2026-12-16-sync", "2026-12-16-1500-sync.app", "Sync", Some(7), Some("afternoon"));
        let rows = list(&root);
        assert_eq!(rows.iter().map(|r| r.id.as_str()).collect::<Vec<_>>(), ["2026-12-16-1500-sync.app.md", "2026-12-16-0900-sync.app.md"]);
        assert_eq!(notes(&root, &rows[0].id).unwrap(), "afternoon");
        assert_eq!(notes(&root, &rows[1].id).unwrap(), "morning");
    }

    #[test]
    fn the_tips_count_and_the_transcript_come_by_id() {
        let root = tmp("tips");
        call(&root, "2026-12-16-weekly", "2026-12-16-2121-weekly.app", "Weekly", None, None);
        let q = root.join("live").join("2026-12-16-weekly").join(".work").join("2026-12-16-2121-weekly.app.quality.json");
        fs::write(&q, r#"{"call":{"minutes":30},"local":{"tips_shown":4}}"#).unwrap();
        let rows = list(&root);
        assert_eq!((rows[0].minutes, rows[0].tips), (Some(30), Some(4)));
        let md = transcript(&root, "2026-12-16-2121-weekly.app.md").unwrap();
        assert!(md.ends_with("2026-12-16-weekly/2026-12-16-2121-weekly.app.md") || md.ends_with("2026-12-16-weekly\\2026-12-16-2121-weekly.app.md"));
        for bad in ["..\\x.md", "2026-12-16-2121-weekly.app.notes.md", "nope.md", ""] {
            assert!(transcript(&root, bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn the_tray_follows_the_language() {
        assert_eq!(tray_texts("en", "Pacenote").open, "Open Pacenote");
        assert_eq!(tray_texts("uk", "Pacenote").quit, "Вийти");
        assert_eq!(tray_texts("fr", "Pacenote").quit, "Quit");
        assert!(!tray_texts("uk", "Pacenote").start.contains('\u{2014}'));
    }
}
