//! C10 (PB-321, PB-323, PB-325): what was changed on the phone or by a colleague comes to this computer, through the
//! core's `livetips_m0.call_pull` (the Mac's CallSyncService.pull). When it runs is CallSync.PullPolicy: every 120 s with
//! the window in front, every 600 s in the background, when the window comes to the front, when the Tracker or a Meeting
//! Sheet opens, and at once for Refresh. The page hears `pn://calls-pulled` with the calls that changed. Also here: the
//! sends after a change made on the call page (`send_later`).
use serde_json::{json, Value};
use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::{AppHandle, Emitter, Manager};

use crate::session;

pub const FRONT_EVERY: Duration = Duration::from_secs(120);
pub const BACK_EVERY: Duration = Duration::from_secs(600);
pub const MIN_GAP: Duration = Duration::from_secs(5);
const TICK: Duration = Duration::from_secs(5);

#[derive(Default)]
struct State {
    running: bool,
    again: bool,
    last: Option<Instant>,
    /// The launch sweep ran: the calls of the last 30 days sent what changed (once there is a session).
    swept: bool,
}

static STATE: Mutex<State> = Mutex::new(State { running: false, again: false, last: None, swept: false });
static IN_WORK: Mutex<Option<HashSet<PathBuf>>> = Mutex::new(None);

fn lock<T>(m: &'static Mutex<T>) -> std::sync::MutexGuard<'static, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

/// May a pull start: Refresh always, the other reasons never closer than MIN_GAP to the last one.
pub fn may_start(since_last: Option<Duration>, manual: bool) -> bool {
    manual || since_last.map(|d| d >= MIN_GAP).unwrap_or(true)
}

/// Is the timer's pull due.
pub fn due(since_last: Option<Duration>, in_front: bool) -> bool {
    since_last.map(|d| d >= if in_front { FRONT_EVERY } else { BACK_EVERY }).unwrap_or(true)
}

/// The call's notes are being written while this lives: a phone note waits for the next pull.
pub struct NotesWork(PathBuf);

impl NotesWork {
    pub fn begin(md: &Path) -> Self {
        lock(&IN_WORK).get_or_insert_with(HashSet::new).insert(md.to_path_buf());
        NotesWork(md.to_path_buf())
    }
}

impl Drop for NotesWork {
    fn drop(&mut self) {
        if let Some(s) = lock(&IN_WORK).as_mut() {
            s.remove(&self.0);
        }
    }
}

pub fn request(session: &Value, lang: &str, sweep: bool) -> Value {
    let work: Vec<String> = lock(&IN_WORK).iter().flatten().map(|p| p.display().to_string()).collect();
    json!({ "session": session, "lang": lang, "in_work": work, "sx3": true, "sweep": sweep })
}

pub fn command(python: &Path, core: &Path, data: &Path, api: &str, version: &str) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.call_pull", "--api", api, "--app-version", version]);
    c.current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").env("PYTHONDONTWRITEBYTECODE", "1");
    c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    c
}

/// The names of the changed calls (the page knows a call by its file name, never by its path).
pub fn ids(answer: &Value) -> Vec<String> {
    answer["files"].as_array().into_iter().flatten().filter_map(|f| f.as_str())
        .filter_map(|f| f.rsplit(['/', '\\']).next()).map(String::from).collect()
}

fn once(app: &AppHandle) -> Result<Value, String> {
    let line = crate::line::current();
    if crate::hello::lock_on(&line.credential_target) && !crate::hello::unlocked() {
        return Ok(json!({ "ok": false, "error": "locked" }));
    }
    let (mut step, saved) = session::begin(&line)?;
    let Some(saved) = saved else { return Ok(json!({ "ok": false, "error": "not_signed_in" })) };
    let data = crate::line::data_dir(&line, crate::line::appdata())?;
    let core = crate::sidecar::probe_here(app.state::<crate::Bundled>().0.clone())?;
    let version = app.package_info().version.to_string();
    let ctx = session::Ctx { python: &core.python, core: &core.root, data: &data, line: &line, version: &version };
    let cmd = command(&core.python, &core.root, &data, &line.api, &version);
    let sweep = !lock(&STATE).swept;
    let answer = session::run(&ctx, "pull", cmd, &request(&saved, &crate::ui_lang(), sweep), &mut step, |_| {})?;
    if answer["swept"].is_number() {
        lock(&STATE).swept = true;
    }
    Ok(session::settle(&line, &step, answer))
}

/// Asks for a pull; one runs at a time, and a Refresh during it runs once more after it.
pub fn ask(app: &AppHandle, manual: bool) {
    {
        let mut s = lock(&STATE);
        if s.running {
            s.again |= manual;
            return;
        }
        if !may_start(s.last.map(|t| t.elapsed()), manual) {
            return;
        }
        s.running = true;
        s.last = Some(Instant::now());
    }
    let app = app.clone();
    std::thread::spawn(move || loop {
        let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| once(&app))).unwrap_or_else(|_| Err("stopped".into()));
        match r {
            Ok(v) => {
                let changed = ids(&v);
                if !changed.is_empty() {
                    let _ = app.emit("pn://calls-pulled", &changed);
                    let _ = app.emit("pn://call-sync", ());
                }
            }
            Err(e) => {
                if let Ok(d) = crate::line::data_dir(&crate::line::current(), crate::line::appdata()) {
                    crate::tips::log_window(&d, &format!("pull: {e}"));
                }
            }
        }
        let mut s = lock(&STATE);
        if !std::mem::take(&mut s.again) {
            s.running = false;
            return;
        }
        s.last = Some(Instant::now());
    });
}

/// The timer: a new interval counts from the last pull, whatever asked for it.
pub fn start_worker(app: AppHandle) {
    std::thread::spawn(move || loop {
        std::thread::sleep(TICK);
        let front = app.get_webview_window("main").and_then(|w| w.is_focused().ok()).unwrap_or(false);
        let last = lock(&STATE).last.map(|t| t.elapsed());
        if due(last, front) {
            ask(&app, false);
        }
    });
}

/// The Tracker or a Meeting Sheet opened (manual false) or Refresh.
#[tauri::command]
pub fn pn_pull(app: AppHandle, manual: bool) {
    ask(&app, manual);
}

/// Sends the call's changed parts a moment later (the Mac's sync after a decision or risk edit, and after the notes are
/// written again). Nothing goes unless the project syncs and the person is signed in: the core checks both first.
pub fn send_later(app: &AppHandle, core: &crate::sidecar::Core, data: &Path, md: &Path, slug: Option<String>) {
    let (app, python, root, data, md) = (app.clone(), core.python.clone(), core.root.clone(), data.to_path_buf(), md.to_path_buf());
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs(2));
        let version = app.package_info().version.to_string();
        match crate::sync::run(&python, &root, &data, &crate::line::current(), &version, "sync", &md, slug.as_deref(), None) {
            Ok(v) => tell(&app, &v, &md),
            Err(e) => crate::tips::log_window(&data, &format!("sync: {e}")),
        }
        let _ = app.emit("pn://call-sync", ());
    });
}

/// A send that met a newer change on the server took it: the window shows it.
pub fn tell(app: &AppHandle, answer: &Value, md: &Path) {
    if answer["pulled"] == json!(true) {
        let _ = app.emit("pn://calls-pulled", ids(&json!({ "files": [md.display().to_string()] })));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_times_are_the_mac_s() {
        let s = |n| Some(Duration::from_secs(n));
        assert!(due(None, true) && due(s(120), true) && !due(s(119), true));
        assert!(!due(s(300), false) && due(s(600), false));
        assert!(may_start(None, false) && !may_start(s(4), false) && may_start(s(5), false) && may_start(s(0), true));
    }

    #[test]
    fn the_core_gets_the_notes_in_work_and_never_a_refresh_token_on_the_line() {
        let md = Path::new("C:/p/live/2026-12-22-1000-pull-test.app.md");
        let w = NotesWork::begin(md);
        let r = request(&json!({ "email": "mike@example.com", "access": "shell" }), "uk", true);
        assert!(r["in_work"].as_array().unwrap().iter().any(|p| p.as_str() == Some(&md.display().to_string())));
        assert_eq!((&r["lang"], &r["sx3"], &r["sweep"]), (&json!("uk"), &json!(true), &json!(true)));
        drop(w);
        assert!(!request(&json!({}), "en", false)["in_work"].as_array().unwrap().iter().any(|p| p.as_str() == Some(&md.display().to_string())));
        let c = command(Path::new("py"), Path::new("C:/core"), Path::new("C:/data"), "https://api.example.com", "0.1.0");
        let args: Vec<String> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(args, ["-m", "livetips_m0.call_pull", "--api", "https://api.example.com", "--app-version", "0.1.0"]);
    }

    #[test]
    fn the_page_gets_names_not_paths() {
        assert_eq!(ids(&json!({ "files": ["C:\\p\\live\\a.app.md", "C:/p/live/x/b.app.md"] })), ["a.app.md", "b.app.md"]);
        assert!(ids(&json!({ "ok": false })).is_empty());
    }
}
