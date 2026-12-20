//! Pacenote for Windows: the shell. Tray, one window, the line's folder and the Python core as a sidecar.
//! The call logic stays in the shared Python core; this crate only does OS work.

pub mod account;
pub mod call;
pub mod calls;
pub mod history;
pub mod gcal;
pub mod hotkeys;
pub mod job;
pub mod line;
pub mod prep;
pub mod meeting;
pub mod modes;
pub mod rec;
pub mod setup;
pub mod sheet;
pub mod slice7;
pub mod tips;
pub mod secret;
pub mod sidecar;
pub mod strip;
pub mod speakers;

use serde::Serialize;
use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::Child;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Emitter, Manager, State, WebviewUrl, WebviewWindowBuilder};

/// The running core step, so Quit and a second Measure never leave a Python behind.
#[derive(Default)]
struct Running(Arc<Mutex<Option<Child>>>);

/// The recorder of the call in progress (W4 step 5). One call at a time, as on the Mac.
#[derive(Default)]
struct Call(Arc<Mutex<Option<Child>>>);

/// The tips page of the call: its pushes wait until the page says it is ready (W4 step 6).
#[derive(Default)]
struct TipsPage {
    ready: AtomicBool,
    pending: Mutex<Vec<String>>,
}

impl TipsPage {
    fn push(&self, app: &AppHandle, js: String) {
        if self.ready.load(Ordering::SeqCst) {
            if let Some(w) = app.get_webview_window("tips") {
                let _ = w.eval(&js);
                return;
            }
        }
        if let Ok(mut q) = self.pending.lock() {
            q.push(js);
        }
    }
    fn flush(&self, app: &AppHandle) {
        self.ready.store(true, Ordering::SeqCst);
        let q: Vec<String> = self.pending.lock().map(|mut q| q.drain(..).collect()).unwrap_or_default();
        if let Some(w) = app.get_webview_window("tips") {
            for js in q {
                let _ = w.eval(&js);
            }
        }
    }
}

/// True while a preparation runs (one at a time, as PrepRunner on the Mac).
#[derive(Default)]
struct Prepping(Arc<AtomicBool>);
/// The call's shortcuts as the person set them (hotkeys.rs, `<data>\state\shortcuts.json`).
struct Shortcuts(Mutex<hotkeys::Keys>);

impl Shortcuts {
    fn now(&self) -> hotkeys::Keys {
        self.0.lock().map(|k| k.clone()).unwrap_or_default()
    }
}

/// D9: the meeting app that holds the microphone now and was offered (its pid and name), for a window that opens later.
#[derive(Default)]
struct Offer(Mutex<Option<(u32, String)>>);

/// The window's language (pn_set_lang), for the toasts.
static UI_LANG: Mutex<String> = Mutex::new(String::new());

fn window_lang() -> String {
    UI_LANG.lock().map(|l| l.clone()).ok().filter(|l| !l.is_empty()).unwrap_or_else(ui_lang)
}

/// A Windows toast (tauri-plugin-notification). The installed app has its AUMID from the NSIS install; a click on the
/// toast does not reach the shell yet (the plugin has no click callback on desktop), so the window shows the same.
fn toast(app: &AppHandle, title: &str, body: &str) {
    use tauri_plugin_notification::NotificationExt;
    if let Err(e) = app.notification().builder().title(title).body(body).show() {
        if let Ok(data) = line::data_dir(&line::current(), line::appdata()) {
            tips::log_window(&data, &format!("toast not shown: {e}"));
        }
    }
}

/// D9, D10 (meeting.rs): every 2 s during a call the holders list for the recorder's meeting-end rule; with no call,
/// every 20 s the offer to start tips when a meeting app takes the microphone. Never records by itself.
fn meeting_watch(app: AppHandle, slot: Arc<Mutex<Option<Child>>>, bundled: Option<PathBuf>) {
    let shell_dir = std::env::current_exe().ok().and_then(|p| p.parent().map(|d| d.to_path_buf()));
    let me = std::process::id();
    let mut asked: std::collections::HashSet<u32> = Default::default();
    let mut tick = 0u64;
    loop {
        std::thread::sleep(std::time::Duration::from_secs(meeting::STEP_S));
        tick += 1;
        let Ok(data) = line::data_dir(&line::current(), line::appdata()) else { continue };
        let prefs = meeting::load_prefs(&data);
        let in_call = slot.lock().map(|g| g.is_some()).unwrap_or(false);
        if in_call {
            set_offer(&app, None);
            if prefs.stop_on_end {
                if let Some(exe) = meeting::audiocap(bundled.as_deref(), &data) {
                    let h = meeting::holders_now(&exe).map(|l| meeting::without_ours(l, &data, shell_dir.as_deref(), me));
                    let _ = meeting::write_holders(&data, h.as_deref());
                }
            } else {
                meeting::clear_holders(&data);
            }
            continue;
        }
        meeting::clear_holders(&data);
        if tick % meeting::SUGGEST_EVERY != 0 {
            continue;
        }
        if !prefs.suggest {
            set_offer(&app, None);
            continue;
        }
        let Some(exe) = meeting::audiocap(bundled.as_deref(), &data) else { continue };
        let Some(h) = meeting::holders_now(&exe).map(|l| meeting::without_ours(l, &data, shell_dir.as_deref(), me)) else { continue };
        let current = app.state::<Offer>().0.lock().ok().and_then(|g| g.clone());
        if let Some((pid, _)) = current {
            if !h.iter().any(|x| x.pid == pid) {
                set_offer(&app, None); // the meeting app let go: the banner goes
            }
        }
        if let Some((pid, name)) = meeting::next_offer(&h, &asked) {
            asked.insert(pid);
            tips::log_window(&data, &format!("meeting suggest: {name} holds the microphone, offering to start tips"));
            set_offer(&app, Some((pid, name.to_string())));
            let t = meeting::texts(&window_lang(), name);
            toast(&app, &t.suggest_title, t.suggest_body);
        }
    }
}

fn set_offer(app: &AppHandle, offer: Option<(u32, String)>) {
    let st = app.state::<Offer>();
    let Ok(mut g) = st.0.lock() else { return };
    if g.as_ref().map(|o| o.0) == offer.as_ref().map(|o| o.0) {
        return;
    }
    let name = offer.as_ref().map(|o| o.1.clone());
    *g = offer;
    let _ = app.emit("pn://meeting-suggest", MeetingOffer { app: name });
}

#[derive(Clone, Serialize)]
struct MeetingOffer {
    app: Option<String>,
}

/// The offer on Home now (a window opened after the toast), or None.
#[tauri::command]
fn pn_meeting_offer(offer: State<'_, Offer>) -> MeetingOffer {
    MeetingOffer { app: offer.0.lock().ok().and_then(|g| g.as_ref().map(|o| o.1.clone())) }
}

/// Not now on the Home banner: the banner goes, this process is not asked about again.
#[tauri::command]
fn pn_meeting_dismiss(app: AppHandle) {
    set_offer(&app, None);
}

#[tauri::command]
fn pn_meeting_prefs() -> Result<meeting::Prefs, String> {
    Ok(meeting::load_prefs(&line::data_dir(&line::current(), line::appdata())?))
}

#[tauri::command]
fn pn_meeting_prefs_set(app: AppHandle, prefs: meeting::Prefs) -> Result<(), String> {
    let data = line::data_dir(&line::current(), line::appdata())?;
    meeting::save_prefs(&data, &prefs)?;
    if !prefs.suggest {
        set_offer(&app, None);
    }
    if !prefs.stop_on_end {
        meeting::clear_holders(&data);
    }
    Ok(())
}

/// The core the installer carries (resources/core), found once at start.
pub struct Bundled(Option<PathBuf>);

/// True while the speech engine is being installed (no speed test meanwhile: the venv may be swapped).
#[derive(Default)]
struct Installing(Arc<AtomicBool>);

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Overview {
    line: line::Line,
    data_dir: String,
    core: Option<sidecar::Core>,
    core_error: Option<String>,
    /// The installed speech engine against this build's pins; None when this build carries no core (a dev run).
    setup: Option<setup::Status>,
}

#[tauri::command]
fn pn_overview(bundled: State<'_, Bundled>) -> Result<Overview, String> {
    let l = line::current();
    let data = line::data_dir(&l, line::appdata())?;
    let (core, core_error) = match sidecar::probe_here(bundled.0.clone()) {
        Ok(c) => (Some(c), None),
        Err(e) => (None, Some(e)),
    };
    let setup = match &bundled.0 {
        Some(b) => Some(setup::status(&data, b)?),
        None => None,
    };
    Ok(Overview { line: l, data_dir: data.display().to_string(), core, core_error, setup })
}

/// Installs or updates the speech engine (setup.rs): lines stream as `pn://setup-line`, then `pn://setup-done`.
#[tauri::command]
fn pn_setup(app: AppHandle, bundled: State<'_, Bundled>, running: State<'_, Running>, installing: State<'_, Installing>) -> Result<(), String> {
    let core = bundled.0.clone().ok_or("This build carries no speech engine")?;
    let data = line::data_dir(&line::current(), line::appdata())?;
    if let Ok(mut g) = running.0.lock() {
        if let Some(c) = g.as_mut() {
            if c.try_wait().map_err(|e| e.to_string())?.is_none() {
                return Err("Wait for the speed test to finish".into());
            }
        }
    }
    let flag = installing.0.clone();
    if flag.swap(true, Ordering::SeqCst) {
        return Err("The speech engine is being installed already".into());
    }
    std::thread::spawn(move || {
        let r = setup::install(&data, &core, &mut |l| {
            let _ = app.emit("pn://setup-line", BenchLine { text: l });
        });
        flag.store(false, Ordering::SeqCst);
        let _ = app.emit("pn://setup-done", BenchDone { ok: r.is_ok(), error: r.err() });
    });
    Ok(())
}

/// The model the core would use for a call now (asr_choice show), as its JSON.
#[tauri::command]
async fn pn_speech_model(bundled: State<'_, Bundled>) -> Result<serde_json::Value, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let core = sidecar::probe_here(bundled)?;
        let data = line::data_dir(&line::current(), line::appdata())?;
        std::fs::create_dir_all(&data).map_err(|e| e.to_string())?;
        let out = sidecar::asr_choice(&core, &data, "show").output().map_err(|e| e.to_string())?;
        if !out.status.success() {
            return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
        }
        serde_json::from_slice(&out.stdout).map_err(|e| format!("asr_choice show: {e}"))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[derive(Clone, Serialize)]
struct BenchLine {
    text: String,
}

#[derive(Clone, Serialize)]
struct BenchDone {
    ok: bool,
    error: Option<String>,
}

/// First-run benchmark: `asr_choice bench`, its lines stream to the page as `pn://bench-line`, then `pn://bench-done`.
#[tauri::command]
fn pn_bench(app: AppHandle, running: State<'_, Running>, bundled: State<'_, Bundled>, installing: State<'_, Installing>) -> Result<(), String> {
    if installing.0.load(Ordering::SeqCst) {
        return Err("Wait for the speech engine to finish installing".into());
    }
    let core = sidecar::probe_here(bundled.0.clone())?;
    let data = line::data_dir(&line::current(), line::appdata())?;
    std::fs::create_dir_all(&data).map_err(|e| e.to_string())?;
    let slot = running.0.clone();
    let mut guard = slot.lock().map_err(|_| "busy")?;
    if let Some(c) = guard.as_mut() {
        if c.try_wait().map_err(|e| e.to_string())?.is_none() {
            return Err("The speech model is being measured already".into());
        }
    }
    let mut child = sidecar::asr_choice(&core, &data, "bench").spawn().map_err(|e| e.to_string())?;
    let _ = job::adopt(&child);
    let stdout = child.stdout.take();
    let stderr = child.stderr.take();
    *guard = Some(child);
    drop(guard);
    let err_tail = Arc::new(Mutex::new(Vec::<String>::new()));
    if let Some(e) = stderr {
        let tail = err_tail.clone();
        std::thread::spawn(move || {
            for l in BufReader::new(e).lines().map_while(Result::ok) {
                let mut t = tail.lock().unwrap();
                t.push(l);
                if t.len() > 20 {
                    t.remove(0);
                }
            }
        });
    }
    std::thread::spawn(move || {
        if let Some(o) = stdout {
            for l in BufReader::new(o).lines().map_while(Result::ok) {
                let _ = app.emit("pn://bench-line", BenchLine { text: l });
            }
        }
        // Poll with the lock released between looks, so Quit (stop_core) is never held up by a long benchmark.
        let ok = loop {
            let look = match slot.lock() {
                Ok(mut g) => match g.as_mut() {
                    None => Some(false), // stopped by Quit
                    Some(c) => match c.try_wait() {
                        Ok(Some(s)) => Some(s.success()),
                        Ok(None) => None,
                        Err(_) => Some(false),
                    },
                },
                Err(_) => Some(false),
            };
            if let Some(ok) = look {
                break ok;
            }
            std::thread::sleep(std::time::Duration::from_millis(100));
        };
        let error = (!ok).then(|| err_tail.lock().map(|t| t.join("\n")).unwrap_or_default());
        let _ = app.emit("pn://bench-done", BenchDone { ok, error });
    });
    Ok(())
}

/// Starts a call: control/start.json, then the recorder from the line's folder. Its state streams as
/// `pn://call-status` once a second; `pn://call-done` when the recorder has exited.
#[tauri::command]
fn pn_call_start(
    app: AppHandle,
    args: call::StartArgs,
    call: State<'_, Call>,
    running: State<'_, Running>,
    bundled: State<'_, Bundled>,
    installing: State<'_, Installing>,
) -> Result<(), String> {
    if installing.0.load(Ordering::SeqCst) {
        return Err("Wait for the speech engine to finish installing".into());
    }
    if let Ok(mut g) = running.0.lock() {
        if let Some(c) = g.as_mut() {
            if c.try_wait().map_err(|e| e.to_string())?.is_none() {
                return Err("Wait for the speed test to finish".into());
            }
        }
    }
    let l = line::current();
    let data = line::data_dir(&l, line::appdata())?;
    if let Some(b) = &bundled.0 {
        let st = setup::status(&data, b)?;
        if !st.ready {
            return Err("Install the speech engine first".into());
        }
    }
    let core = sidecar::probe_here(bundled.0.clone())?;
    let slot = call.0.clone();
    let mut guard = slot.lock().map_err(|_| "busy")?;
    if let Some(c) = guard.as_mut() {
        if c.try_wait().map_err(|e| e.to_string())?.is_none() {
            return Err("A call is already running".into());
        }
    }
    // As the Mac's CallEngine does before every call: the recorder in the line's folder matches the installed build
    // (an update brings new modules; a file changed by hand comes back). Byte compare, cheap when nothing changed.
    setup::verify_core(&core.root, &data)?;
    let project = project_dir(&app)?;
    let req = call::start_request(&args, &project)?;
    // W8: the preparation chosen in Start call joins the call once its transcript is named (CallEngine.adoptPrep)
    let prep_base = args.prep_base.clone().filter(|b| prep::valid_base(b, &project));
    // W13 (D2): one call per meeting across host apps; the core holds the meeting's lock while this call runs
    let meeting_lock = match args.event_id.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        Some(ev) => Some(hold_meeting(&core, &data, ev, &l.product_name)?),
        None => None,
    };
    call::prepare(&data, &req)?;
    let child = call::recorder(&core.python, &data)?.spawn().map_err(|e| format!("cannot start the recorder: {e}"))?;
    let _ = job::adopt(&child);
    *guard = Some(child);
    drop(guard);
    set_call_menu(&app, true);
    set_call_keys(&app, &data, true);
    let strip_lang = req.get("ui_lang").and_then(|v| v.as_str()).unwrap_or("en").to_string();
    let python = core.python.clone();
    let core_root = core.root.clone();
    let identifier = l.credential_target.clone();
    let identifier2 = l.credential_target.clone();
    std::thread::spawn(move || {
        // Off the main thread: a window built inside a synchronous command waits for the event loop it blocks.
        strip::open(&app, &data);
        let mut last: Option<call::CallView> = None;
        let mut live = Live::new(&app, &data, req, identifier);
        live.prep_base = prep_base;
        live.meeting_lock = meeting_lock;
        live.event_end_ms = args.event_end_ms;
        let mut tick = 0u64;
        let ok = loop {
            tick += 1;
            let status = call::read_status(&data);
            strip::tick(&app, &data, status.as_ref(), &strip_lang, &app.state::<Shortcuts>().now());
            if let Some(s) = status {
                let v = call::view(&s);
                if last.as_ref() != Some(&v) {
                    let _ = app.emit("pn://call-status", v.clone());
                    last = Some(v);
                }
                live.feed(&app, &s, &python, &core_root);
            }
            let look = match slot.lock() {
                Ok(mut g) => match g.as_mut() {
                    None => Some(false),
                    Some(c) => match c.try_wait() {
                        Ok(Some(s)) => Some(s.success()),
                        Ok(None) => None,
                        Err(_) => Some(false),
                    },
                },
                Err(_) => Some(false),
            };
            if let Some(ok) = look {
                break ok;
            }
            let _ = tick;
            std::thread::sleep(std::time::Duration::from_millis(500));
        };
        if let Ok(mut g) = slot.lock() {
            *g = None;
        }
        if let Some(s) = call::read_status(&data) {
            live.feed(&app, &s, &python, &core_root); // the last lines and the stopped status
        }
        strip::hide(&app);
        live.end();
        set_call_menu(&app, false);
        set_call_keys(&app, &data, false);
        let file = call::read_status(&data).map(|s| call::view(&s).file).or(last.map(|v| v.file)).unwrap_or_default();
        let error = (!ok).then(|| recorder_tail(&data));
        let _ = app.emit("pn://call-done", CallDone { ok, file: file.clone(), error });
        if ok && !file.is_empty() {
            write_quality(&app, &python, &core_root, &data, std::path::Path::new(&file));
            write_notes(&app, &python, &core_root, &data, &identifier2, PathBuf::from(file));
        }
    });
    Ok(())
}

/// The live part of a call: the tips engine and the panel's feed from the call's files (Prompter.swift's tick).
struct Live {
    data: PathBuf,
    req: serde_json::Value,
    identifier: String,
    started: bool,
    engine: Option<Child>,
    tips: Option<tips::Tail>,
    transcript: Option<tips::Tail>,
    /// W12: the call's `<stem>.speakers.json` (names by voice), pushed to the page on every change
    speakers: Option<speakers::Watch>,
    last_status: String,
    prep_base: Option<String>,
    last_meet: String,
    /// W13 (D2): the core's `call_lock hold` child of this call's meeting, ended with the call
    meeting_lock: Option<Child>,
    /// W13 (B25): the calendar event's end, so the tips window's time coach counts down to it (status.minutes_left)
    event_end_ms: Option<i64>,
}

impl Live {
    fn new(_app: &AppHandle, data: &std::path::Path, req: serde_json::Value, identifier: String) -> Self {
        Live { data: data.to_path_buf(), req, identifier, started: false, engine: None, tips: None, transcript: None, speakers: None, last_status: String::new(), last_meet: String::new(), prep_base: None, meeting_lock: None, event_end_ms: None }
    }

    /// The first status that names the call's files opens the panel and starts the tips engine; every status after
    /// that pushes what is new.
    fn feed(&mut self, app: &AppHandle, s: &serde_json::Value, python: &std::path::Path, core: &std::path::Path) {
        let file = s.get("file").and_then(|v| v.as_str()).unwrap_or("");
        let tips_file = s.get("tips_file").and_then(|v| v.as_str()).unwrap_or("");
        if file.is_empty() || tips_file.is_empty() {
            return;
        }
        let page = app.state::<TipsPage>();
        if !self.started {
            self.started = true;
            page.ready.store(false, Ordering::SeqCst);
            if let Ok(mut q) = page.pending.lock() {
                q.clear();
            }
            open_tips(app);
            let ui = self.req.get("ui_lang").and_then(|v| v.as_str()).unwrap_or("en").to_string();
            page.push(app, format!("window.LiveTips && LiveTips.setLang('{}')", if ui == "uk" { "uk" } else { "en" }));
            // A panel reloaded from an earlier call keeps its first LT_PREFS: the keys as they are now (B9).
            page.push(app, format!("window.LiveTips && LiveTips.setKeys({})", app.state::<Shortcuts>().now().display_json()));
            self.tips = Some(tips::Tail::new(tips_file));
            self.transcript = Some(tips::Tail::new(file));
            self.adopt_prep(python, core, file);
            self.speakers = Some(speakers::Watch::new(file));
            self.engine = self.start_engine(python, core, file, tips_file, s, &ui);
            slice7::call_started(app, &self.data, &self.req, s, python, core); // W14: talk, recording, consent, PowerPoint
        }
        let raw = with_minutes_left(s, self.event_end_ms, now_ms()).to_string();
        if raw != self.last_status {
            page.push(app, format!("window.setStatus({raw})"));
            self.last_status = raw;
        }
        // D10: the recorder's meeting-end question (status.json meeting_end) in the page's banner, and a toast once
        let meet = meeting::meet_end_js(s);
        if meet != self.last_meet {
            if self.last_meet.ends_with("(null)") || self.last_meet.is_empty() {
                if !meet.ends_with("(null)") {
                    let t = meeting::texts(&window_lang(), "");
                    toast(app, t.end_title, t.end_body);
                }
            }
            page.push(app, meet.clone());
            self.last_meet = meet;
        }
        if let Some(t) = self.tips.as_mut() {
            let lines = tips::json_objects(t.lines());
            if !lines.is_empty() {
                page.push(app, format!("window.addItems([{}])", lines.join(",")));
            }
        }
        if let Some(js) = self.speakers.as_mut().and_then(|w| w.changed()) {
            page.push(app, js);
        }
        if let Some(t) = self.transcript.as_mut() {
            let lines = t.lines();
            let replaced = t.replaced;
            if !lines.is_empty() || replaced {
                let js = serde_json::to_string(&lines).unwrap_or_else(|_| "[]".into());
                page.push(app, if replaced { format!("window.setTranscript && window.setTranscript({js})") } else { format!("window.addTranscript && window.addTranscript({js})") });
            }
        }
    }

    fn start_engine(&self, python: &std::path::Path, core: &std::path::Path, file: &str, tips_file: &str, s: &serde_json::Value, ui: &str) -> Option<Child> {
        // W12: no key of its own: Claude Code on the person's Claude account (route "code"), when it is installed
        let key = match secret::get(&secret::target(&self.identifier)) {
            Ok(Some(k)) => Some(k),
            Ok(None) if tips::find_claude_cli(std::env::var_os("PATH")).is_some() => None,
            Ok(None) => {
                tips::log_window(&self.data, "tips engine not started: no Claude key and no Claude Code (Settings in the main window)");
                return None;
            }
            Err(e) => {
                tips::log_window(&self.data, &format!("tips engine not started: {e}"));
                return None;
            }
        };
        let state = self.data.join("state");
        let core_cfg: serde_json::Value = std::fs::read(self.data.join("config.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
        let cfg = tips::sidecar_config(&self.req, &core_cfg, &self.data, &tips::tips_lang(&self.req, ui));
        let cfg_path = state.join("sidecar-config.json");
        std::fs::write(&cfg_path, serde_json::to_vec_pretty(&cfg).unwrap_or_default()).ok()?;
        let inbox = s.get("inbox_file").and_then(|v| v.as_str()).unwrap_or("").to_string();
        let md = PathBuf::from(file);
        let stem = md.file_stem().map(|x| x.to_string_lossy().into_owned()).unwrap_or_default();
        let out = self.data.join("runs").join(stem);
        let status = state.join("status.json");
        let (tips_out, inbox_p) = (PathBuf::from(tips_file), PathBuf::from(&inbox));
        let files = tips::EngineFiles { config: &cfg_path, md: &md, status: &status, tips_out: &tips_out, inbox: &inbox_p, out: &out, state: &state };
        match tips::engine(python, core, &self.data, &files, key.as_deref()).and_then(|mut c| c.spawn().map_err(|e| e.to_string())) {
            Ok(child) => {
                let _ = job::adopt(&child);
                tips::log_window(&self.data, &format!("tips engine started (AI: {})", tips::ai_route(key.as_deref())));
                Some(child)
            }
            Err(e) => {
                tips::log_window(&self.data, &format!("tips engine not started: {e}"));
                None
            }
        }
    }

    /// The chosen preparation's files next to the transcript before the tips engine starts (the core copies them).
    fn adopt_prep(&self, python: &std::path::Path, core: &std::path::Path, file: &str) {
        let Some(base) = self.prep_base.as_deref() else { return };
        let mut c = prep::adopt_command(python, core, &self.data, base, std::path::Path::new(file));
        match c.spawn() {
            Ok(mut child) => {
                let _ = job::adopt(&child);
                let t = std::time::Instant::now();
                while matches!(child.try_wait(), Ok(None)) && t.elapsed() < std::time::Duration::from_secs(20) {
                    std::thread::sleep(std::time::Duration::from_millis(100));
                }
                let ok = matches!(child.try_wait(), Ok(Some(s)) if s.success());
                if !ok {
                    let _ = child.kill();
                }
                tips::log_window(&self.data, if ok { "preparation joined the call" } else { "preparation did not join the call" });
            }
            Err(e) => tips::log_window(&self.data, &format!("preparation did not join the call: {e}")),
        }
    }

    /// After the recorder: the engine gets a moment to write its last tips, then it stops.
    fn end(&mut self) {
        if let Some(mut c) = self.meeting_lock.take() {
            drop(c.stdin.take()); // the core releases the meeting's lock when its stdin closes
            let t = std::time::Instant::now();
            while matches!(c.try_wait(), Ok(None)) && t.elapsed() < std::time::Duration::from_secs(3) {
                std::thread::sleep(std::time::Duration::from_millis(50));
            }
            let _ = c.kill();
            let _ = c.wait();
        }
        slice7::call_ended(); // W14: the recording's last part is saved, the PowerPoint follow ends
        if let Some(mut c) = self.engine.take() {
            let t = std::time::Instant::now();
            while t.elapsed() < std::time::Duration::from_secs(20) {
                if !matches!(c.try_wait(), Ok(None)) {
                    return;
                }
                std::thread::sleep(std::time::Duration::from_millis(250));
            }
            let _ = c.kill();
            let _ = c.wait();
        }
    }
}

/// Prepares the call named in Start call, or the running call (B15): since W13 the Meeting Sheet, as on the Mac (every
/// preparation is a sheet build or refresh, `livetips_m0.sheetcall prepare`; the brief, cards and facts are derived
/// from it). The AI is the Claude API key when there is one, else Claude Code (D3). Progress as `pn://prep-line`.
/// Returns the core's answer with the brief's text; a failure names its cause (PB-192) as an i18n key.
#[tauri::command]
async fn pn_prepare(app: AppHandle, args: serde_json::Value, bundled: State<'_, Bundled>, prepping: State<'_, Prepping>) -> Result<serde_json::Value, String> {
    let busy = prepping.0.clone();
    if busy.swap(true, Ordering::SeqCst) {
        return Err("A preparation is already running".into());
    }
    let bundled = bundled.0.clone();
    let out = tauri::async_runtime::spawn_blocking(move || run_prep(&app, bundled, &args)).await.map_err(|e| e.to_string());
    busy.store(false, Ordering::SeqCst);
    out?
}

fn home_dir() -> Option<PathBuf> {
    std::env::var_os("USERPROFILE").map(PathBuf::from)
}

fn run_prep(app: &AppHandle, bundled: Option<PathBuf>, args: &serde_json::Value) -> Result<serde_json::Value, String> {
    let l = line::current();
    let data = line::data_dir(&l, line::appdata())?;
    let core = sidecar::probe_here(bundled)?;
    let key = secret::get(&secret::target(&l.credential_target))?;
    let claude = sheet::find_claude(std::env::var_os("PATH"), home_dir());
    let (rows, _) = sheet::registry(&data);
    let Some(slug) = sheet::current_slug(&data) else {
        return Ok(serde_json::json!({"prepared": false, "cause": "no_project", "key": "sheet.noProject.offer"}));
    };
    let project = rows.iter().find(|(s, _)| *s == slug).cloned().ok_or("The project is gone")?;
    std::fs::create_dir_all(&project.1).map_err(|e| format!("{}: {e}", project.1.display()))?;
    let roots: Vec<PathBuf> = rows.iter().map(|(_, r)| r.clone()).collect();
    let route = sheet::route(key.as_deref());
    let mut req = sheet::prepare_request(args, &project, &data, route, key.is_some(), claude.as_deref(), &roots);
    if let Some(b) = req.get("base").and_then(|v| v.as_str()).map(str::to_string) {
        if !sheet::valid_in(&b, std::slice::from_ref(&project.1), false) {
            req.as_object_mut().map(|o| o.remove("base"));
        }
    }
    // B15: Prepare now / again during the call: the live transcript is a source and the sheet joins the call
    if args.get("live").and_then(|v| v.as_bool()) == Some(true) {
        let running = app.state::<Call>().0.lock().map(|g| g.is_some()).unwrap_or(false);
        let s = call::read_status(&data).ok_or("No call is running")?;
        let file = s.get("file").and_then(|v| v.as_str()).unwrap_or("").to_string();
        let inbox = s.get("inbox_file").and_then(|v| v.as_str()).unwrap_or("").to_string();
        if !running || file.is_empty() {
            return Err("No call is running".into());
        }
        req["live"] = serde_json::json!({"transcript": file, "inbox": inbox});
    }
    let path = sheet::write_request(&data, "prepare", &req)?;
    let mut child = sheet::prepare_cmd(&core.python, &core.root, &data, &path, key.as_deref(), claude.as_deref())?
        .spawn()
        .map_err(|e| format!("cannot start the preparation: {e}"))?;
    let _ = job::adopt(&child);
    let mut last = None;
    if let Some(out) = child.stdout.take() {
        for line in BufReader::new(out).lines().map_while(Result::ok) {
            if let Some(r) = sheet::result_of(&line) {
                last = Some(r);
            } else if let Some(p) = sheet::progress_of(&line) {
                let _ = app.emit("pn://prep-line", p);
            }
        }
    }
    let _ = child.wait();
    let mut res = last.ok_or("The preparation stopped without a result (logs/sheet-build.log)")?;
    res["title"] = args.get("title").cloned().unwrap_or_default();
    res["project"] = project.0.clone().into();
    if res.get("prepared").and_then(|v| v.as_bool()) == Some(true) {
        let brief = res.get("brief").and_then(|v| v.as_str()).unwrap_or("").to_string();
        res["briefText"] = prep::read_brief(&brief, &project.1).unwrap_or_default().into();
        let _ = app.emit("pn://prep-done", res.clone());
    }
    Ok(res)
}

/// The projects' folders the window may hand paths back from.
fn project_roots(data: &std::path::Path) -> Vec<PathBuf> {
    sheet::registry(data).0.into_iter().map(|(_, r)| r).collect()
}

/// A one-shot of the core with its progress lines as `event` and its last JSON object as the answer.
fn run_lines(app: &AppHandle, mut c: std::process::Command, event: &str) -> Result<serde_json::Value, String> {
    let mut child = c.spawn().map_err(|e| format!("cannot start the engine: {e}"))?;
    let _ = job::adopt(&child);
    let mut out = String::new();
    if let Some(o) = child.stdout.take() {
        for line in BufReader::new(o).lines().map_while(Result::ok) {
            if let Ok(v) = serde_json::from_str::<serde_json::Value>(&line) {
                if v.get("progress").is_some() && v.get("pages").is_none() {
                    let _ = app.emit(event, v);
                    continue;
                }
            }
            out.push_str(&line);
            out.push('\n');
        }
    }
    let err = child.wait_with_output().map(|o| String::from_utf8_lossy(&o.stderr).into_owned()).unwrap_or_default();
    // the sheet sidecar prints one pretty object: take it whole when no single line parses
    if let Ok(v) = serde_json::from_str::<serde_json::Value>(out.trim()) {
        if v.is_object() {
            return Ok(v);
        }
    }
    history::result(&out, &err)
}

/// W13 (D5): the Meeting Sheet's other steps (sources, folder candidates, size, the call's sheet, view, edit,
/// Versions > Use, the same-day catch-up, research a site, presets). A sheet path must be in a project's calls folder.
#[tauri::command]
async fn pn_sheet(app: AppHandle, bundled: State<'_, Bundled>, cmd: String, req: serde_json::Value) -> Result<serde_json::Value, String> {
    if !sheet::SHEET_CMDS.contains(&cmd.as_str()) {
        return Err(format!("unknown sheet step {cmd}"));
    }
    let (core, data) = core_and_data(&bundled)?;
    let roots = project_roots(&data);
    let sheet_arg = |req: &serde_json::Value| -> Result<String, String> {
        let p = req.get("sheet").and_then(|v| v.as_str()).unwrap_or("").to_string();
        if sheet::valid_in(&p, &roots, true) { Ok(p) } else { Err("The sheet is not in a project's calls folder".into()) }
    };
    let mut args: Vec<std::ffi::OsString> = vec![cmd.clone().into()];
    match cmd.as_str() {
        "view" => args.extend(["--sheet".into(), sheet_arg(&req)?.into()]),
        "version" => {
            let n = req.get("n").and_then(|v| v.as_u64()).ok_or("Which version?")?;
            args.extend(["--sheet".into(), sheet_arg(&req)?.into(), "--n".into(), n.to_string().into()]);
        }
        "edit" => {
            let op = sheet::write_request(&data, "edit-op", req.get("op").ok_or("No edit")?)?;
            args.extend(["--sheet".into(), sheet_arg(&req)?.into(), "--op".into(), op.into_os_string(), "--app-root".into(), data.clone().into_os_string()]);
        }
        "presets" => args.extend(["--app-root".into(), data.clone().into_os_string()]),
        _ => {
            let key = secret::get(&secret::target(&line::current().credential_target))?;
            let claude = sheet::find_claude(std::env::var_os("PATH"), home_dir());
            let (rows, _) = sheet::registry(&data);
            let slug = sheet::current_slug(&data).ok_or("sheet.noProject.offer")?;
            let project = rows.iter().find(|(s, _)| *s == slug).cloned().ok_or("The project is gone")?;
            let mut r = sheet::prepare_request(&req, &project, &data, sheet::route(key.as_deref()), key.is_some(), claude.as_deref(), &roots);
            if cmd == "sameday" {
                let base = req.get("base").and_then(|v| v.as_str()).unwrap_or("");
                if !sheet::valid_in(base, std::slice::from_ref(&project.1), false) {
                    return Err("The sheet is not in the project's calls folder".into());
                }
                r = serde_json::json!({"base": base, "route": sheet::route(key.as_deref()), "app_root": data});
            }
            let f = sheet::write_request(&data, &cmd, &r)?;
            args.extend(["--request".into(), f.into_os_string()]);
            if let Some(w) = req.get("what").and_then(|v| v.as_str()) {
                args.extend(["--what".into(), w.into()]);
            }
        }
    }
    let c = sheet::core_cmd(&core.python, &core.root, &data, "sheetcall", &args);
    off_main(move || run_lines(&app, c, "pn://sheet-line")).await
}

/// W13 (D12): the projects (list, create with the New project wizard, use, remove, the default folder). The first
/// list adopts the folder the Windows client recorded into before projects, so its calls stay on Home.
#[tauri::command]
async fn pn_projects(app: AppHandle, bundled: State<'_, Bundled>, cmd: String, req: serde_json::Value) -> Result<serde_json::Value, String> {
    if !sheet::PROJECT_CMDS.contains(&cmd.as_str()) || cmd == "adopt" {
        return Err(format!("unknown projects step {cmd}"));
    }
    let (core, data) = core_and_data(&bundled)?;
    let docs = app.path().document_dir().map_err(|e| e.to_string())?;
    let old = call::default_project_dir(&docs, &line::current().product_name);
    let mut args: Vec<std::ffi::OsString> = vec![cmd.clone().into(), "--support".into(), data.clone().into_os_string()];
    if let Some(h) = home_dir() {
        args.extend(["--home".into(), h.into_os_string()]);
    }
    match cmd.as_str() {
        "create" => args.extend(["--request".into(), sheet::write_request(&data, "project", &req)?.into_os_string()]),
        "use" | "remove" => args.extend(["--slug".into(), req.get("slug").and_then(|v| v.as_str()).unwrap_or("").into()]),
        _ => {}
    }
    let first = cmd == "list" && sheet::registry(&data).0.is_empty() && old.is_dir();
    let (python, root, product) = (core.python.clone(), core.root.clone(), line::current().product_name);
    off_main(move || {
        if first {
            let a: Vec<std::ffi::OsString> = vec!["adopt".into(), "--support".into(), data.clone().into_os_string(), "--root".into(), old.into_os_string(), "--name".into(), product.into()];
            let _ = one_shot(sheet::core_cmd(&python, &root, &data, "projects", &a));
        }
        one_shot(sheet::core_cmd(&python, &root, &data, "projects", &args))
    })
    .await
}

/// W13 (D6): the brief's freshness, and the PM's corrections (save the whole text, tick a checklist line).
#[tauri::command]
async fn pn_brief(app: AppHandle, bundled: State<'_, Bundled>, cmd: String, base: String, text: Option<String>, line: Option<u32>, day: Option<String>) -> Result<serde_json::Value, String> {
    let (core, data) = core_and_data(&bundled)?;
    let project = project_dir(&app)?;
    if !sheet::valid_in(&base, &project_roots(&data), false) {
        return Err("The brief is not in a project's calls folder".into());
    }
    let mut args: Vec<std::ffi::OsString> = vec![cmd.clone().into(), "--base".into(), base.into()];
    match cmd.as_str() {
        "check" => args.extend(["--roots".into(), project.clone().into_os_string(), "--call-day".into(), day.unwrap_or_default().into()]),
        "save" => {
            let f = data.join("state").join("sheet").join("brief-edit.txt");
            std::fs::create_dir_all(f.parent().unwrap()).map_err(|e| e.to_string())?;
            std::fs::write(&f, text.unwrap_or_default()).map_err(|e| e.to_string())?;
            args.extend(["--text-file".into(), f.into_os_string(), "--support".into(), data.clone().into_os_string()]);
        }
        "toggle" => args.extend(["--line".into(), line.unwrap_or(u32::MAX).to_string().into()]),
        _ => return Err(format!("unknown brief step {cmd}")),
    }
    let c = sheet::core_cmd(&core.python, &core.root, &data, "freshness", &args);
    off_main(move || one_shot(c)).await
}

/// D2: the core's lock of a meeting (calendar event id) for this call, or the line the window shows.
fn hold_meeting(core: &sidecar::Core, data: &std::path::Path, event_id: &str, product: &str) -> Result<Child, String> {
    let mut child = sheet::lock_cmd(&core.python, &core.root, data, event_id, product).spawn().map_err(|e| format!("cannot check the meeting: {e}"))?;
    let _ = job::adopt(&child);
    let mut first = String::new();
    if let Some(o) = child.stdout.take() {
        let _ = BufReader::new(o).read_line(&mut first);
    }
    match sheet::lock_answer(first.trim()) {
        Ok(()) => Ok(child),
        Err(holder) => {
            let _ = child.kill();
            let _ = child.wait();
            Err(match holder {
                Some(h) => format!("call.heldElsewhere:{h}"),
                None => "call.heldElsewhere.unnamed".into(),
            })
        }
    }
}

fn now_ms() -> i64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis() as i64).unwrap_or(0)
}

/// B25: the status the tips window gets, with the minutes left to the calendar event's end when the call has one
/// (the Mac's Prompter pushes the same from the live event); the engine's own budget from the sheet or a said line
/// still wins in feed.js.
fn with_minutes_left(s: &serde_json::Value, end_ms: Option<i64>, now: i64) -> serde_json::Value {
    let mut v = s.clone();
    if let (Some(end), Some(o)) = (end_ms, v.as_object_mut()) {
        let left = ((end - now) as f64 / 60000.0).ceil().max(0.0) as i64;
        o.insert("minutes_left".into(), left.into());
    }
    v
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct UpdateInfo {
    /// False when this build has no updater key (a local build): nothing to check.
    enabled: bool,
    current: String,
    available: Option<String>,
    notes: Option<String>,
}

/// Is there a newer signed build at the line's feed? (Tauri updater, the signature is checked on install.)
#[tauri::command]
async fn pn_update_check(app: AppHandle) -> Result<UpdateInfo, String> {
    use tauri_plugin_updater::UpdaterExt;
    let current = app.package_info().version.to_string();
    if line::current().updater_pubkey.is_empty() {
        return Ok(UpdateInfo { enabled: false, current, available: None, notes: None });
    }
    let u = app.updater().map_err(|e| e.to_string())?.check().await.map_err(|e| format!("update check: {e}"))?;
    Ok(UpdateInfo { enabled: true, current, available: u.as_ref().map(|u| u.version.clone()), notes: u.and_then(|u| u.body) })
}

/// Downloads, checks and installs the update, then restarts. Never during a call.
#[tauri::command]
async fn pn_update_install(app: AppHandle) -> Result<(), String> {
    use tauri_plugin_updater::UpdaterExt;
    let busy = app.try_state::<Call>().map(|c| c.0.lock().map(|g| g.is_some()).unwrap_or(true)).unwrap_or(false);
    if busy {
        return Err("End the call first".into());
    }
    let u = app.updater().map_err(|e| e.to_string())?.check().await.map_err(|e| e.to_string())?.ok_or("No update")?;
    u.download_and_install(|_, _| {}, || {}).await.map_err(|e| format!("update: {e}"))?;
    stop_core(&app);
    app.restart();
}

#[derive(Clone, Serialize)]
struct NotesDone {
    ok: bool,
    path: Option<String>,
    error: Option<String>,
}

/// After a call: its local numbers (livetips_m0.quality, <stem>.quality.json). `pn://call-quality` with the summary.
fn write_quality(app: &AppHandle, python: &std::path::Path, core: &std::path::Path, data: &std::path::Path, md: &std::path::Path) {
    let core_cfg: serde_json::Value = std::fs::read(data.join("config.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    let me = core_cfg.get("me_label").and_then(|v| v.as_str()).unwrap_or("Me").to_string();
    let version = app.package_info().version.to_string();
    let r = tips::quality(python, core, data, md, &me, &version).and_then(|mut c| {
        let child = c.spawn().map_err(|e| e.to_string())?;
        let _ = job::adopt(&child);
        child.wait_with_output().map_err(|e| e.to_string())
    });
    match r {
        Ok(o) if o.status.success() => {
            if let Some(q) = tips::quality_summary(&String::from_utf8_lossy(&o.stdout)) {
                let _ = app.emit("pn://call-quality", q);
            }
        }
        Ok(o) => tips::log_window(data, &format!("quality: exit {:?} (see logs/quality.log)", o.status.code())),
        Err(e) => tips::log_window(data, &format!("quality: {e}")),
    }
}

/// The last call's transcript, from state/status.json (the same file the call view shows).
fn last_call_file() -> Option<PathBuf> {
    let data = line::data_dir(&line::current(), line::appdata()).ok()?;
    let f = call::read_status(&data).map(|s| call::view(&s).file).filter(|f| !f.is_empty())?;
    Some(PathBuf::from(f)).filter(|p| p.exists())
}

/// Opens the last call's notes in the default app, or its folder in Explorer with the transcript selected. Only these
/// two files are ever opened: the window names what, never a path.
#[tauri::command]
fn pn_open_call(app: AppHandle, what: String, id: Option<String>) -> Result<(), String> {
    let md = match id {
        // W10: a call from Home, named by its id from pn_calls_list
        Some(id) => calls::transcript(&project_dir(&app)?, &id)?,
        None => last_call_file().ok_or("No call has been recorded yet")?,
    };
    open_call(&md, &what)
}

fn open_call(md: &std::path::Path, what: &str) -> Result<(), String> {
    let mut c = std::process::Command::new("explorer.exe");
    match what {
        "notes" => c.arg(tips::find_notes(md).ok_or("The notes of this call are not written yet")?),
        "folder" => {
            // Explorer wants `/select,"<path>"`: a quoted whole argument (what `arg` makes of a path with a space)
            // opens the parent's parent instead.
            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                c.raw_arg(tips::select_arg(md))
            }
            #[cfg(not(windows))]
            c.arg(tips::select_arg(md))
        }
        _ => return Err("Unknown target".into()),
    };
    c.spawn().map(|_| ()).map_err(|e| format!("explorer: {e}"))
}

/// After a call: its notes (livetips_m0.callnotes), when the line has a Claude key or Claude Code is installed (W12).
/// `pn://call-notes` when done.
fn write_notes(app: &AppHandle, python: &std::path::Path, core: &std::path::Path, data: &std::path::Path, identifier: &str, md: PathBuf) {
    let key = match secret::get(&secret::target(identifier)) {
        Ok(Some(k)) => Some(k),
        Ok(None) if tips::find_claude_cli(std::env::var_os("PATH")).is_some() => None,
        _ => return,
    };
    if tips::find_notes(&md).is_some() {
        return;
    }
    let _ = app.emit("pn://call-notes", NotesDone { ok: false, path: None, error: None }); // started
    let r = tips::notes(python, core, data, &md, key.as_deref()).and_then(|mut c| {
        let mut child = c.spawn().map_err(|e| e.to_string())?;
        let _ = job::adopt(&child);
        child.wait().map_err(|e| e.to_string())
    });
    let path = tips::find_notes(&md).map(|p| p.display().to_string());
    let ok = matches!(&r, Ok(s) if s.success()) && path.is_some();
    let error = (!ok).then(|| match r {
        Err(e) => e,
        Ok(_) => "The notes were not written (see logs/notes.log)".into(),
    });
    let _ = app.emit("pn://call-notes", NotesDone { ok, path, error });
}

/// The tips panel: on top, out of the taskbar, hidden from screen capture (WDA_EXCLUDEFROMCAPTURE, as the Mac panel's
/// sharingType none), the Mac page with the bridge for its messages.
fn open_tips(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("tips") {
        let _ = w.eval("location.reload()");
        show_quietly(&w);
        return;
    }
    let (x, y) = app.primary_monitor().ok().flatten().map(|m| tips::panel_spot(m.work_area(), m.scale_factor(), 440.0 + 16.0)).unwrap_or((40.0, 40.0));
    let r = WebviewWindowBuilder::new(app, "tips", WebviewUrl::App("tips/index.html".into()))
        .title("Pacenote tips")
        .inner_size(440.0, 680.0)
        .position(x, y)
        .min_inner_size(320.0, 360.0)
        .always_on_top(true)
        .skip_taskbar(true)
        .content_protected(true)
        .focused(false)
        .initialization_script(tips::BRIDGE)
        .initialization_script(&tips::prefs_script(&ui_lang(), &app.state::<Shortcuts>().now()))
        .build();
    if let Err(e) = r {
        eprintln!("tips window: {e}");
    }
}

/// Shows the tips panel without taking the focus from the meeting (SW_SHOWNOACTIVATE; the Mac's nonactivatingPanel).
/// A click into the panel still gives it the focus, so a question can be typed.
pub(crate) fn show_quietly(w: &tauri::WebviewWindow) {
    #[cfg(windows)]
    if let Ok(h) = w.hwnd() {
        use windows_sys::Win32::UI::WindowsAndMessaging::{ShowWindow, SW_SHOWNOACTIVATE};
        unsafe { ShowWindow(h.0 as _, SW_SHOWNOACTIVATE) };
        return;
    }
    let _ = w.show();
}

/// The interface language of the main window's last call request (the tips page follows it).
fn ui_lang() -> String {
    let data = line::data_dir(&line::current(), line::appdata()).ok();
    let req = data.and_then(|d| std::fs::read(d.join("control").join("start.json")).ok()).and_then(|b| serde_json::from_slice::<serde_json::Value>(&b).ok());
    match req.as_ref().and_then(|r| r.get("ui_lang")).and_then(|v| v.as_str()) {
        Some("uk") => "uk".into(),
        _ => "en".into(),
    }
}

/// The call's global shortcuts (hotkeys.rs): on with the call, off after it. A combination another app holds is
/// written to logs/window.log and the call goes on without it.
fn set_call_keys(app: &AppHandle, data: &std::path::Path, on: bool) {
    use tauri_plugin_global_shortcut::GlobalShortcutExt;
    let gs = app.global_shortcut();
    for accel in app.state::<Shortcuts>().now().0 {
        let r = hotkeys::parse(&accel).map_err(|e| e.to_string()).and_then(|k| if on { gs.register(k) } else { gs.unregister(k) }.map_err(|e| e.to_string()));
        if let Err(e) = r {
            tips::log_window(data, &format!("shortcut {accel} {}: {e}", if on { "not registered" } else { "not released" }));
        }
    }
}

/// The shortcuts for Settings (B9).
#[tauri::command]
fn pn_shortcuts(keys: State<'_, Shortcuts>) -> Vec<hotkeys::Row> {
    keys.now().rows()
}

/// Changes one shortcut (B9): checked, tried with Windows (a combination another app holds is refused as "taken"),
/// saved in the line's folder and, during a call, registered at once in place of the old one.
#[tauri::command]
fn pn_shortcut_set(app: AppHandle, name: String, accel: String, keys: State<'_, Shortcuts>, call: State<'_, Call>) -> Result<Vec<hotkeys::Row>, hotkeys::Refusal> {
    use tauri_plugin_global_shortcut::GlobalShortcutExt;
    let refuse = |code: &'static str| hotkeys::Refusal { code, other: None };
    let data = line::data_dir(&line::current(), line::appdata()).map_err(|_| refuse("save"))?;
    let mut cur = keys.0.lock().map_err(|_| refuse("save"))?;
    let next = cur.with(&name, &accel)?;
    let (old, new) = (cur.get(&name).unwrap_or("").to_string(), next.get(&name).unwrap_or("").to_string());
    if old != new {
        let in_call = call.0.lock().map(|g| g.is_some()).unwrap_or(false);
        let gs = app.global_shortcut();
        let (old_k, new_k) = (hotkeys::parse(&old).ok(), hotkeys::parse(&new).map_err(|_| refuse("invalid"))?);
        if gs.register(new_k).is_err() {
            return Err(refuse("taken"));
        }
        if let Err(e) = hotkeys::save(&data, &next) {
            let _ = gs.unregister(new_k);
            tips::log_window(&data, &format!("shortcuts not saved: {e}"));
            return Err(refuse("save"));
        }
        if !in_call {
            let _ = gs.unregister(new_k); // tried only: registered with the next call
        } else if let Some(k) = old_k {
            let _ = gs.unregister(k);
        }
        tips::log_window(&data, &format!("shortcut {name}: {old} -> {new}"));
    }
    *cur = next;
    let js = format!("window.LiveTips && LiveTips.setKeys({})", cur.display_json());
    let rows = cur.rows();
    drop(cur);
    if app.get_webview_window("tips").is_some() {
        app.state::<TipsPage>().push(&app, js);
    }
    Ok(rows)
}

/// A button of the call strip (strip.rs, B8). HELP NOW and the microphone go through the tips page as the shortcuts
/// do; pause writes the inbox as the Mac strip does; the grip moves the strip.
#[tauri::command]
fn pn_strip(app: AppHandle, window: tauri::WebviewWindow, act: String, call: State<'_, Call>, page: State<'_, TipsPage>, keys: State<'_, Shortcuts>) -> Result<(), String> {
    let data = line::data_dir(&line::current(), line::appdata())?;
    match act.as_str() {
        "ready" => {
            let muted = data.join("control").join("mic_muted").exists();
            let v = strip::view(call::read_status(&data).as_ref(), muted, &ui_lang(), &keys.now());
            strip::push_view(&app, &window, v, true);
            Ok(())
        }
        "drag" => window.start_dragging().map_err(|e| e.to_string()),
        "tips" => {
            if let Some(w) = app.get_webview_window("tips") {
                show_quietly(&w);
            }
            Ok(())
        }
        "help" => {
            page.push(&app, hotkeys::KEYS[0].js.to_string());
            Ok(())
        }
        "mute" => {
            page.push(&app, hotkeys::KEYS[2].js.to_string());
            Ok(())
        }
        "pause" => {
            let s = call::read_status(&data).ok_or("No call is running")?;
            let (inbox, line) = strip::pause_line(&tips::hms(), &s).ok_or("Pause works while the call is recording")?;
            tips::append_line(&inbox, &line)
        }
        "end" => end_call(call.0.clone(), call::STOP_GRACE),
        _ => Err("Unknown strip action".into()),
    }
}

/// A message of the tips page (webkit.messageHandlers.liveTips.postMessage on the Mac).
#[tauri::command]
fn pn_tips_action(app: AppHandle, msg: serde_json::Value, call: State<'_, Call>, page: State<'_, TipsPage>) -> Result<(), String> {
    let data = line::data_dir(&line::current(), line::appdata())?;
    match tips::action(&msg) {
        tips::Action::EndCall => end_call(call.0.clone(), call::STOP_GRACE),
        tips::Action::Mute(on) => {
            slice7::muted(on); // W14: the recording leaves the microphone out too
            tips::set_muted(&data, on)
        }
        tips::Action::Ask(text) => {
            let inbox = call::read_status(&data).and_then(|s| s.get("inbox_file").and_then(|v| v.as_str()).map(PathBuf::from));
            match inbox {
                Some(p) => tips::append_line(&p, &tips::inbox_line(&tips::hms(), &text)),
                None => Err("No call is running".into()),
            }
        }
        tips::Action::Setting(key, value) => {
            let inbox = call::read_status(&data).and_then(|s| s.get("inbox_file").and_then(|v| v.as_str()).map(PathBuf::from));
            match inbox {
                Some(p) => tips::append_line(&p, &tips::setting_line(&tips::hms(), &key, &value)),
                None => Err("No call is running".into()),
            }
        }
        tips::Action::Correct(text) => {
            let inbox = call::read_status(&data).and_then(|s| s.get("inbox_file").and_then(|v| v.as_str()).map(PathBuf::from));
            match inbox {
                Some(p) => tips::correction_lines(&tips::hms(), &text).iter().try_for_each(|l| tips::append_line(&p, l)),
                None => Err("No call is running".into()),
            }
        }
        tips::Action::MeetEnd(item) => meeting::answer(&data, &item),
        tips::Action::Ready => {
            page.flush(&app);
            Ok(())
        }
        tips::Action::Log(s) => {
            tips::log_window(&data, &s);
            Ok(())
        }
        tips::Action::Ignore => Ok(()),
        a @ (tips::Action::Rec(_) | tips::Action::Presenting(_) | tips::Action::StopFollow | tips::Action::AttachDeck) => slice7::action(&app, &data, a),
    }
}

/// Whether this line has a Claude key in Credential Manager (the key itself never leaves the shell).
#[tauri::command]
fn pn_key_status() -> Result<bool, String> {
    Ok(secret::get(&secret::target(&line::current().credential_target))?.is_some())
}

#[tauri::command]
fn pn_key_set(key: String) -> Result<(), String> {
    let k = secret::clean_key(&key)?;
    let l = line::current();
    secret::set(&secret::target(&l.credential_target), &l.product_name, &k)
}

#[tauri::command]
fn pn_key_clear() -> Result<(), String> {
    secret::delete(&secret::target(&line::current().credential_target))
}

/// W12 (slice 5): one Pacenote account request through the core (account.rs); the session stays in Credential Manager.
#[tauri::command]
async fn pn_account(app: AppHandle, bundled: State<'_, Bundled>, req: serde_json::Value) -> Result<serde_json::Value, String> {
    let bundled = bundled.0.clone();
    let version = app.package_info().version.to_string();
    tauri::async_runtime::spawn_blocking(move || {
        let core = sidecar::probe_here(bundled)?;
        let l = line::current();
        let data = line::data_dir(&l, line::appdata())?;
        std::fs::create_dir_all(data.join("state")).map_err(|e| e.to_string())?;
        account::run(&core.python, &core.root, &data, &l, &version, &req)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// W12 (parity B16, F5): the Local AI rows, `python -m livetips_m0.local_ai status` (nothing installed or started).
#[tauri::command]
async fn pn_local_ai(bundled: State<'_, Bundled>) -> Result<serde_json::Value, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let core = sidecar::probe_here(bundled)?;
        let data = line::data_dir(&line::current(), line::appdata())?;
        let mut c = std::process::Command::new(&core.python);
        c.args(["-m", "livetips_m0.local_ai", "status", "--root"]).arg(&data).current_dir(core.root.join("spikes").join("m0"));
        sidecar::core_env(&mut c, &data);
        let out = c.output().map_err(|e| format!("local_ai: {e}"))?;
        if !out.status.success() {
            return Err(String::from_utf8_lossy(&out.stderr).lines().last().unwrap_or("local_ai failed").to_string());
        }
        serde_json::from_slice(&out.stdout).map_err(|e| format!("local_ai: {e}"))
    })
    .await
    .map_err(|e| e.to_string())?
}

/// W12: how the AI is reached for a call: the line's key (api), else Claude Code on the person's account (code), else none.
#[tauri::command]
fn pn_ai_way() -> Result<serde_json::Value, String> {
    let key = secret::get(&secret::target(&line::current().credential_target))?.is_some();
    let cli = tips::find_claude_cli(std::env::var_os("PATH")).is_some();
    Ok(serde_json::json!({"key": key, "claudeCode": cli, "route": if key { "api" } else if cli { "code" } else { "none" }}))
}

#[derive(Clone, Serialize)]
struct CallDone {
    ok: bool,
    file: String,
    error: Option<String>,
}

/// The last lines of logs/recorder.log, for a call that stopped by itself.
fn recorder_tail(data: &std::path::Path) -> String {
    let t = std::fs::read_to_string(data.join("logs").join("recorder.log")).unwrap_or_default();
    let lines: Vec<&str> = t.lines().collect();
    lines[lines.len().saturating_sub(8)..].join("\n")
}

/// Ends the call: control/stop, and a kill if the recorder has not finished after call::STOP_GRACE.
#[tauri::command]
fn pn_call_stop(call: State<'_, Call>) -> Result<(), String> {
    end_call(call.0.clone(), call::STOP_GRACE)
}

fn end_call(slot: Arc<Mutex<Option<Child>>>, grace: std::time::Duration) -> Result<(), String> {
    let data = line::data_dir(&line::current(), line::appdata())?;
    if slot.lock().map(|g| g.is_none()).unwrap_or(true) {
        return Err("No call is running".into());
    }
    call::request_stop(&data)?;
    slice7::call_ending(); // W14: the recording's part is finished now, not after the recorder's drain
    std::thread::spawn(move || {
        let t = std::time::Instant::now();
        while t.elapsed() < grace {
            match slot.lock() {
                Ok(mut g) => match g.as_mut() {
                    None => return,
                    Some(c) => {
                        if !matches!(c.try_wait(), Ok(None)) {
                            return;
                        }
                    }
                },
                Err(_) => return,
            }
            std::thread::sleep(std::time::Duration::from_millis(250));
        }
        if let Ok(mut g) = slot.lock() {
            if let Some(c) = g.as_mut() {
                let _ = c.kill();
            }
        }
    });
    Ok(())
}

/// The call in progress, for a window that opens during a call.
#[tauri::command]
fn pn_call_state(call: State<'_, Call>) -> Option<call::CallView> {
    let running = call.0.lock().map(|g| g.is_some()).unwrap_or(false);
    let data = line::data_dir(&line::current(), line::appdata()).ok()?;
    running.then(|| call::read_status(&data).map(|s| call::view(&s)).unwrap_or_default())
}

fn set_call_menu(app: &AppHandle, on: bool) {
    if let Some(m) = app.try_state::<CallMenu>() {
        let _ = m.start.set_enabled(!on);
        let _ = m.end.set_enabled(on);
    }
}

struct CallMenu {
    open: MenuItem<tauri::Wry>,
    start: MenuItem<tauri::Wry>,
    end: MenuItem<tauri::Wry>,
    folder: MenuItem<tauri::Wry>,
    quit: MenuItem<tauri::Wry>,
}

/// The project folder the window works in: the current project of projects.json (W13, D12), else the folder the
/// Windows client used before projects, Documents\<product name> (call::default_project_dir).
fn project_dir(app: &AppHandle) -> Result<PathBuf, String> {
    let data = line::data_dir(&line::current(), line::appdata())?;
    if let Some(root) = sheet::current_root(&data) {
        return Ok(root);
    }
    let docs = app.path().document_dir().map_err(|e| e.to_string())?;
    Ok(call::default_project_dir(&docs, &line::current().product_name))
}

/// Recent calls for Home (read only, newest first).
#[tauri::command]
fn pn_calls_list(app: AppHandle) -> Result<Vec<calls::CallRow>, String> {
    Ok(calls::list(&project_dir(&app)?))
}

/// The notes text of a call named by an id from `pn_calls_list` (the page renders it itself, offline).
#[tauri::command]
fn pn_call_notes(app: AppHandle, id: String) -> Result<String, String> {
    calls::notes(&project_dir(&app)?, &id)
}

/// C3: Save as Markdown. The shell reads the notes by the call's id (the page sends no path and no text), asks where
/// with the Windows Save dialog over the main window and writes them there. `None` when the person cancels.
#[tauri::command]
fn pn_notes_save(app: AppHandle, id: String) -> Result<Option<String>, String> {
    let text = calls::notes(&project_dir(&app)?, &id)?;
    let name = calls::save_name(&id).ok_or("Unknown call")?;
    let Some(path) = save_dialog(app.get_webview_window("main").as_ref(), &name) else { return Ok(None) };
    std::fs::write(&path, text).map_err(|e| e.to_string())?;
    Ok(path.file_name().map(|n| n.to_string_lossy().into_owned()))
}

#[cfg(windows)]
fn save_dialog(owner: Option<&tauri::WebviewWindow>, name: &str) -> Option<PathBuf> {
    use windows_sys::Win32::UI::Controls::Dialogs::{GetSaveFileNameW, OFN_NOCHANGEDIR, OFN_OVERWRITEPROMPT, OFN_PATHMUSTEXIST, OPENFILENAMEW};
    let mut file = vec![0u16; 1024];
    for (i, c) in name.encode_utf16().take(file.len() - 1).enumerate() {
        file[i] = c;
    }
    let filter: Vec<u16> = "Markdown (*.md)\0*.md\0All files (*.*)\0*.*\0\0".encode_utf16().collect();
    let ext: Vec<u16> = "md\0".encode_utf16().collect();
    let mut ofn: OPENFILENAMEW = unsafe { std::mem::zeroed() };
    ofn.lStructSize = std::mem::size_of::<OPENFILENAMEW>() as u32;
    if let Some(h) = owner.and_then(|w| w.hwnd().ok()) {
        ofn.hwndOwner = h.0 as _;
    }
    ofn.lpstrFilter = filter.as_ptr();
    ofn.lpstrFile = file.as_mut_ptr();
    ofn.nMaxFile = file.len() as u32;
    ofn.lpstrDefExt = ext.as_ptr();
    ofn.Flags = OFN_OVERWRITEPROMPT | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR;
    if unsafe { GetSaveFileNameW(&mut ofn) } == 0 {
        return None;
    }
    let len = file.iter().position(|&c| c == 0).unwrap_or(file.len());
    Some(PathBuf::from(String::from_utf16_lossy(&file[..len])))
}

#[cfg(not(windows))]
fn save_dialog(_owner: Option<&tauri::WebviewWindow>, _name: &str) -> Option<PathBuf> {
    None
}

/// The interface language of the window: the tray menu follows it.
/// Runs a core one-shot to its end (in the job, so it ends with the shell) and gives its JSON answer.
fn one_shot(mut c: std::process::Command) -> Result<serde_json::Value, String> {
    let child = c.spawn().map_err(|e| format!("cannot start the engine: {e}"))?;
    let _ = job::adopt(&child);
    let o = child.wait_with_output().map_err(|e| e.to_string())?;
    history::result(&String::from_utf8_lossy(&o.stdout), &String::from_utf8_lossy(&o.stderr))
}

fn core_and_data(bundled: &Bundled) -> Result<(sidecar::Core, PathBuf), String> {
    let core = sidecar::probe_here(bundled.0.clone())?;
    Ok((core, line::data_dir(&line::current(), line::appdata())?))
}

async fn off_main<F>(f: F) -> Result<serde_json::Value, String>
where
    F: FnOnce() -> Result<serde_json::Value, String> + Send + 'static,
{
    tauri::async_runtime::spawn_blocking(f).await.map_err(|e| e.to_string())?
}

/// W10: the call page of a call named by its id (transcript lines, the tips shown, the local numbers), from the core.
#[tauri::command]
async fn pn_call_page(app: AppHandle, bundled: State<'_, Bundled>, id: String) -> Result<serde_json::Value, String> {
    let md = calls::transcript(&project_dir(&app)?, &id)?;
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || one_shot(history::page_cmd(&core.python, &core.root, &data, &md))).await
}

/// W10: the calls whose transcript or notes have the words, best first (the core's word match, nothing sent).
#[tauri::command]
async fn pn_calls_search(app: AppHandle, bundled: State<'_, Bundled>, q: String) -> Result<serde_json::Value, String> {
    let Some(q) = history::query(&q) else { return Ok(serde_json::json!({ "ok": true, "hits": [] })) };
    let project = project_dir(&app)?;
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || one_shot(history::search_cmd(&core.python, &core.root, &data, &project, &q))).await
}

/// W10: a follow-up email draft of the call (livetips_m0.followup, Claude with the line's key). Nothing is sent.
#[tauri::command]
async fn pn_call_followup(app: AppHandle, bundled: State<'_, Bundled>, id: String) -> Result<serde_json::Value, String> {
    let md = calls::transcript(&project_dir(&app)?, &id)?;
    let key = secret::get(&secret::target(&line::current().credential_target))?;
    if key.is_none() && tips::find_claude_cli(std::env::var_os("PATH")).is_none() {
        return Err("No Claude key is saved and Claude Code is not on this computer".into());
    }
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || one_shot(history::followup_cmd(&core.python, &core.root, &data, &md, key.as_deref()))).await
}

/// W10: opens a new email in the default mail app with the draft (a mailto link the shell builds). Returns whether
/// the body fits in the link; when not, the window has copied it and says to paste it.
#[tauri::command]
fn pn_open_mail(subject: String, body: String) -> Result<bool, String> {
    let (url, with_body) = history::mailto(&subject, &body);
    std::process::Command::new("explorer.exe").arg(url).spawn().map_err(|e| format!("mail: {e}"))?;
    Ok(with_body)
}

#[tauri::command]
fn pn_set_lang(app: AppHandle, lang: String) -> Result<(), String> {
    if let Ok(mut l) = UI_LANG.lock() {
        *l = if lang == "uk" { "uk".into() } else { "en".into() };
    }
    let m = app.try_state::<CallMenu>().ok_or("The tray is not ready")?;
    let t = calls::tray_texts(&lang, &line::current().product_name);
    m.open.set_text(&t.open).map_err(|e| e.to_string())?;
    m.start.set_text(t.start).map_err(|e| e.to_string())?;
    m.end.set_text(t.end).map_err(|e| e.to_string())?;
    m.folder.set_text(t.folder).map_err(|e| e.to_string())?;
    m.quit.set_text(t.quit).map_err(|e| e.to_string())
}

/// Quit during a call: the recorder gets control/stop and a few seconds to write the transcript's end.
fn stop_call_for_quit(app: &AppHandle) {
    let Some(c) = app.try_state::<Call>() else { return };
    let slot = c.0.clone();
    let Ok(data) = line::data_dir(&line::current(), line::appdata()) else { return };
    if slot.lock().map(|g| g.is_none()).unwrap_or(true) {
        return;
    }
    let _ = call::request_stop(&data);
    slice7::call_ended();
    let t = std::time::Instant::now();
    while t.elapsed() < std::time::Duration::from_secs(20) {
        let done = match slot.lock() {
            Ok(mut g) => g.as_mut().map(|c| !matches!(c.try_wait(), Ok(None))).unwrap_or(true),
            Err(_) => true,
        };
        if done {
            return;
        }
        std::thread::sleep(std::time::Duration::from_millis(200));
    }
    let left = slot.lock().ok().and_then(|mut g| g.take());
    if let Some(mut c) = left {
        let _ = c.kill();
        let _ = c.wait();
    }
}

fn stop_core(app: &AppHandle) {
    stop_call_for_quit(app);
    if let Some(r) = app.try_state::<Running>() {
        if let Ok(mut g) = r.0.lock() {
            if let Some(mut c) = g.take() {
                let _ = c.kill();
                let _ = c.wait();
            }
        }
    }
}

fn show_main(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.unminimize();
        let _ = w.show();
        let _ = w.set_focus();
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let l = line::current();
    let mut builder = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| show_main(app)))
        .plugin(tauri_plugin_notification::init())
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, shortcut, event| {
                    if event.state == tauri_plugin_global_shortcut::ShortcutState::Pressed {
                        let name = shortcut.into_string();
                        let js = app.state::<Shortcuts>().now().js_for(shortcut);
                        if let Ok(data) = line::data_dir(&line::current(), line::appdata()) {
                            let shown = app.get_webview_window("tips").is_some();
                            tips::log_window(&data, &format!("shortcut {name} pressed (tips window {})", if shown { "open" } else { "not open" }));
                        }
                        if let Some(js) = js {
                            app.state::<TipsPage>().push(app, js.to_string());
                        }
                    }
                })
                .build(),
        );
    if !l.updater_pubkey.is_empty() {
        builder = builder.plugin(tauri_plugin_updater::Builder::new().build());
    }
    builder
        .manage(Running::default())
        .manage(Installing::default())
        .manage(Call::default())
        .manage(Prepping::default())
        .manage(TipsPage::default())
        .manage(strip::StripState::default())
        .manage(Shortcuts(Mutex::new(line::data_dir(&line::current(), line::appdata()).map(|d| hotkeys::load(&d)).unwrap_or_default())))
        .manage(Offer::default())
        .invoke_handler(tauri::generate_handler![pn_overview, pn_speech_model, pn_bench, pn_setup, pn_call_start, pn_call_stop, pn_call_state, pn_tips_action, pn_key_status, pn_key_set, pn_key_clear, pn_open_call, pn_update_check, pn_update_install, pn_calls_list, pn_call_notes, pn_notes_save, pn_set_lang, pn_prepare, pn_shortcuts, pn_shortcut_set, pn_strip, pn_call_page, pn_calls_search, pn_call_followup, pn_open_mail, pn_account, pn_ai_way, pn_local_ai, pn_meeting_offer, pn_meeting_dismiss, pn_meeting_prefs, pn_meeting_prefs_set, gcal::pn_google_status, gcal::pn_google_signin, gcal::pn_google_remove, gcal::pn_calendar_set, gcal::pn_upnext, gcal::pn_upnext_started,
            pn_sheet, pn_projects, pn_brief,
            slice7::pn_rec_settings, slice7::pn_rec_sources, slice7::pn_rec_thumb, slice7::pn_rec_choose, slice7::pn_rec_cancel, slice7::pn_rec_state,
            slice7::pn_rec_ready, slice7::pn_call_recording, slice7::pn_deck_pick, slice7::pn_deck_talk, slice7::pn_talk, slice7::pn_rehearse,
            slice7::pn_sales_methods, slice7::pn_cards, slice7::pn_call_sales])
        .register_uri_scheme_protocol("pnrec", |_ctx, req| slice7::protocol(&req))
        .setup(move |app| {
            let core = sidecar::bundled_core(app.path().resource_dir().ok());
            app.manage(Bundled(core.clone()));
            slice7::init(app.handle());
            let (handle, slot) = (app.handle().clone(), app.state::<Call>().0.clone());
            std::thread::spawn(move || meeting_watch(handle, slot, core));
            let open = MenuItem::with_id(app, "open", format!("Open {}", l.product_name), true, None::<&str>)?;
            let start = MenuItem::with_id(app, "start", "Start call...", true, None::<&str>)?;
            let end = MenuItem::with_id(app, "end", "End call", false, None::<&str>)?;
            let folder = MenuItem::with_id(app, "folder", "Open last call folder", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &start, &end, &folder, &quit])?;
            app.manage(CallMenu { open: open.clone(), start: start.clone(), end: end.clone(), folder: folder.clone(), quit: quit.clone() });
            let mut tray = TrayIconBuilder::with_id("pn-tray").tooltip(&l.product_name).menu(&menu);
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.on_menu_event(|app, e| match e.id().as_ref() {
                "open" | "start" => show_main(app),
                "end" => {
                    if let Some(c) = app.try_state::<Call>() {
                        let _ = end_call(c.0.clone(), call::STOP_GRACE);
                    }
                }
                "folder" => match last_call_file() {
                    Some(md) => {
                        let _ = open_call(&md, "folder");
                    }
                    None => show_main(app),
                },
                "quit" => {
                    stop_core(app);
                    app.exit(0);
                }
                _ => {}
            })
            .build(app)?;
            Ok(())
        })
        .on_window_event(|w, e| {
            // Closing the window keeps Pacenote in the tray, like the menu bar app on the Mac.
            if let tauri::WindowEvent::CloseRequested { api, .. } = e {
                api.prevent_close();
                let _ = w.hide();
            }
        })
        .build(tauri::generate_context!())
        .expect("build the Pacenote shell")
        .run(|app, e| {
            if let tauri::RunEvent::Exit = e {
                stop_core(app);
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn minutes_left_count_down_to_the_events_end() {
        let s = serde_json::json!({"state": "recording"});
        assert_eq!(with_minutes_left(&s, None, 0), s);
        assert_eq!(with_minutes_left(&s, Some(10 * 60_000 + 1), 0)["minutes_left"], 11);
        assert_eq!(with_minutes_left(&s, Some(0), 60_000)["minutes_left"], 0);
    }
}
