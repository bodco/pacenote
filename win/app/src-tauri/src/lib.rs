//! Pacenote for Windows: the shell. Tray, one window, the line's folder and the Python core as a sidecar.
//! The call logic stays in the shared Python core; this crate only does OS work.

pub mod account;
pub mod agent;
pub mod ai;
pub mod aijobs;
pub mod analysis;
pub mod notesowed;
pub mod audio;
pub mod browser;
pub mod datafolder;
pub mod call;
pub mod calls;
pub mod company;
pub mod diag;
pub mod embed;
pub mod evidence;
pub mod links;
pub mod analytics;
pub mod apps;
pub mod history;
pub mod hello;
pub mod gcal;
pub mod gmeet;
pub mod mscal;
pub mod notion;
pub mod drive;
pub mod sheetexport;
pub mod notionmirror;
pub mod hubspot;
pub mod tasksrc;
pub mod hotkeys;
pub mod job;
pub mod line;
pub mod notices;
pub mod callkind;
pub mod calllang;
pub mod transcribe;
pub mod perf;
pub mod power;
pub mod prep;
pub mod phoneprep;
pub mod meeting;
pub mod modes;
pub mod rec;
pub mod setup;
pub mod sheet;
pub mod sync;
pub mod pull;
pub mod slice7;
pub mod tips;
pub mod secret;
pub mod session;
pub mod signin;
#[cfg(all(test, windows))]
mod session_tests;
mod sx3;
pub mod server;
pub mod settings;
pub mod sidecar;
pub mod strip;
pub mod speakers;
pub mod stall;
pub mod judge;
mod keeper;
pub mod winact;
pub mod m2;
pub mod m3watch;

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

/// PB-445: a call runs in this app now (the sign-in gate never cuts it).
fn call_live(app: &AppHandle) -> bool {
    app.try_state::<Call>().map(|c| c.0.lock().map(|g| g.is_some()).unwrap_or(true)).unwrap_or(false)
}

/// PB-445: the sign-in gate now (signin.rs).
fn gate(app: &AppHandle) -> signin::Decision {
    signin::now(&line::current(), || call_live(app))
}

/// The tips page of the call: its pushes wait until the page says it is ready (W4 step 6).
#[derive(Default)]
struct TipsPage {
    ready: AtomicBool,
    pending: Mutex<Vec<String>>,
    /// The call's tips engine (`tips::Engine` as u8): without a running one HELP NOW and questions answer with a line.
    engine: std::sync::atomic::AtomicU8,
    /// Try again on the "tips stopped" notice, taken by the call's loop.
    retry: AtomicBool,
}

/// Try again: the call's loop starts the engine (nothing to do when tips run or no call does).
fn retry_tips(app: &AppHandle) {
    app.state::<TipsPage>().retry.store(true, Ordering::SeqCst);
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
struct Offer(Mutex<Option<(u32, String, Option<serde_json::Value>)>>);

/// The window's language (pn_set_lang), for the toasts.
static UI_LANG: Mutex<String> = Mutex::new(String::new());
/// W15 (A22, PB-262): the transcripts whose tail is still being finished in the background (by file name; Continue
/// waits for them, CallEngine.tailsRunning).
static TAILS: Mutex<Vec<String>> = Mutex::new(Vec::new());

fn tail_name(file: &str) -> String {
    std::path::Path::new(file).file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()
}

fn tail_running(file: &str) -> bool {
    let n = tail_name(file);
    !n.is_empty() && TAILS.lock().map(|t| t.contains(&n)).unwrap_or(false)
}

fn tail_mark(file: &str, on: bool) {
    let n = tail_name(file);
    if let Ok(mut t) = TAILS.lock() {
        t.retain(|x| *x != n);
        if on && !n.is_empty() {
            t.push(n);
        }
    }
}

/// W15 (A22, A25): at start, the core closes a dead call's status (PB-172) and says whether a quit left a tail; the
/// recorder then finishes it in the background (`--finish-tails`), Continue waiting for it meanwhile.
fn finish_left_tails(bundled: Option<PathBuf>) {
    let Ok(core) = sidecar::probe_here(bundled) else { return };
    let Ok(data) = line::data_dir(&line::current(), line::appdata()) else { return };
    if !setup::venv_python(&data).exists() {
        return;
    }
    let python = setup::venv_python(&data);
    let mut c = history::module_cmd(&python, &core.root, &data, "livetips_m0.call_tail");
    c.args(["launch", "--data", &data.to_string_lossy()]);
    let v = match one_shot(c) {
        Ok(v) => v,
        Err(e) => {
            tips::log_window(&data, &format!("tails: launch check failed: {e}"));
            return;
        }
    };
    if v["closed"] == true {
        tips::log_window(&data, "launch: closed the status of a dead call");
    }
    if v["finish"] != true {
        return;
    }
    let busy: Vec<String> = v["busy"].as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
    match call::tail_finisher(&python, &data).and_then(|mut c| c.spawn().map_err(|e| e.to_string())) {
        Ok(mut child) => {
            let _ = job::adopt(&child);
            busy.iter().for_each(|f| tail_mark(f, true));
            tips::log_window(&data, "launch: finishing the transcript a quit left");
            let _ = child.wait();
            busy.iter().for_each(|f| tail_mark(f, false));
        }
        Err(e) => tips::log_window(&data, &format!("launch: tail finisher not started ({e})")),
    }
}

/// Owed notes (QA live, 0.36.1): at start, after the tails, the notes a stopped run owes (`notes_owed due`), oldest
/// first, one at a time, never during a call; a call whose Continue offer is open is looked at again once it ends. A
/// failed try is noted (`tried`; after three starts the page's button is the way). Then, as Rewrite notes does, the
/// call's server copy, and for a project on the server alone the pass that uploads the notes and removes the call.
/// Not resumed here: the Notion page, the tasks, the call analysis and the Meet record of that call.
fn write_left_notes(app: &AppHandle, bundled: Option<PathBuf>) {
    let Ok(core) = sidecar::probe_here(bundled) else { return };
    let Ok(data) = line::data_dir(&line::current(), line::appdata()) else { return };
    let python = setup::venv_python(&data);
    if !python.exists() {
        return;
    }
    let ident = line::current().credential_target.clone();
    let version = app.package_info().version.to_string();
    let running = || app.state::<Call>().0.lock().map(|g| g.is_some()).unwrap_or(true);
    for _ in 0..2 {
        // review of 0e8b0833: the call first, then due, so a running call's mark is never judged
        if running() {
            return;
        }
        let due = match notesowed::run(&python, &core.root, &data, "due", None, &[]) {
            Ok(v) => v,
            Err(e) => {
                tips::log_window(&data, &format!("owed notes: {e}"));
                return;
            }
        };
        let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0);
        let (write, wait) = notesowed::plan(&due, running(), now);
        for md in write {
            if running() {
                return;
            }
            tips::log_window(&data, &format!("launch: writing the notes a stopped run owes: {}", md.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()));
            if !notes_expected(&ident) {
                let _ = notesowed::run(&python, &core.root, &data, "tried", Some(&md), &[("error", "no_ai")]);
                continue;
            }
            if write_notes(app, &python, &core.root, &data, &ident, md.clone()) {
                after_owed(app, &core, &data, &md, &version);
            } else {
                let _ = notesowed::run(&python, &core.root, &data, "tried", Some(&md), &[("error", "notes_failed")]);
            }
        }
        match wait {
            Some(d) => std::thread::sleep(d),
            None => return,
        }
    }
}

fn window_lang() -> String {
    ui_lang()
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
    let mut asked_events: std::collections::HashSet<String> = Default::default();
    let mut cal: Option<(u64, serde_json::Value)> = None;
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
        // PB-445: signed out no meeting is offered (its toast would name a calendar event and start nothing)
        if !prefs.suggest || gate(&app) != signin::Decision::Open {
            set_offer(&app, None);
            continue;
        }
        let Some(exe) = meeting::audiocap(bundled.as_deref(), &data) else { continue };
        let Some(h) = meeting::holders_now(&exe).map(|l| meeting::without_ours(l, &data, shell_dir.as_deref(), me)) else { continue };
        let current = app.state::<Offer>().0.lock().ok().and_then(|g| g.clone());
        if let Some((pid, _, _)) = current {
            if !h.iter().any(|x| x.pid == pid) {
                set_offer(&app, None); // the meeting app let go: the banner goes
            }
        }
        // D9, the calendar half (AutoStart.check): a Google or Outlook calendar call that begins now, while another app
        // holds the microphone (a browser call too), is offered once with its title; the calendar is read every 5 minutes
        if !h.is_empty() && gcal::any_calendar(&data) {
            let now = gcal::now_s();
            if cal.as_ref().is_none_or(|(at, _)| now.saturating_sub(*at) >= meeting::CAL_EVERY_S) {
                let ev = sidecar::probe_here(bundled.clone()).ok().and_then(|core| gcal::events_for_share(&core.python, &core.root, &data));
                cal = Some((now, ev.unwrap_or(serde_json::Value::Null)));
            }
            if let Some((ev, name)) = cal.as_ref().and_then(|(_, ev)| meeting::calendar_offer(ev, &h, now as i64, &asked_events)) {
                asked_events.insert(ev["key"].as_str().unwrap_or_default().to_string());
                h.iter().for_each(|x| { asked.insert(x.pid); }); // the same meeting is not offered again by its app
                let title = ev["title"].as_str().unwrap_or_default().to_string();
                tips::log_window(&data, &format!("meeting suggest: a calendar call begins and {name} holds the microphone"));
                set_offer(&app, Some((h[0].pid, name.clone(), Some(ev))));
                toast(&app, &meeting::event_title(&window_lang(), &title), meeting::texts(&window_lang(), &name).suggest_body);
                continue;
            }
        }
        if let Some((pid, name)) = meeting::next_offer(&h, &asked) {
            asked.insert(pid);
            tips::log_window(&data, &format!("meeting suggest: {name} holds the microphone, offering to start tips"));
            set_offer(&app, Some((pid, name.to_string(), None)));
            let t = meeting::texts(&window_lang(), name);
            toast(&app, &t.suggest_title, t.suggest_body);
        }
    }
}

fn set_offer(app: &AppHandle, offer: Option<(u32, String, Option<serde_json::Value>)>) {
    let st = app.state::<Offer>();
    let Ok(mut g) = st.0.lock() else { return };
    let id = |o: &Option<(u32, String, Option<serde_json::Value>)>| o.as_ref().map(|o| (o.0, o.2.as_ref().map(|e| e["key"].clone())));
    if id(&g) == id(&offer) {
        return;
    }
    let view = MeetingOffer { app: offer.as_ref().map(|o| o.1.clone()), event: offer.as_ref().and_then(|o| o.2.clone()) };
    *g = offer;
    let _ = app.emit("pn://meeting-suggest", view);
}

#[derive(Clone, Serialize)]
struct MeetingOffer {
    app: Option<String>,
    /// D9: the calendar call the offer is for (the core's Up next event), or None for a meeting app alone.
    event: Option<serde_json::Value>,
}

/// The offer on Home now (a window opened after the toast), or None.
#[tauri::command]
fn pn_meeting_offer(offer: State<'_, Offer>) -> MeetingOffer {
    let g = offer.0.lock().ok().and_then(|g| g.clone());
    MeetingOffer { app: g.as_ref().map(|o| o.1.clone()), event: g.and_then(|o| o.2) }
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
        Some(b) => Some(setup::refreshed(&data, b)?), // an update's new recorder files, in place
        None => None,
    };
    Ok(Overview { line: l, data_dir: data.display().to_string(), core, core_error, setup })
}

/// W15 (parity B16, F5): Settings > Local AI > Install: the bge-m3 model's files (win/component/localai.json), each
/// checked; lines stream as `pn://localai-line`, then `pn://localai-done`.
#[tauri::command]
fn pn_local_ai_install(app: AppHandle, bundled: State<'_, Bundled>, installing: State<'_, Installing>) -> Result<(), String> {
    let core = bundled.0.clone().ok_or("This build carries no speech engine")?;
    let pin = setup::read_localai_pin(&core).ok_or("This build carries no Local AI model")?;
    let data = line::data_dir(&line::current(), line::appdata())?;
    if installing.0.load(Ordering::SeqCst) {
        return Err("The speech engine is being installed: try again when it is done".into());
    }
    static BUSY: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
    if BUSY.swap(true, Ordering::SeqCst) {
        return Err("The Local AI model is being installed already".into());
    }
    std::thread::spawn(move || {
        let r = setup::install_localai(&data, &pin, &mut |l| {
            let _ = app.emit("pn://localai-line", BenchLine { text: l });
        });
        BUSY.store(false, Ordering::SeqCst);
        if r.is_ok() {
            snapshot_soon(&app); // G7: as the Mac after an install (Setup.swift)
        }
        let _ = app.emit("pn://localai-done", BenchDone { ok: r.is_ok(), error: r.err() });
    });
    Ok(())
}

/// W15 (parity A17): the optional Link downloader (win/component/ytdlp.json): its state on this PC and the pin.
#[tauri::command]
async fn pn_linkdl(bundled: State<'_, Bundled>) -> Result<serde_json::Value, String> {
    let core = bundled.0.clone().ok_or("This build carries no speech engine")?;
    let pin = setup::read_linkdl_pin(&core).ok_or("This build carries no Link downloader")?;
    let data = line::data_dir(&line::current(), line::appdata())?;
    tauri::async_runtime::spawn_blocking(move || {
        serde_json::json!({ "state": setup::linkdl_state(&data, &pin), "version": pin.version, "sizeMb": pin.size.div_ceil(1_000_000) })
    })
    .await
    .map_err(|e| e.to_string())
}

/// W15 (A17): Install, Update or Remove of the Link downloader, never during a call or a transcription
/// (rules/components.yaml > during_a_call); lines stream as `pn://linkdl-line`. The answer is the new state.
#[tauri::command]
async fn pn_linkdl_change(app: AppHandle, bundled: State<'_, Bundled>, call: State<'_, Call>, job: State<'_, transcribe::Job>, remove: bool) -> Result<String, String> {
    if call.0.lock().map(|mut g| g.as_mut().is_some_and(|c| matches!(c.try_wait(), Ok(None)))).unwrap_or(true) {
        return Err("Wait for the call to end".into());
    }
    if job.0.lock().map(|g| g.is_some()).unwrap_or(true) {
        return Err("A recording is being transcribed".into());
    }
    let core = bundled.0.clone().ok_or("This build carries no speech engine")?;
    let pin = setup::read_linkdl_pin(&core).ok_or("This build carries no Link downloader")?;
    let data = line::data_dir(&line::current(), line::appdata())?;
    static BUSY: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
    if BUSY.swap(true, Ordering::SeqCst) {
        return Err("The Link downloader is being installed already".into());
    }
    let r = tauri::async_runtime::spawn_blocking(move || {
        if remove {
            setup::remove_linkdl(&data)?;
        } else {
            setup::install_linkdl(&data, &pin, &mut |l| {
                let _ = app.emit("pn://linkdl-line", BenchLine { text: l });
            })?;
        }
        Ok(setup::linkdl_state(&data, &pin).to_string())
    })
    .await
    .map_err(|e| e.to_string());
    BUSY.store(false, Ordering::SeqCst);
    r?
}

/// The call agent's component (agent.rs): pinned in this build, installed, its version.
#[tauri::command]
async fn pn_agent_component(bundled: State<'_, Bundled>) -> Result<serde_json::Value, String> {
    let core = bundled.0.clone();
    let data = line::data_dir(&line::current(), line::appdata())?;
    tauri::async_runtime::spawn_blocking(move || agent::status(core.as_deref(), &data)).await.map_err(|e| e.to_string())
}

/// Settings > Call agent > Install: the Claude Agent SDK from agent.lock into the venv; lines stream as
/// `pn://agent-line`, then `pn://agent-done`. Never during a call or while the speech engine is installed.
#[tauri::command]
fn pn_agent_install(app: AppHandle, bundled: State<'_, Bundled>, installing: State<'_, Installing>, remove: Option<bool>) -> Result<(), String> {
    let core = bundled.0.clone().ok_or("This build carries no speech engine")?;
    let lock = agent::lock_path(&core);
    if !lock.is_file() {
        return Err("This build carries no call agent".into());
    }
    let data = line::data_dir(&line::current(), line::appdata())?;
    if !setup::venv_python(&data).is_file() {
        return Err("Install the speech engine first".into());
    }
    if installing.0.load(Ordering::SeqCst) {
        return Err("The speech engine is being installed: try again when it is done".into());
    }
    if app.state::<Call>().0.lock().map(|g| g.is_some()).unwrap_or(false) {
        return Err("End the call first".into());
    }
    static BUSY: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
    if BUSY.swap(true, Ordering::SeqCst) {
        return Err("The call agent is being installed already".into());
    }
    let remove = remove == Some(true);
    std::thread::spawn(move || {
        let proxy = setup::resolve_proxy();
        let mut c = if remove { agent::remove_cmd(&data) } else { agent::install_cmd(&data, &lock, proxy.as_deref()) };
        let r = setup::run_lines(&mut c, &mut |l| {
            if l.starts_with("Collecting") || l.starts_with("Installing") || l.starts_with("Successfully") || l.starts_with("Uninstalling") {
                let _ = app.emit("pn://agent-line", BenchLine { text: l.to_string() });
            }
        })
        .map_err(|e| setup::plain_pip_error(&e, proxy.as_deref()).unwrap_or_else(|| setup::shown_pip_text(&e, proxy.as_deref())));
        BUSY.store(false, Ordering::SeqCst);
        if r.is_ok() {
            snapshot_soon(&app);
        }
        let _ = app.emit("pn://agent-done", BenchDone { ok: r.is_ok(), error: r.err() });
    });
    Ok(())
}

/// Installs or updates the speech engine (setup.rs): lines stream as `pn://setup-line`, then `pn://setup-done`.
#[tauri::command]
fn pn_setup(app: AppHandle, bundled: State<'_, Bundled>, running: State<'_, Running>, installing: State<'_, Installing>, prepping: State<'_, Prepping>) -> Result<(), String> {
    let core = bundled.0.clone().ok_or("This build carries no speech engine")?;
    let data = line::data_dir(&line::current(), line::appdata())?;
    if let Some(why) = setup::engine_busy(false, false, prepping.0.load(Ordering::SeqCst)) {
        return Err(why.into());
    }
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
        if r.is_ok() {
            snapshot_soon(&app);
        }
        let _ = app.emit("pn://setup-done", BenchDone { ok: r.is_ok(), error: r.err() });
    });
    Ok(())
}

/// The installed speech engine for the page: Python, lock, disk taken, downloaded models (PB-291, contract with PB-295).
#[tauri::command]
async fn pn_engine_info() -> Result<setup::EngineInfo, String> {
    tauri::async_runtime::spawn_blocking(|| {
        let data = line::data_dir(&line::current(), line::appdata())?;
        Ok(setup::engine_info(&data))
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Removes the speech engine and its models (setup::remove); never while a call, an install, a speed test or a preparation runs.
#[tauri::command]
async fn pn_engine_remove(call: State<'_, Call>, running: State<'_, Running>, installing: State<'_, Installing>, prepping: State<'_, Prepping>) -> Result<(), String> {
    // the flag first: it also keeps a call from starting while the engine is being taken away
    let flag = installing.0.clone();
    if flag.swap(true, Ordering::SeqCst) {
        return Err("The speech engine is being installed or removed already".into());
    }
    let call_running = match call.0.lock() {
        Ok(mut g) => match g.as_mut() {
            Some(c) => c.try_wait().map(|s| s.is_none()).unwrap_or(true),
            None => false,
        },
        Err(_) => true,
    };
    let test_running = match running.0.lock() {
        Ok(mut g) => match g.as_mut() {
            Some(c) => c.try_wait().map(|s| s.is_none()).unwrap_or(false),
            None => false,
        },
        Err(_) => false,
    };
    let busy = setup::engine_busy(call_running, test_running, prepping.0.load(Ordering::SeqCst));
    let r = if let Some(why) = busy.filter(|_| !call_running) {
        Err(why.to_string())
    } else {
        match line::data_dir(&line::current(), line::appdata()) {
            Ok(d) => tauri::async_runtime::spawn_blocking(move || setup::remove(&d, call_running))
                .await
                .unwrap_or_else(|e| Err(e.to_string())),
            Err(e) => Err(e),
        }
    };
    flag.store(false, Ordering::SeqCst);
    r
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
    // W15 (C4): never during a call: a running judge stops, and its call goes back to the queue once
    judge::stop(None);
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
        let st = setup::refreshed(&data, b)?;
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
    let req = if args.continue_call {
        // W15 (A16, AC17): the part 1 request, unchanged, plus resume_file; the recorder checks the file again
        let v = resumable(&core.python, &core.root, &data, &["start"], None)?;
        let req = v.get("request").filter(|r| r.is_object()).cloned().ok_or("Nothing to continue")?;
        // W15 (A22): the transcript of that call is still being finished (eng.tailContinue)
        if req.get("resume_file").and_then(|f| f.as_str()).is_some_and(tail_running) {
            return Err("eng.tailContinue".into());
        }
        req
    } else {
        // another start ends the offer to continue the last call (ResumableCall.mayRemove(.otherStart))
        let _ = std::fs::remove_file(data.join("state").join("resumable-call.json"));
        // G8 (M2): a project kept on the server alone records into its temporary workspace folder; its own folder
        // stays the project root for the tips, the series and the preparation (project_root)
        let slug = sheet::current_slug(&data);
        let place = match &slug {
            Some(s) if m2::needs_place(&data, s) => m2::place(&core.python, &core.root, &data, s)?,
            Some(_) => None,
            None => None,
        };
        let mut req = call::start_request(&args, place.as_deref().unwrap_or(&project))?;
        if place.is_some() {
            // QA live (0.36.1): the transcript's header names the project, not its workspace folder (the project's id),
            // as the Mac's request does with its slug
            req["slug"] = serde_json::json!(slug.clone().unwrap_or_default());
            req["project_root"] = serde_json::json!(project.display().to_string());
        }
        // PB-121: Tip frequency off starts the call with the Tips switch off (CallEngine.start)
        if settings::tip_frequency(&settings::read(&data)) == "off" {
            req["tip_frequency"] = serde_json::json!("off");
        }
        // W15 (B26, PB-250): the call type kept for this meeting series, else "auto" (the engine decides)
        let kind = callkind::request(&data, &callkind::project_of(&req), req["title"].as_str().unwrap_or(""));
        req["call_kind"] = serde_json::json!(kind);
        // W15 (D1): this series starts with this setup next time
        let _ = callkind::remember_setup(&data, &req);
        req
    };
    let part_req = req.clone();
    let part_started = chrono_now();
    // W8: the preparation chosen in Start call joins the call once its transcript is named (CallEngine.adoptPrep)
    let prep_base = args.prep_base.clone().filter(|b| prep::valid_base(b, &project));
    // W13 (D2): one call per meeting across host apps; the core holds the meeting's lock while this call runs
    let meeting_lock = match args.event_id.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        Some(ev) => Some(hold_meeting(&core, &data, ev, &l.product_name)?),
        None => None,
    };
    // W15 (A15, PB-268): a standby call starts on the PM's own speech too when another app held the microphone before
    // the recorder opens it (AutoStart.micInUse on the Mac)
    let mut req = req;
    if req.get("standby") == Some(&serde_json::json!(true)) {
        let held = meeting::audiocap(bundled.0.as_deref(), &data)
            .and_then(|exe| meeting::holders_now(&exe))
            .map(|h| !meeting::without_ours(h, &data, std::env::current_exe().ok().as_deref().and_then(|p| p.parent()), std::process::id()).is_empty())
            .unwrap_or(false);
        req["meeting_app"] = serde_json::json!(held);
    }
    call::prepare(&data, &req)?;
    // B16: project memory pauses while the call runs (call-active.json next to ai-state.json, as on the Mac)
    if let Err(e) = evidence::run(&core.python, &core.root, &data, "call_start", &serde_json::json!({}), None, |_| {}) {
        tips::log_window(&data, &format!("project memory: {e}"));
    }
    // W15 (B16): the built-in embedding engine for the call (topic meaning, project memory), when its model is here
    {
        let (py, root, d) = (core.python.clone(), core.root.clone(), data.clone());
        std::thread::spawn(move || embed::ensure(&py, &root, &d, std::time::Duration::from_secs(1)));
    }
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
    let notes_expected = notes_expected(&l.credential_target); // owed notes: only when the call gets notes at all
    let sync_version = app.package_info().version.to_string();
    let call_began = std::time::Instant::now();
    std::thread::spawn(move || {
        // Off the main thread: a window built inside a synchronous command waits for the event loop it blocks.
        strip::open(&app, &data);
        let mut last: Option<call::CallView> = None;
        let mut live = Live::new(&app, &data, req, identifier);
        live.prep_base = prep_base;
        live.meeting_lock = meeting_lock;
        live.event_end_ms = args.event_end_ms;
        live.event = call::event_ref(&args);
        let mut tick = 0u64;
        let mut marked = false;
        // W15 (A22, PB-262): the recorder saved the call and finishes its tail in the background; the call ends for the
        // window now and the slot is free for the next call, the after-call work waits for the recorder's exit
        let mut tail: Option<Child> = None;
        // PB-462: a Light call lets the embedding engine go (released at once and every minute); Full is as before
        let mut light_hold = embed::LightHold::default();
        // PB-465: the call's power and memory readings every 10 s, for call_ended's load
        let mut load = analytics::CallLoad::default();
        let mut last_status: Option<serde_json::Value> = None; // PB-465: the load when status.json is gone at the end
        let ok = loop {
            tick += 1;
            if tick % 20 == 1 {
                load.sample(&analytics::signals_now());
            }
            let status = call::read_status(&data);
            strip::tick(&app, &data, status.as_ref(), &strip_lang, &app.state::<Shortcuts>().now());
            if let Some(s) = status {
                last_status = Some(s.clone());
                let v = call::view(&s);
                if last.as_ref() != Some(&v) {
                    // owed notes (QA live, 0.36.1): marked as soon as the transcript is known, so a quit after Stop, in
                    // the tail or during the notes, or a killed process, still gets its notes at the next start
                    if notes_expected && !marked && !v.file.is_empty() {
                        marked = true;
                        let (py, root, d, f) = (python.clone(), core_root.clone(), data.clone(), PathBuf::from(&v.file));
                        std::thread::spawn(move || {
                            if let Err(e) = notesowed::run(&py, &root, &d, "mark", Some(&f), &[]) {
                                tips::log_window(&d, &format!("owed notes: not marked: {e}"));
                            }
                        });
                    }
                    let _ = app.emit("pn://call-status", v.clone());
                    last = Some(v);
                }
                if let Some(route) = light_hold.step(&s, std::time::Instant::now()) {
                    std::thread::spawn(move || embed::life_at(embed::PORT, &route));
                }
                live.feed(&app, &s, &python, &core_root);
                notices::feed_status(&app, &s);
                if call::saved_with_tail(&s) {
                    if let Ok(mut g) = slot.lock() {
                        tail = g.take();
                    }
                    if tail.is_some() {
                        break true;
                    }
                }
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
        let was_light = light_hold.was_light();
        if tail.is_none() {
            if let Ok(mut g) = slot.lock() {
                *g = None;
            }
        }
        if let Some(s) = call::read_status(&data) {
            live.feed(&app, &s, &python, &core_root); // the last lines and the stopped status
        }
        if !ok {
            // A25 (PB-172): a recorder that died never wrote "stopped"; the core closes its status
            let mut c = history::module_cmd(&python, &core_root, &data, "livetips_m0.call_tail");
            c.args(["launch", "--data", &data.to_string_lossy()]);
            let _ = one_shot(c);
        }
        strip::hide(&app);
        live.end();
        notices::tips_back(&app); // Try again belongs to the call
        let end_status = call::read_status(&data);
        // PB-465: the load is taken now, before the tail (a next call may own status.json by the time call_ended goes)
        load.sample(&analytics::signals_now());
        let load_facts = load.facts(call_began.elapsed().as_secs() / 60, end_status.as_ref().or(last_status.as_ref()), analytics::total_memory());
        let end = end_status.map(|s| call::view(&s));
        let lines = end.as_ref().map(|v| v.lines).or(last.as_ref().map(|v| v.lines)).unwrap_or(0);
        let file = end.map(|v| v.file).or(last.map(|v| v.file)).unwrap_or_default();
        // W15 (A16): the ended call can be continued for 60 minutes (the core's resumable_call keeps the state)
        let part = (ok && !file.is_empty()).then(|| serde_json::json!({"file": file, "request": part_req, "started": part_started}));
        close_call(
            part.as_ref(),
            |part| resumable(&python, &core_root, &data, &["ended"], Some(part)).map(|_| ()),
            || evidence::run(&python, &core_root, &data, "call_end", &serde_json::json!({}), None, |_| {}).map(|_| ()),
            |line| tips::log_window(&data, line),
        );
        expand_card(&app, false); // B11: the after-call screen needs the full window, without taking the focus
        signin::wake(); // PB-445: the gate applies after the call; signed out, this after-call screen closes now
        notices::call_ended(&app);
        set_call_menu(&app, false);
        set_call_keys(&app, &data, false);
        let error = (!ok).then(|| recorder_tail(&data));
        let _ = app.emit("pn://call-done", CallDone { ok, file: file.clone(), error, finishing: tail.is_some() });
        if ok && !file.is_empty() {
            let _ = app.emit("pn://continue-offer", ());
            let had_tail = tail.is_some();
            let minutes = call_began.elapsed().as_secs() / 60; // the call's own length, not the tail's
            if let Some(mut c) = tail {
                // A22: the notes, the server copy and the quality read the whole transcript: they wait for the tail
                tail_mark(&file, true);
                tips::log_window(&data, "call: saved, the transcript is finished in the background");
                let _ = c.wait();
                tail_mark(&file, false);
                let _ = app.emit("pn://call-finished", ());
            }
            if lines == 0 && !had_tail {
                // PB-172 (DeadCall.skipsNotes): nothing was recorded, no notes, no Notion page, no quality
                tips::log_window(&data, "call: no lines, the notes after the call are skipped");
            } else {
                // G8 (M2): the call's files are pending before anything else runs (the crash scan finds them too)
                let reg = m2::register(&python, &core_root, &data, std::path::Path::new(&file));
                if reg["ok"].as_bool() == Some(false) {
                    tips::log_window(&data, &format!("storage: the call's files were not registered: {}", reg["error"]));
                }
                write_quality(&app, &python, &core_root, &data, std::path::Path::new(&file));
                // PB-462: after a Light call the engine the quality check woke goes as after a Full call (40 s)
                if was_light {
                    embed::life_at(embed::PORT, embed::AFTER_CALL_RELEASE);
                }
                let md = PathBuf::from(&file);
                let notes_ok = write_notes(&app, &python, &core_root, &data, &identifier2, md.clone());
                // slice 4 (C8): the call's page in Notion, once its notes are there (nothing when Notion is not connected)
                if let Some(done) = notion::after_call(&python, &core_root, &data, &md, notes_ok) {
                    let _ = app.emit("pn://call-notion", done);
                }
                // slice 4 (A21): the recording's copy in Google Drive when Settings say so (a thread of its own, 40 s later)
                drive::after_call(&app, &data, &md);
                // C9: the Google Meet record names the voices 1.5 to 20 minutes after the call (a Meet link and a
                // Google account that allowed it; nothing otherwise)
                // the event's Meet code is kept with the call (MeetPick: another meeting's record never names its voices)
                let meet_ev = args.event_id.as_ref().map(|_| gmeet::CallEvent::of_call(
                    args.meet_link.clone(), args.event_start_ms, args.event_end_ms));
                gmeet::after_call(&app, &data, &md, meet_ev, part_req["title"].as_str().unwrap_or(""), &strip_lang);
                // E4: the automatic add of my items to Notion or HubSpot tasks, only with the PM's switch on (40 s later)
                tasksrc::after_call(&app, &data, &md);
                // W15 (C10): the call's copy on the Pacenote server, once its notes are there (nothing is sent unless
                // the project syncs and the PM is signed in: the core checks both first)
                // G8: the call's own project (a call in a workspace folder belongs to its project, not the current one)
                let slug = m2::slug_of(&python, &core_root, &data, &md).or_else(|| sheet::current_slug(&data));
                // PB-388: the calendar event the call started from (its uid and start, taken at the start) stays with
                // the call's state; only its key goes to the server
                let event = call::event_ref(&args);
                match sync::run(&python, &core_root, &data, &line::current(), &sync_version, "sync", std::path::Path::new(&file), slug.as_deref(), event.as_ref()) {
                    Ok(v) => pull::tell(&app, &v, std::path::Path::new(&file)),
                    Err(e) => tips::log_window(&data, &format!("sync: {e}")),
                }
                let _ = app.emit("pn://call-sync", ());
                // C13 (A7): the call's analysis after it ends, when the person's switch is on (the core checks it,
                // and skips a call that has a run); a thread of its own, its outcome in the log only
                {
                    let (p, r, d, m) = (python.clone(), core_root.clone(), data.clone(), md.clone());
                    std::thread::spawn(move || {
                        if let Some(v) = analysis::after_call(&p, &r, &d, &m, &line::current().credential_target) {
                            tips::log_window(&d, &format!("call analysis: auto {}", v.get("code").and_then(|c| c.as_str()).unwrap_or("?")));
                        }
                    });
                }
                // B16: the call's notes are there: project memory reads this call (after_notes), never during a call
                let key = secret::get(&secret::target(&identifier2)).ok().flatten();
                evidence::tick(&python, &core_root, &data, serde_json::json!({"trigger": "after_notes"}), key);
                // C6: the project index takes the new call in, so Ask finds it (the core waits after a failure)
                if let Ok(root) = project_dir(&app) {
                    if let Err(e) = evidence::index(&python, &core_root, &data, &root, false) {
                        tips::log_window(&data, &format!("index: {e}"));
                    }
                }
                // G8, G9: a project kept on the server: its copy's check (M3), then the graph of this call and the backfill
                if let Some(s) = slug.as_deref().filter(|s| sx3::on_server(&data, s)) {
                    let a = &app;
                    let ans = sx3::run(&python, &core_root, &data, &line::current(), &sync_version, "after_call", s, &serde_json::json!({}),
                        |ev| { let _ = a.emit("pn://sx3", serde_json::json!({ "slug": s, "event": ev })); });
                    match ans {
                        // PB-279: paused (a call began, battery under 20%, a metered network); G8: files still wait (offline, a
                        // refusal, not read back yet) or a call is not done on this PC: a pass every 5 minutes, each logged
                        ans if m2::again(&ans) => {
                            m2::log_waits(&data, s, &ans);
                            let (app2, slug2) = (app.clone(), s.to_string());
                            let slug3 = slug2.clone();
                            m2::keep_uploading(python.clone(), core_root.clone(), data.clone(), sync_version.clone(), slug2,
                                move |ev| { let _ = app2.emit("pn://sx3", serde_json::json!({ "slug": slug3, "event": ev })); });
                        }
                        _ => {}
                    }
                }
            }
            // W15 (C4): the quality judge, 60 s later, one call at a time and never during a call
            if lines > 0 || had_tail {
                judge_after_call(&app, &file, minutes, &part_req);
            }
            // W15 (G7): call_ended once, then call_quality, tip_scored and call_usage from the call's files
            analytics_step(&app, &["call".into(), "--file".into(), file.clone(), "--ended".into(), analytics::ended(minutes, load_facts).to_string()]);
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
    engine: keeper::Keeper,
    tips: Option<tips::Tail>,
    transcript: Option<tips::Tail>,
    /// W12: the call's `<stem>.speakers.json` (names by voice), pushed to the page on every change
    speakers: Option<speakers::Watch>,
    /// W15 (B23): the engine's `<stem>.app.threads.jsonl`, the Questions tab's events
    threads: Option<tips::Tail>,
    last_status: String,
    prep_base: Option<String>,
    last_meet: String,
    /// PB-467: the last "stand still" push (battery, covered), so the page hears only a change
    last_calm: String,
    /// G7: new tips lines since the last tip_shown count, and when it ran
    tips_new: bool,
    tips_counted: Option<std::time::Instant>,
    /// W13 (D2): the core's `call_lock hold` child of this call's meeting, ended with the call
    meeting_lock: Option<Child>,
    /// W13 (B25): the calendar event's end, so the tips window's time coach counts down to it (status.minutes_left)
    event_end_ms: Option<i64>,
    /// PB-388: the calendar event the call started from (`call::event_ref`), kept with the call once its transcript is named
    event: Option<serde_json::Value>,
    /// E4: the On me groups of the tips window (every 10 s; the task caches synced every 5 minutes), one read at a time
    onyou_at: Option<std::time::Instant>,
    onyou_sync_at: Option<std::time::Instant>,
    onyou_busy: Arc<AtomicBool>,
}

/// What a start of the tips engine needs, on its own so a restart runs off the call's loop.
struct EngineStart {
    app: AppHandle,
    data: PathBuf,
    req: serde_json::Value,
    identifier: String,
    python: PathBuf,
    core: PathBuf,
    file: String,
    tips_file: String,
    inbox: String,
}

impl EngineStart {
    /// The engine of the call, or why there is none (no key and no Claude Code, or another failure in logs/window.log).
    /// `join`: the call runs already (a restart).
    fn run(&self, join: bool) -> Result<Child, tips::Engine> {
        // W12: no key of its own: Claude Code on the person's Claude account (route "code"), when it is installed
        let key = match secret::get(&secret::target(&self.identifier)) {
            Ok(Some(k)) => Some(k),
            Ok(None) if tips::find_claude_cli(std::env::var_os("PATH")).is_some() => None,
            Ok(None) => {
                tips::log_window(&self.data, "tips engine not started: no Claude key and no Claude Code (Settings in the main window)");
                let t = notices::texts(&ui_lang());
                notices::post(&self.app, t.no_ai, notices::Level::Warning, Some((notices::Act::SettingsAt("ai".into()), t.settings.into())));
                return Err(tips::Engine::NoKey);
            }
            Err(e) => {
                tips::log_window(&self.data, &format!("tips engine not started: {e}"));
                return Err(tips::Engine::Failed);
            }
        };
        let state = self.data.join("state");
        let core_cfg: serde_json::Value = std::fs::read(self.data.join("config.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
        tips::carry_over_spend(&self.data, &chrono_now().chars().take(7).collect::<String>());
        let mut cfg = tips::sidecar_config(&self.req, &core_cfg, &self.data, &tips::tips_lang(&self.req, self.req.get("ui_lang").and_then(|v| v.as_str()).unwrap_or("en")));
        // W15 (B13, H2): Settings > Tips and the call agent, as CallEngine.startSidecar reads them from AppConfig
        match settings::run(&self.python, &self.core, &self.data, "sidecar", None) {
            Ok(v) => settings::merge_sidecar(&mut cfg, &v["sidecar"]),
            Err(e) => tips::log_window(&self.data, &format!("settings for the tips engine: {e} (defaults used)")),
        }
        // B16: the call's project memory (EvidenceLive.sidecarBlock), when it is on and the call is in a project
        match evidence::run(&self.python, &self.core, &self.data, "live", &serde_json::json!({"file": self.file}), None, |_| {}) {
            Ok(v) => evidence::merge_live(&mut cfg, &v["block"]),
            Err(e) => tips::log_window(&self.data, &format!("project memory for the tips engine: {e}")),
        }
        // G4: the Company playbook's copy of the call's organization (CompanyPlaybook.sidecarBlock), searched here only
        if let Some(pb) = company::block(&self.data, self.req.get("project_dir").and_then(|v| v.as_str()).unwrap_or("")) {
            cfg["company_playbook"] = pb;
        }
        // B2, B3: Settings > AI (routes, switch, chain, models) as the core planned them
        if let Some(p) = ai::read_plan(&self.data) {
            ai::merge_sidecar(&mut cfg, &p);
        }
        let cfg_path = state.join("sidecar-config.json");
        if let Err(e) = std::fs::write(&cfg_path, serde_json::to_vec_pretty(&cfg).unwrap_or_default()) {
            tips::log_window(&self.data, &format!("tips engine not started: sidecar-config.json: {e}"));
            return Err(tips::Engine::Failed);
        }
        let md = PathBuf::from(&self.file);
        let stem = md.file_stem().map(|x| x.to_string_lossy().into_owned()).unwrap_or_default();
        let out = self.data.join("runs").join(stem);
        let status = state.join("status.json");
        let (tips_out, inbox_p) = (PathBuf::from(&self.tips_file), PathBuf::from(&self.inbox));
        let files = tips::EngineFiles { config: &cfg_path, md: &md, status: &status, tips_out: &tips_out, inbox: &inbox_p, out: &out, state: &state };
        match tips::engine(&self.python, &self.core, &self.data, &files, key.as_deref(), join).and_then(|mut c| c.spawn().map_err(|e| e.to_string())) {
            Ok(child) => {
                let _ = job::adopt(&child);
                tips::log_window(&self.data, &format!("tips engine started (AI: {})", tips::ai_route(key.as_deref())));
                Ok(child)
            }
            Err(e) => {
                tips::log_window(&self.data, &format!("tips engine not started: {e}"));
                Err(tips::Engine::Failed)
            }
        }
    }
}

impl Live {
    fn new(app: &AppHandle, data: &std::path::Path, req: serde_json::Value, identifier: String) -> Self {
        // a new call: the last call's engine state (no key, failed) must not answer HELP NOW before this one's is known
        app.state::<TipsPage>().engine.store(tips::Engine::Waiting as u8, Ordering::SeqCst);
        app.state::<TipsPage>().retry.store(false, Ordering::SeqCst);
        Live { data: data.to_path_buf(), req, identifier, started: false, engine: keeper::Keeper::new(keeper::CALM), tips: None, transcript: None, speakers: None, threads: None, last_status: String::new(), last_meet: String::new(), last_calm: String::new(), tips_new: false, tips_counted: None, prep_base: None, meeting_lock: None, event_end_ms: None, event: None, onyou_at: None, onyou_sync_at: None, onyou_busy: Arc::new(AtomicBool::new(false)) }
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
            // PB-388: the call's calendar event stays with it from now on (no session, nothing is sent)
            if let Some(ev) = self.event.as_ref() {
                if let Err(e) = sync::keep_event(python, core, &self.data, std::path::Path::new(file), ev) {
                    tips::log_window(&self.data, &format!("sync: the call's event not kept: {e}"));
                }
            }
            self.speakers = Some(speakers::Watch::new(file));
            self.threads = winact::threads_file(tips_file).map(tips::Tail::new);
            let state = match self.engine_start(app, python, core, s).run(false) {
                Ok(c) => {
                    self.engine.first(c);
                    tips::Engine::Running
                }
                Err(e) => {
                    if e == tips::Engine::Failed {
                        notices::tips_stopped(app, notices::texts(&ui_lang()).engine_failed);
                    }
                    e
                }
            };
            page.engine.store(state as u8, Ordering::SeqCst);
            slice7::call_started(app, &self.data, &self.req, s, python, core); // W14: talk, recording, consent, PowerPoint
        }
        // an engine that stopped during the call starts again once, in the background; then the person decides
        let ending = matches!(s.get("state").and_then(|v| v.as_str()), Some("stopping" | "stopped"));
        if !ending {
            self.keep_engine(app, python, core, s, file);
        }
        let raw = with_minutes_left(s, self.event_end_ms, now_ms()).to_string();
        if raw != self.last_status {
            page.push(app, format!("window.setStatus({raw})"));
            self.last_status = raw;
        }
        // PB-467: battery and a minimized or hidden window stop the page's endless animations (the page adds Light mode itself)
        let covered = app.get_webview_window("tips").map(|w| w.is_minimized().unwrap_or(false) || !w.is_visible().unwrap_or(true)).unwrap_or(false);
        let calm = calm_js(power::on_battery(), covered);
        if calm != self.last_calm {
            page.push(app, calm.clone());
            self.last_calm = calm;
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
                self.tips_new = true;
            }
        }
        // G7 (tipLine): tip_shown for the cards that reached the window, at most once a minute (the end counts the rest)
        if self.tips_new && self.tips_counted.map(|t| t.elapsed().as_secs() >= 60).unwrap_or(true) {
            if let Some(args) = analytics::tips_args(tips_file) {
                self.tips_new = false;
                self.tips_counted = Some(std::time::Instant::now());
                let app = app.clone();
                std::thread::spawn(move || analytics_step(&app, &args));
            }
        }
        if let Some(t) = self.threads.as_mut() {
            let lines = tips::json_objects(t.lines());
            if !lines.is_empty() {
                page.push(app, format!("window.addThreadEvents && window.addThreadEvents([{}])", lines.join(",")));
            }
        }
        if let Some(js) = self.speakers.as_mut().and_then(|w| w.changed()) {
            page.push(app, js);
        }
        if !ending {
            self.onyou_tick(app, python, core, file);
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

    /// E4: the tips window's On me groups (NotionTasks.callPayload, HubSpotTasks.merge), off the status thread.
    fn onyou_tick(&mut self, app: &AppHandle, python: &std::path::Path, core: &std::path::Path, file: &str) {
        let now = std::time::Instant::now();
        if self.onyou_at.is_some_and(|t| now.duration_since(t) < std::time::Duration::from_secs(10)) || self.onyou_busy.load(Ordering::SeqCst) {
            return;
        }
        self.onyou_at = Some(now);
        let sync = self.onyou_sync_at.map_or(true, |t| now.duration_since(t) >= std::time::Duration::from_secs(300));
        if sync {
            self.onyou_sync_at = Some(now);
        }
        let busy = self.onyou_busy.clone();
        busy.store(true, Ordering::SeqCst);
        let (app, data, md) = (app.clone(), self.data.clone(), PathBuf::from(file));
        let c = sidecar::Core { python: python.to_path_buf(), root: core.to_path_buf(), source: "call" };
        std::thread::spawn(move || {
            if let Some(js) = tasksrc::call_tick(&c, &data, &md, sync) {
                app.state::<TipsPage>().push(&app, js);
            }
            busy.store(false, Ordering::SeqCst);
        });
    }

    fn engine_start(&self, app: &AppHandle, python: &std::path::Path, core: &std::path::Path, s: &serde_json::Value) -> EngineStart {
        let of = |k: &str| s.get(k).and_then(|v| v.as_str()).unwrap_or("").to_string();
        EngineStart {
            app: app.clone(), data: self.data.clone(), req: self.req.clone(), identifier: self.identifier.clone(),
            python: python.to_path_buf(), core: core.to_path_buf(), file: of("file"), tips_file: of("tips_file"), inbox: of("inbox_file"),
        }
    }

    /// keeper.rs: the engine that died is started again once; if that one dies too, the window says so with Try again.
    fn keep_engine(&mut self, app: &AppHandle, python: &std::path::Path, core: &std::path::Path, s: &serde_json::Value, file: &str) {
        let page = app.state::<TipsPage>();
        let retry = page.retry.swap(false, Ordering::SeqCst);
        let start = self.engine_start(app, python, core, s);
        let (data, state) = (self.data.clone(), self.data.join("state"));
        // the engine reads the status itself and may end with the call before this loop saw it: ask the file as it is now
        let going = || {
            call::read_status(&data).is_some_and(|n| {
                n.get("file").and_then(|v| v.as_str()) == Some(file) && !matches!(n.get("state").and_then(|v| v.as_str()), Some("stopping" | "stopped"))
            })
        };
        let Some(e) = self.engine.step(retry, going, |since| keeper::listens(&state, since), || Box::new(move || start.run(true))) else { return };
        page.engine.store(e as u8, Ordering::SeqCst);
        match e {
            tips::Engine::Restarting => {
                tips::log_window(&self.data, if retry { "tips engine: starting again (Try again)" } else { "tips engine stopped during the call, starting it again once (logs/tips-engine.log)" });
                notices::tips_back(app);
                if retry {
                    page.push(app, tips::toast_js(tips::engine_restarting_line(&ui_lang())));
                }
            }
            tips::Engine::Running => tips::log_window(&self.data, "tips engine: running again"),
            tips::Engine::Failed => {
                tips::log_window(&self.data, "tips engine: stopped again, tips are off until Try again (logs/tips-engine.log)");
                notices::tips_stopped(app, notices::texts(&ui_lang()).tips_stopped);
            }
            _ => {}
        }
    }

    /// The chosen preparation's files next to the transcript before the tips engine starts (the core copies them).
    fn adopt_prep(&self, python: &std::path::Path, core: &std::path::Path, file: &str) {
        let Some(base) = self.prep_base.as_deref() else { return };
        let root = self.req.get("project_root").and_then(|v| v.as_str());
        let mut c = prep::adopt_command(python, core, &self.data, base, std::path::Path::new(file), root);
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
    // D4: the preparation's AI from Settings > AI (the ChatGPT account, an OpenAI or Gemini key, the local model)
    let (plan, keys) = (ai::read_plan(&data), ai::provider_keys(&l.credential_target));
    let route = ai::route_for(plan.as_ref(), "prep", key.as_deref(), &keys);
    let mut req = sheet::prepare_request(args, &project, &data, &route, ai::has_key_for(&route, key.as_deref(), &keys), claude.as_deref(), &roots);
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
    let mut cmd = sheet::prepare_cmd(&core.python, &core.root, &data, &path, key.as_deref(), claude.as_deref())?;
    // F1: the Google links of the call are read by the core before the build, with the accounts that allowed it
    if let Some(g) = gcal::links_env(&data) {
        cmd.env("PN_GOOGLE", g);
    }
    // F4: the HubSpot snapshot is taken by the core before the build, with the key in this child only
    if let Some(h) = hubspot::prepare_env() {
        cmd.env("PN_HUBSPOT", h);
    }
    if let Some(p) = plan.as_ref() {
        ai::apply(&mut cmd, key.as_deref(), "prep", p, &keys);
        cmd.env("LT_AI_AUTO", "0");
    }
    let mut child = cmd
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
            let keys = ai::provider_keys(&line::current().credential_target);
            let route = ai::route_for(ai::read_plan(&data).as_ref(), "prep", key.as_deref(), &keys);
            let mut r = sheet::prepare_request(&req, &project, &data, &route, ai::has_key_for(&route, key.as_deref(), &keys), claude.as_deref(), &roots);
            if cmd == "sameday" {
                let base = req.get("base").and_then(|v| v.as_str()).unwrap_or("");
                if !sheet::valid_in(base, std::slice::from_ref(&project.1), false) {
                    return Err("The sheet is not in the project's calls folder".into());
                }
                r = serde_json::json!({"base": base, "route": route, "app_root": data});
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
        "create" | "language" => args.extend(["--request".into(), sheet::write_request(&data, "project", &req)?.into_os_string()]),
        "use" | "remove" => args.extend(["--slug".into(), req.get("slug").and_then(|v| v.as_str()).unwrap_or("").into()]),
        _ => {}
    }
    let first = cmd == "list" && sheet::registry(&data).0.is_empty() && old.is_dir();
    let (python, root, product) = (core.python.clone(), core.root.clone(), line::current().product_name);
    // PB-266: languages set in Settings are newer than the last pick in Start call
    let slug = req.get("slug").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let relang = if cmd == "language" { sheet::registry(&data).0.into_iter().find(|(s, _)| *s == slug).map(|(_, r)| r) } else { None };
    off_main(move || {
        if first {
            let a: Vec<std::ffi::OsString> = vec!["adopt".into(), "--support".into(), data.clone().into_os_string(), "--root".into(), old.into_os_string(), "--name".into(), product.into()];
            let _ = one_shot(sheet::core_cmd(&python, &root, &data, "projects", &a));
        }
        let out = one_shot(sheet::core_cmd(&python, &root, &data, "projects", &args))?;
        if let Some(r) = relang.filter(|_| out.get("error").map_or(true, |e| e.is_null())) {
            calllang::forget(&data, &r.display().to_string())?;
        }
        Ok(out)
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

/// PB-467: what the tips page needs to stand still (the endless animations stop): on battery, or the window minimized or
/// not shown. Light mode and a hidden page reach the page by themselves (status load_mode, visibilitychange).
fn calm_js(battery: bool, covered: bool) -> String {
    format!("window.LiveTips && LiveTips.setCalm({{battery:{battery},covered:{covered}}})")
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
    // PB-471: on Windows the updater starts the installer and ends this process at once (std::process::exit(0) in
    // tauri-plugin-updater's install), so RunEvent::Exit and its clean-quit mark never come and the next start said
    // the previous session crashed. Its on_before_exit hook writes the mark after the download and the signature check,
    // right before the installer starts; a kill during the download still counts as a crash. The hook replaces the
    // plugin's own one, so it also does that one's cleanup_before_exit.
    let h = app.clone();
    let updater = app
        .updater_builder()
        .on_before_exit(move || {
            mark_clean(&h, true);
            h.cleanup_before_exit();
        })
        .build()
        .map_err(|e| e.to_string())?;
    let u = updater.check().await.map_err(|e| e.to_string())?.ok_or("No update")?;
    if let Err(e) = u.download_and_install(|_, _| {}, || {}).await {
        mark_clean(&app, false); // the installer did not start and the app goes on: a later kill is a crash again
        return Err(format!("update: {e}"));
    }
    stop_core(&app);
    app.restart();
}

#[derive(Clone, Serialize)]
struct NotesDone {
    ok: bool,
    path: Option<String>,
    error: Option<String>,
    /// The call's id (its transcript's file name): a page acts only on its own call (review of 0e8b0833).
    id: String,
}

fn call_id(md: &std::path::Path) -> String {
    md.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()
}

/// After a call: its local numbers (livetips_m0.quality, <stem>.quality.json). `pn://call-quality` with the summary.
fn write_quality(app: &AppHandle, python: &std::path::Path, core: &std::path::Path, data: &std::path::Path, md: &std::path::Path) {
    let core_cfg: serde_json::Value = std::fs::read(data.join("config.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    let me = core_cfg.get("me_label").and_then(|v| v.as_str()).unwrap_or("Me").to_string();
    let version = app.package_info().version.to_string();
    // W15 (B16): the built-in engine, when the Local AI model is installed, for the said check
    let said = embed::ensure(python, core, data, std::time::Duration::from_secs(8));
    let r = tips::quality(python, core, data, md, &me, &version, said).and_then(|mut c| {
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
/// True when the call has its notes now (written here or before).
fn write_notes(app: &AppHandle, python: &std::path::Path, core: &std::path::Path, data: &std::path::Path, identifier: &str, md: PathBuf) -> bool {
    write_notes_as(app, python, core, data, identifier, md, false)
}

/// `rewrite`: Rewrite notes (A14): the full notes again over the existing ones (`callnotes --rewrite`).
fn write_notes_as(app: &AppHandle, python: &std::path::Path, core: &std::path::Path, data: &std::path::Path, identifier: &str, md: PathBuf, rewrite: bool) -> bool {
    let key = match secret::get(&secret::target(identifier)) {
        Ok(Some(k)) => Some(k),
        Ok(None) if tips::find_claude_cli(std::env::var_os("PATH")).is_some() => None,
        _ => return tips::find_notes(&md).is_some(),
    };
    if !rewrite && tips::find_notes(&md).is_some() {
        clear_owed(python, core, data, &md);
        return true;
    }
    // owed notes: one writer per call (the after-call step, the start, Try again and the page's button never write twice)
    let Some(_writing) = Writing::begin(&md) else { return tips::find_notes(&md).is_some() };
    let _ = app.emit("pn://call-notes", NotesDone { ok: false, path: None, error: None, id: call_id(&md) }); // started
    let _work = pull::NotesWork::begin(&md);
    let ev = evidence::notes_args(python, core, data, &md); // B16: the notes compare with the project memory
    let r = tips::notes(python, core, data, &md, key.as_deref()).and_then(|mut c| {
        c.args(&ev).args(["--phone-notes", &ui_lang()]); // C10: the phone's notes stay in a file written again
        if rewrite {
            c.arg("--rewrite");
        }
        let mut child = c.spawn().map_err(|e| e.to_string())?;
        let _ = job::adopt(&child);
        child.wait().map_err(|e| e.to_string())
    });
    let path = tips::find_notes(&md).map(|p| p.display().to_string());
    if matches!(&r, Ok(s) if tips::notes_busy(s.code())) {
        tips::log_window(data, "notes: another run writes this call's notes");
        return path.is_some();
    }
    let ok = matches!(&r, Ok(s) if s.success()) && path.is_some();
    let error = (!ok).then(|| match r {
        Err(e) => e,
        Ok(_) => "The notes were not written (see logs/notes.log)".into(),
    });
    if !ok {
        let t = notices::texts(&ui_lang());
        notices::post(app, t.notes_failed, notices::Level::Error, Some((notices::Act::RetryNotes(md.display().to_string()), t.try_again.into())));
    }
    if ok {
        clear_owed(python, core, data, &md);
    }
    let _ = app.emit("pn://call-notes", NotesDone { ok, path, error, id: call_id(&md) });
    ok
}

/// A Claude key or Claude Code: the notes step can run (write_notes_as asks the same).
fn notes_expected(identifier: &str) -> bool {
    matches!(secret::get(&secret::target(identifier)), Ok(Some(_))) || tips::find_claude_cli(std::env::var_os("PATH")).is_some()
}

fn clear_owed(python: &std::path::Path, core: &std::path::Path, data: &std::path::Path, md: &std::path::Path) {
    if let Err(e) = notesowed::run(python, core, data, "clear", Some(md), &[("why", "notes")]) {
        tips::log_window(data, &format!("owed notes: mark not cleared: {e}"));
    }
}

static WRITING: std::sync::Mutex<Vec<PathBuf>> = std::sync::Mutex::new(Vec::new());

/// The notes of this call are being written; a second writer gets None.
struct Writing(PathBuf);

impl Writing {
    fn begin(md: &std::path::Path) -> Option<Self> {
        let mut w = WRITING.lock().unwrap_or_else(|e| e.into_inner());
        if w.iter().any(|p| p == md) {
            return None;
        }
        w.push(md.to_path_buf());
        Some(Writing(md.to_path_buf()))
    }
}

impl Drop for Writing {
    fn drop(&mut self) {
        WRITING.lock().unwrap_or_else(|e| e.into_inner()).retain(|p| p != &self.0);
    }
}

/// The tips panel: on top, out of the taskbar, hidden from screen capture (WDA_EXCLUDEFROMCAPTURE, as the Mac panel's
/// sharingType none), the Mac page with the bridge for its messages.
fn open_tips(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("tips") {
        let _ = w.eval("location.reload()");
        show_quietly(&w);
        return;
    }
    let data = line::data_dir(&line::current(), line::appdata()).ok();
    let st = settings::read(&data.clone().unwrap_or_default());
    let card = tips::card_mode(&st); // W15 (B11): the compact card under the camera, Expand opens the window
    CARD.store(card, std::sync::atomic::Ordering::Relaxed);
    let mon = app.primary_monitor().ok().flatten();
    let (x, y) = mon
        .as_ref()
        .map(|m| if card { tips::card_spot(m.work_area(), m.scale_factor()) } else { tips::panel_spot(m.work_area(), m.scale_factor(), 440.0 + 16.0) })
        .unwrap_or((40.0, 40.0));
    let (w, h, min_h) = if card { (tips::CARD_WIDTH, 160.0, 96.0) } else { (440.0, 680.0, 360.0) };
    // PB-294: the full window comes back where it was left on this line, if that is still on a monitor (logical
    // pixels); the card always opens under the camera
    let fallback = tips::Geometry { x, y, w, h };
    let geo = if card {
        fallback
    } else {
        let areas: Vec<(f64, f64, f64, f64)> = app
            .available_monitors()
            .unwrap_or_default()
            .iter()
            .map(|m| {
                let (a, sc) = (m.work_area(), if m.scale_factor() > 0.0 { m.scale_factor() } else { 1.0 });
                (a.position.x as f64 / sc, a.position.y as f64 / sc, a.size.width as f64 / sc, a.size.height as f64 / sc)
            })
            .collect();
        data.as_deref().and_then(tips::load_geometry).map(|g| tips::visible_geometry(g, &areas, fallback)).unwrap_or(fallback)
    };
    let r = WebviewWindowBuilder::new(app, "tips", WebviewUrl::App("tips/index.html".into()))
        .title("Pacenote tips")
        .inner_size(geo.w, geo.h)
        .position(geo.x, geo.y)
        .min_inner_size(320.0, min_h)
        .decorations(!card)
        .always_on_top(tips::SPEC.always_on_top)
        .skip_taskbar(tips::SPEC.skip_taskbar)
        .content_protected(settings::flag(&st, "stealthDefault", tips::SPEC.content_protected))
        .focused(tips::SPEC.focused)
        .initialization_script(tips::BRIDGE)
        .initialization_script(&tips::prefs_script(&ui_lang(), &app.state::<Shortcuts>().now(), card, &tips::look_in(&st, &line::current().default_style)))
        .build();
    match r {
        Ok(w) => {
            let w2 = w.clone();
            w.on_window_event(move |ev| {
                if matches!(ev, tauri::WindowEvent::Moved(_) | tauri::WindowEvent::Resized(_)) {
                    save_tips_geometry(&w2);
                }
            });
        }
        Err(e) => eprintln!("tips window: {e}"),
    }
}

/// Remembers where the panel is (logical pixels) in the line's data folder, for the next call.
fn save_tips_geometry(w: &tauri::WebviewWindow) {
    if CARD.load(std::sync::atomic::Ordering::Relaxed) {
        return; // the compact card's place under the camera is not the window's place
    }
    let (Ok(p), Ok(sz), Ok(sc), Ok(data)) = (w.outer_position(), w.inner_size(), w.scale_factor(), line::data_dir(&line::current(), line::appdata())) else { return };
    if sz.width == 0 || sz.height == 0 || p.x <= -30000 {
        return; // minimized or not yet laid out
    }
    tips::save_geometry(&data, tips::Geometry { x: p.x as f64 / sc, y: p.y as f64 / sc, w: sz.width as f64 / sc, h: sz.height as f64 / sc });
}

/// W15 (B11): the tips window shows as the compact card (Settings > Calls); Expand or the end of the call turns it
/// into the full window for the rest of the call.
static CARD: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

fn card_size(app: &AppHandle, css: f64) {
    let Some(w) = app.get_webview_window("tips") else { return };
    if !CARD.load(std::sync::atomic::Ordering::Relaxed) {
        return;
    }
    let work = w.current_monitor().ok().flatten().map(|m| m.work_area().size.height as f64 / m.scale_factor().max(1.0)).unwrap_or(1000.0);
    let _ = w.set_size(tauri::LogicalSize::new(tips::CARD_WIDTH, tips::card_height(css, work)));
}

fn expand_card(app: &AppHandle, activate: bool) {
    if !CARD.swap(false, std::sync::atomic::Ordering::Relaxed) {
        return;
    }
    let Some(w) = app.get_webview_window("tips") else { return };
    let _ = w.set_decorations(true);
    let _ = w.set_min_size(Some(tauri::LogicalSize::new(320.0, 360.0)));
    let _ = w.set_size(tauri::LogicalSize::new(440.0, 680.0));
    if let Some(m) = w.current_monitor().ok().flatten() {
        let (x, y) = tips::panel_spot(m.work_area(), m.scale_factor(), 440.0 + 16.0);
        let _ = w.set_position(tauri::LogicalPosition::new(x, y));
    }
    app.state::<TipsPage>().push(app, "window.LiveTips && LiveTips.setView && LiveTips.setView('window')".into());
    if activate {
        let _ = w.show();
        let _ = w.set_focus();
    } else {
        show_quietly(&w);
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

/// The interface language: what the window said in this run, else what it said last time (QA live, 0.36.1: a notice at
/// the start came in English in a Ukrainian window, as the only place looked at was the last call's request).
pub(crate) fn ui_lang() -> String {
    if let Some(l) = UI_LANG.lock().map(|l| l.clone()).ok().filter(|l| !l.is_empty()) {
        return l;
    }
    line::data_dir(&line::current(), line::appdata()).map(|d| saved_lang(&d)).unwrap_or_else(|_| "en".into())
}

/// The language kept in the data folder (`state/ui-lang`), else the one of the last call's request, else English.
fn saved_lang(data: &std::path::Path) -> String {
    let kept = std::fs::read_to_string(data.join("state").join("ui-lang")).ok().map(|s| s.trim().to_string());
    let last = || {
        let b = std::fs::read(data.join("control").join("start.json")).ok()?;
        serde_json::from_slice::<serde_json::Value>(&b).ok()?.get("ui_lang")?.as_str().map(String::from)
    };
    match kept.filter(|l| l == "uk" || l == "en").or_else(last).as_deref() {
        Some("uk") => "uk".into(),
        _ => "en".into(),
    }
}

fn keep_lang(data: &std::path::Path, lang: &str) {
    let f = data.join("state").join("ui-lang");
    if std::fs::read_to_string(&f).map(|s| s.trim() == lang).unwrap_or(false) {
        return;
    }
    if let Err(e) = std::fs::create_dir_all(data.join("state")).and_then(|_| std::fs::write(&f, lang)) {
        tips::log_window(data, &format!("the window's language was not kept: {e}"));
    }
}

/// A notice at the start waits (at most 10 s) for the window to say its language: the first start of a build that
/// keeps it has nothing kept yet.
fn wait_for_lang() {
    for _ in 0..100 {
        if UI_LANG.lock().map(|l| !l.is_empty()).unwrap_or(true) {
            return;
        }
        std::thread::sleep(std::time::Duration::from_millis(100));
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
            if on {
                let t = notices::texts(&ui_lang());
                notices::post(app, &t.shortcut_taken.replace("{key}", &accel), notices::Level::Warning, None);
            }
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
        // W15 (A15): Start now from the strip while the call waits in standby (FloatingCallControls.go)
        "go" => call::request_go(&data),
        _ => Err("Unknown strip action".into()),
    }
}

/// A message of the tips page (webkit.messageHandlers.liveTips.postMessage on the Mac).
#[tauri::command]
fn pn_tips_action(app: AppHandle, msg: serde_json::Value, call: State<'_, Call>, page: State<'_, TipsPage>) -> Result<(), String> {
    let data = line::data_dir(&line::current(), line::appdata())?;
    let act = tips::action(&msg);
    // PB-294: no engine to answer (no key, or it failed): a line in the window instead of an inbox nobody reads
    if let Some(js) = tips::no_engine_reply(&act, tips::Engine::from_u8(page.engine.load(Ordering::SeqCst)), &ui_lang()) {
        page.push(&app, js);
        if page.engine.load(Ordering::SeqCst) == tips::Engine::Failed as u8 {
            notices::tips_stopped(&app, notices::texts(&ui_lang()).tips_stopped); // its Try again, if it was closed
        }
        return Ok(());
    }
    match act {
        // W15 (D16): End the call? in the tips window first, as AskCenter does on the Mac
        tips::Action::EndCall => {
            let _ = &call;
            notices::ask_end_call(&app, "tips");
            Ok(())
        }
        tips::Action::Notice(id, item) => notices::pn_notice(app.clone(), id, item),
        tips::Action::AskAnswer(id, b) => notices::pn_ask_answer(app.clone(), id, b),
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
            // W15 (B26): a type picked in the tips window is kept for the series (Prompter.swift, CallModeDefaults)
            if key == "call_kind" {
                if let (Some(v), Ok(b)) = (value.as_str(), std::fs::read(data.join("control").join("start.json"))) {
                    let start: serde_json::Value = serde_json::from_slice(&b).unwrap_or_default();
                    if let Err(e) = callkind::remember(&data, v, &callkind::project_of(&start), start["title"].as_str().unwrap_or("")) {
                        tips::log_window(&data, &format!("call type not kept: {e}"));
                    }
                }
            }
            // PB-266: the languages picked in the tips window are the project's next default
            if key == "call_lang" {
                if let Err(e) = calllang::picked_in_call(&data, value.as_str().unwrap_or("")) {
                    tips::log_window(&data, &format!("call languages not kept: {e}"));
                }
            }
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
        tips::Action::Go => call::request_go(&data),
        tips::Action::Ready => {
            page.flush(&app);
            Ok(())
        }
        tips::Action::Core(msg) => {
            // W15: learning and register lines in the core, off the window's thread; a failure goes to window.log
            let status = call::read_status(&data).unwrap_or_default();
            let start: serde_json::Value = std::fs::read(data.join("control").join("start.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
            let route = tips::ai_route(secret::get(&secret::target(&line::current().credential_target)).ok().flatten().as_deref());
            let req = winact::request(&msg, &status, &start, &app.package_info().version.to_string(), route);
            let core = sidecar::probe_here(app.state::<Bundled>().0.clone())?;
            std::thread::spawn(move || {
                if let Err(e) = winact::run(winact::command(&core.python, &core.root, &data), &req) {
                    tips::log_window(&data, &format!("window action {}: {e}", msg.get("action").and_then(|v| v.as_str()).unwrap_or("?")));
                }
            });
            Ok(())
        }
        tips::Action::Thread(m) => {
            let inbox = call::read_status(&data).and_then(|s| s.get("inbox_file").and_then(|v| v.as_str()).map(PathBuf::from));
            match (inbox, winact::thread_line(&tips::hms(), &m)) {
                (Some(p), Some(l)) => tips::append_line(&p, &l),
                (None, _) => Err("No call is running".into()),
                _ => Ok(()),
            }
        }
        tips::Action::Ext(id, op) => {
            // E4: a tick or Remove in On me on an item of an earlier call, a Notion page or a HubSpot task
            let file = call::read_status(&data).and_then(|s| s.get("file").and_then(|v| v.as_str()).map(PathBuf::from)).ok_or("No call is running")?;
            let core = sidecar::probe_here(app.state::<Bundled>().0.clone())?;
            let app2 = app.clone();
            std::thread::spawn(move || {
                match tasksrc::call_action(&core, &data, &file, &id, &op, &app2.package_info().version.to_string()) {
                    Ok(v) if v["error"] == "locked" => {   // G3: the closed feature's panel, as the Mac's LockedModuleWindow
                        show_main(&app2);
                        let _ = app2.emit("pn://module-locked", serde_json::json!({ "module": "notion", "level": "write" }));
                    }
                    Ok(v) if v["ok"].as_bool() == Some(false) => tips::log_window(&data, &format!("On me {op}: {}", v["error"].as_str().unwrap_or("refused"))),
                    Err(e) => tips::log_window(&data, &format!("On me {op}: {e}")),
                    _ => {}
                }
                if let Some(js) = tasksrc::call_tick(&core, &data, &file, false) {
                    app2.state::<TipsPage>().push(&app2, js);
                }
            });
            Ok(())
        }
        tips::Action::OpenSource(r) => {
            let roots: Vec<PathBuf> = project_dir(&app).into_iter().collect();
            match winact::resolve_source(&r, &roots, |p| p.exists()) {
                Some(winact::Source::File(p)) => std::process::Command::new("explorer.exe").arg(p).spawn().map(|_| ()).map_err(|e| e.to_string()),
                Some(winact::Source::Web(u)) => std::process::Command::new("explorer.exe").arg(u).spawn().map(|_| ()).map_err(|e| e.to_string()),
                None => {
                    page.push(&app, "window.toastMsg && window.toastMsg(document.documentElement.lang === 'uk' ? 'Цього джерела немає в папках проєкту дзвінка' : 'The source is not in this call\\'s project folders')".into());
                    Ok(())
                }
            }
        }
        tips::Action::Main(screen) => {
            show_main(&app);
            let _ = app.emit("pn://goto", screen);
            Ok(())
        }
        tips::Action::SoundSettings => std::process::Command::new("explorer.exe").arg("ms-settings:sound").spawn().map(|_| ()).map_err(|e| e.to_string()),
        tips::Action::Log(s) => {
            tips::log_window(&data, &s);
            Ok(())
        }
        tips::Action::CardSize(h) => {
            card_size(&app, h);
            Ok(())
        }
        tips::Action::Expand => {
            expand_card(&app, true);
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
fn pn_key_set(app: AppHandle, key: String) -> Result<(), String> {
    let k = secret::clean_key(&key)?;
    let l = line::current();
    secret::set(&secret::target(&l.credential_target), &l.product_name, &k)?;
    snapshot_soon(&app); // G7: a new way to the AI (AccountLogin)
    Ok(())
}

#[tauri::command]
fn pn_key_clear() -> Result<(), String> {
    secret::delete(&secret::target(&line::current().credential_target))
}

/// W12 (slice 5): one Pacenote account request through the core (account.rs); the session stays in Credential Manager.
/// Parity G1: Continue with Google for the Pacenote account (the browser, then the server). Answers like pn_account.
#[tauri::command]
async fn pn_account_google(app: AppHandle, bundled: State<'_, Bundled>, hint: Option<String>) -> Result<serde_json::Value, String> {
    let bundled = bundled.0.clone();
    let version = app.package_info().version.to_string();
    tauri::async_runtime::spawn_blocking(move || {
        let core = sidecar::probe_here(bundled)?;
        let l = line::current();
        let data = line::data_dir(&l, line::appdata())?;
        std::fs::create_dir_all(data.join("state")).map_err(|e| e.to_string())?;
        account::google(&core.python, &core.root, &data, &l, &version, hint)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// G1: Cancel while the browser waits for Google.
#[tauri::command]
fn pn_account_google_cancel() {
    account::cancel_google();
}

#[tauri::command]
async fn pn_account(app: AppHandle, bundled: State<'_, Bundled>, req: serde_json::Value) -> Result<serde_json::Value, String> {
    let bundled = bundled.0.clone();
    let version = app.package_info().version.to_string();
    // W15 (G6): signing out ends the console's session too (its window has no data on disk)
    let logout = req.get("op").and_then(|v| v.as_str()) == Some("logout");
    if logout {
        if let Some(w) = app.get_webview_window("console") {
            let _ = w.destroy();
        }
    }
    tauri::async_runtime::spawn_blocking(move || {
        let core = sidecar::probe_here(bundled)?;
        let l = line::current();
        let data = line::data_dir(&l, line::appdata())?;
        std::fs::create_dir_all(data.join("state")).map_err(|e| e.to_string())?;
        // G5: the team lead stops seeing this account's calendar before its session ends
        if logout && server::calendar_due(&data) {
            if let Err(e) = server::calendar_sync(&core.python, &core.root, &data, &l, &version, "signout") {
                tips::log_window(&data, &format!("team calendar: {e}"));
            }
        }
        let out = account::run(&core.python, &core.root, &data, &l, &version, &req);
        if logout {
            company::signed_out(&data);     // G4: no organization's playbook stays on this PC
        }
        out
    })
    .await
    .map_err(|e| e.to_string())?
}

/// W15 (G7): one step of the core's analytics in this thread; a failure only goes to the log. True when the core
/// answered.
fn analytics_step(app: &AppHandle, args: &[String]) -> bool {
    let bundled = app.state::<Bundled>().0.clone();
    let Ok(core) = sidecar::probe_here(bundled) else { return false };
    let Ok(data) = line::data_dir(&line::current(), line::appdata()) else { return false };
    let version = app.package_info().version.to_string();
    match analytics::run(&core.python, &core.root, &data, &line::current(), &version, &ui_lang(), args) {
        Ok(_) => true,
        Err(e) => {
            tips::log_window(&data, &e);
            false
        }
    }
}

/// PB-471: the clean-quit mark alone (`analytics clean`; `clean == false` takes it back). It needs no session, no
/// policy and no network. Written by the updater's hook right before its installer ends the app (no Exit event comes
/// then), and at Exit when the `quit` step failed. A kill writes nothing, so the next start still says crash.
pub fn mark_clean(app: &AppHandle, clean: bool) {
    let bundled = app.state::<Bundled>().0.clone();
    let Ok(core) = sidecar::probe_here(bundled) else { return };
    let Ok(data) = line::data_dir(&line::current(), line::appdata()) else { return };
    let version = app.package_info().version.to_string();
    let mut args = vec!["clean".to_string()];
    if !clean {
        args.push("--off".into());
    }
    let mut c = analytics::command(&core.python, &core.root, &data, &args, &version, &ui_lang(), &line::current().line, false);
    match c.output() {
        Ok(o) if o.status.success() => {}
        Ok(o) => tips::log_window(&data, &format!("clean mark: exit {:?}", o.status.code())),
        Err(e) => tips::log_window(&data, &format!("clean mark: {e}")),
    }
}

/// G7 (AnalyticsTracker.snapshotIfDue): settings_snapshot with what only the shell knows; `force` after an install
/// or an AI change (the Mac's Setup, AccountLogin and AIRoute.logSwitch), else once a day.
fn snapshot_step(app: &AppHandle, force: bool) {
    let Ok(data) = line::data_dir(&line::current(), line::appdata()) else { return };
    let cred = line::current().credential_target;
    #[cfg(windows)]
    let has = |t: String| secret::get(&t).ok().flatten().is_some();
    #[cfg(not(windows))]
    let has = |_t: String| false;
    let facts = analytics::snapshot_facts(&gcal::load(&data), has(notion::oauth_target(&cred)) || has(notion::key_target(&cred)), has(hubspot::key_target(&cred)));
    let mut args = vec!["snapshot".to_string(), "--props".into(), facts.to_string()];
    if force {
        args.push("--force".into());
    }
    analytics_step(app, &args);
}

/// G7: a fresh settings_snapshot off the main thread, a few seconds after the change settled (the Mac waits 3 s).
pub fn snapshot_soon(app: &AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_secs(3));
        snapshot_step(&app, true);
    });
}

/// W15 (G7): one action event from the shell (AnalyticsTracker.action), off the main thread.
pub fn track_action(app: &AppHandle, name: &str, scr: &str) {
    let Ok(args) = analytics::action_args(name, scr) else { return };
    let app = app.clone();
    std::thread::spawn(move || analytics_step(&app, &args));
}

/// app_launch now, then this week's calls of every project and a send after 60 s and every hour (AnalyticsTracker).
fn analytics_loop(app: AppHandle) {
    analytics_step(&app, &["launch".into()]);
    snapshot_step(&app, false); // G7: settings_snapshot once a day at the first launch of the day (the core keeps the day)
    std::thread::sleep(std::time::Duration::from_secs(60));
    loop {
        if let Ok(data) = line::data_dir(&line::current(), line::appdata()) {
            let roots = sheet::registry(&data).0.into_iter().map(|(_, root)| root.join("live"));
            for live in roots.chain(m2::live_folders(&data)) {
                if live.is_dir() {
                    analytics_step(&app, &["call".into(), "--live".into(), live.to_string_lossy().into_owned()]);
                }
            }
        }
        analytics_step(&app, &["flush".into()]);
        analytics_step(&app, &["weekly".into()]); // G7: the weekly schema 1 batch, while the Mac still sends it
        std::thread::sleep(std::time::Duration::from_secs(3600));
    }
}

/// W15 (G7): Settings > Privacy > Help improve Pacenote (consent), one event from the page (track), Show what is sent
/// (preview). The page never sends: the hourly step does.
#[tauri::command]
async fn pn_analytics(app: AppHandle, bundled: State<'_, Bundled>, op: String, on: Option<bool>, event: Option<String>, props: Option<serde_json::Value>, scr: Option<String>) -> Result<serde_json::Value, String> {
    let args = analytics::page_args(&op, on, event.as_deref(), props.as_ref(), scr.as_deref())?;
    let (core, data) = core_and_data(&bundled)?;
    let version = app.package_info().version.to_string();
    let preview = op == "preview";
    let off = op == "consent" && on == Some(false);
    let r = off_main(move || analytics::run(&core.python, &core.root, &data, &line::current(), &version, &ui_lang(), &args)).await?;
    if off {
        judge::stop(Some("analytics_off")); // W15 (C4): Help improve Pacenote off stops a running judge at once
    }
    if preview {
        // Show what is sent: the batches waiting, in usage\next-batch.json, shown in Explorer (the Mac's Finder)
        if let Some(p) = r.get("path").and_then(|p| p.as_str()) {
            open_call(std::path::Path::new(p), "folder")?;
        }
    }
    Ok(r)
}

/// PB-454 (parity H23): Settings > Account > Apps (`apps.rs`): the settings, the server's switch, the token list, a
/// token made or revoked after Windows Hello confirms the owner, Clear holds. No key reaches the page; a new token's
/// string comes once, in the answer to `create`.
#[tauri::command]
async fn pn_apps(app: AppHandle, bundled: State<'_, Bundled>, op: String, args: Option<serde_json::Value>) -> Result<serde_json::Value, String> {
    let (core, data) = core_and_data(&bundled)?;
    let env = apps::Env { python: core.python, core: core.root, data, version: app.package_info().version.to_string() };
    #[cfg(windows)]
    let hwnd = app.get_webview_window("main").and_then(|w| w.hwnd().ok()).map(|h| h.0 as isize).unwrap_or(0);
    #[cfg(not(windows))]
    let hwnd = { let _ = &app; 0isize };
    let uk = ui_lang() == "uk";
    let reason = match (op.as_str(), uk) {
        ("revoke", true) => "відкликати токен застосунку",
        ("revoke", false) => "revoke an app token",
        (_, true) => "створити токен застосунку для ваших AI-маршрутів",
        _ => "make an app token for your AI routes",
    }
    .to_string();
    let args = args.unwrap_or_default();
    off_main(move || apps::op(&env, &line::current(), &op, &args, &|| hello::verify(hwnd, &reason))).await
}

/// W15 (G2): the Windows Hello lock of the saved session (`hello.rs`): "get" says whether it is on and unlocked,
/// "set" turns it on or off after Windows Hello confirms the owner, "unlock" opens the saved session for this run.
#[tauri::command]
async fn pn_account_lock(app: AppHandle, op: String, on: Option<bool>) -> Result<serde_json::Value, String> {
    let l = line::current();
    #[cfg(windows)]
    let hwnd = app.get_webview_window("main").and_then(|w| w.hwnd().ok()).map(|h| h.0 as isize).unwrap_or(0);
    #[cfg(not(windows))]
    let hwnd = { let _ = &app; 0isize };
    let reason = if ui_lang() == "uk" { "відкрити ваш акаунт Pacenote" } else { "open your Pacenote account" }.to_string();
    tauri::async_runtime::spawn_blocking(move || {
        let id = l.credential_target.clone();
        let verdict = |r: hello::Verdict| match r {
            hello::Verdict::Verified => None,
            hello::Verdict::Cancelled => Some(serde_json::json!({ "ok": false, "cancelled": true })),
            hello::Verdict::Unavailable => Some(serde_json::json!({ "ok": false, "error": "unavailable" })),
            hello::Verdict::Failed(e) => Some(serde_json::json!({ "ok": false, "error": e })),
        };
        match op.as_str() {
            "get" => Ok(serde_json::json!({ "ok": true, "on": hello::lock_on(&id), "unlocked": hello::unlocked() })),
            "unlock" => {
                if let Some(no) = verdict(hello::verify(hwnd, &reason)) {
                    return Ok(no);
                }
                hello::set_unlocked(true);
                Ok(serde_json::json!({ "ok": true, "on": true, "unlocked": true }))
            }
            "set" => {
                let on = on.ok_or("on is missing")?;
                if let Some(no) = verdict(hello::verify(hwnd, &reason)) {
                    return Ok(no);
                }
                #[cfg(windows)]
                {
                    let t = hello::lock_target(&id);
                    if on { secret::set(&t, &l.product_name, "1")? } else { secret::delete(&t)? }
                }
                hello::set_unlocked(true);
                Ok(serde_json::json!({ "ok": true, "on": on, "unlocked": true }))
            }
            _ => Err("Unknown step".into()),
        }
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

/// The Claude, OpenAI and Gemini keys of this line, by the child's variable names (never logged or returned).
fn ai_keys(l: &line::Line) -> Result<Vec<(&'static str, String)>, String> {
    let mut v = vec![];
    if let Some(k) = secret::get(&secret::target(&l.credential_target))? {
        v.push(("CLAUDE_API", k));
    }
    v.extend(ai::provider_keys(&l.credential_target));
    Ok(v)
}

/// One request to the core's `livetips_m0.ai_setup` (ai.rs), the keys in its environment only.
fn ai_run(bundled: Option<PathBuf>, req: &serde_json::Value) -> Result<serde_json::Value, String> {
    use std::io::Write;
    let l = line::current();
    let core = sidecar::probe_here(bundled)?;
    let data = line::data_dir(&l, line::appdata())?;
    let mut child = ai::command(&core.python, &core.root, &data, &ai_keys(&l)?).spawn().map_err(|e| format!("ai_setup: {e}"))?;
    let _ = job::adopt(&child);
    if let Some(mut i) = child.stdin.take() {
        i.write_all(req.to_string().as_bytes()).map_err(|e| format!("ai_setup: {e}"))?;
    }
    let out = child.wait_with_output().map_err(|e| format!("ai_setup: {e}"))?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).lines().last().unwrap_or("ai_setup failed").to_string());
    }
    serde_json::from_slice(&out.stdout).map_err(|e| format!("ai_setup: {e}"))
}

/// B2, B3, F6, F7, F9: Settings > AI (status, set, catalog, ping, plan) through the core.
#[tauri::command]
async fn pn_ai(app: AppHandle, bundled: State<'_, Bundled>, req: serde_json::Value) -> Result<serde_json::Value, String> {
    let bundled = bundled.0.clone();
    let req = ai::request(&req)?;
    let set = req.get("op").and_then(|v| v.as_str()) == Some("set");
    let out = tauri::async_runtime::spawn_blocking(move || ai_run(bundled, &req)).await.map_err(|e| e.to_string())??;
    if set {
        snapshot_soon(&app); // G7: AIRoute.logSwitch, a fresh settings_snapshot after an AI change
    }
    Ok(out)
}

/// B2: an OpenAI or Gemini key into Credential Manager, then the AI plan again.
#[tauri::command]
async fn pn_ai_key_set(app: AppHandle, bundled: State<'_, Bundled>, provider: String, key: String) -> Result<serde_json::Value, String> {
    let k = ai::clean_key(&provider, &key)?;
    let l = line::current();
    secret::set(&ai::target(&l.credential_target, &provider).ok_or("Unknown provider")?, &l.product_name, &k)?;
    snapshot_soon(&app);
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || ai_run(bundled, &serde_json::json!({"op": "status"}))).await.map_err(|e| e.to_string())?
}

#[tauri::command]
async fn pn_ai_key_clear(bundled: State<'_, Bundled>, provider: String) -> Result<serde_json::Value, String> {
    secret::delete(&ai::target(&line::current().credential_target, &provider).ok_or("Unknown provider")?)?;
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || ai_run(bundled, &serde_json::json!({"op": "status"}))).await.map_err(|e| e.to_string())?
}

/// F6: the Claude or ChatGPT account sign-in in a console window of its own (`claude auth login`, `codex login`).
#[tauri::command]
fn pn_ai_signin(kind: String) -> Result<(), String> {
    let args = ai::signin_args(&kind).ok_or("Unknown account")?;
    let data = line::data_dir(&line::current(), line::appdata())?;
    let plan = ai::read_plan(&data).unwrap_or_default();
    let cli = plan["clis"][kind.as_str()].as_str().filter(|p| !p.is_empty()).map(PathBuf::from)
        .or_else(|| if kind == "code" { tips::find_claude_cli(std::env::var_os("PATH")) } else { None })
        .ok_or(if kind == "code" { "Claude Code is not on this computer" } else { "The Codex CLI is not on this computer" })?;
    let mut c = std::process::Command::new(cli);
    c.args(args);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0000_0010); // CREATE_NEW_CONSOLE: the sign-in shows its link and asks for its code there
    }
    c.spawn().map(|_| ()).map_err(|e| format!("cannot start the sign-in: {e}"))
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
    /// W15 (A22): the transcript's tail is still being finished in the background (pn://call-finished follows)
    finishing: bool,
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
    /// W15 (B10): the panel's two lines (disabled items): the call, this month's spend
    status: MenuItem<tauri::Wry>,
    spend: MenuItem<tauri::Wry>,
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

/// The current project's calls: its folder's, those waiting in the temporary workspace and, for a project kept on the
/// Pacenote server alone, those whose files left this PC after a verified upload (G8, M2), newest first.
fn project_calls(app: &AppHandle) -> Result<Vec<calls::CallRow>, String> {
    let root = project_dir(app)?;
    let mut rows = calls::rows_in(&root.join("live"));
    let mut server = vec![];
    if let Ok(data) = line::data_dir(&line::current(), line::appdata()) {
        if let Some(slug) = sheet::current_slug(&data) {
            if let Some(f) = m2::folder_of(&data, &slug) {
                rows.extend(calls::rows_in(&f.join("live")));
            }
            server = m2::removed_rows(&data, &slug);
        }
    }
    Ok(calls::merged(rows, server))
}

/// Recent calls for Home (read only, newest first).
#[tauri::command]
fn pn_calls_list(app: AppHandle) -> Result<Vec<calls::CallRow>, String> {
    let data = line::data_dir(&line::current(), line::appdata())?;
    Ok(calls::visible(project_calls(&app)?, &calls::hidden_ids(&data)))
}

/// G8 (M2): the page of an own call kept on the server alone brings its text back first (`m2_calls open`, purpose
/// `open`, into `<data>\workspace\.open`); `{ok, down}` as the core answers it, never a path or a token.
#[tauri::command]
async fn pn_m2_open(app: AppHandle, bundled: State<'_, Bundled>, id: String) -> Result<serde_json::Value, String> {
    let (core, data) = core_and_data(&bundled)?;
    let slug = sheet::current_slug(&data).ok_or("No project")?;
    let version = app.package_info().version.to_string();
    off_main(move || {
        let a = server::run(&core.python, &core.root, &data, &line::current(), &version, "livetips_m0.m2_calls", "open", &serde_json::json!({ "slug": slug, "id": id, "page": "own" }))?;
        if let Some(c) = m2::refusal(&a) {
            tips::log_window(&data, &format!("storage: open {}: {c}", if a["down"] == true || a["offline"] == true { "(down)" } else { "" }));
        }
        Ok(serde_json::json!({ "ok": a["ok"] == true, "down": a["down"] == true || a["offline"] == true, "error": a["error"] }))
    })
    .await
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
    let Some(path) = save_dialog(app.get_webview_window("main").as_ref(), &name, "md") else { return Ok(None) };
    std::fs::write(&path, text).map_err(|e| e.to_string())?;
    Ok(path.file_name().map(|n| n.to_string_lossy().into_owned()))
}

/// W15 (G2): Download of the two-factor recovery codes (the Mac's pacenote-recovery-codes.txt). The text comes from
/// the page, which got the codes in the core's answer; nothing is kept anywhere else.
#[tauri::command]
fn pn_recovery_codes_save(app: AppHandle, text: String) -> Result<Option<String>, String> {
    let Some(path) = save_dialog(app.get_webview_window("main").as_ref(), "pacenote-recovery-codes.txt", "txt") else { return Ok(None) };
    std::fs::write(&path, text).map_err(|e| e.to_string())?;
    Ok(path.file_name().map(|n| n.to_string_lossy().into_owned()))
}

/// The Windows Save dialog over `owner`, for a Markdown ("md"), Word ("docx"), PDF ("pdf") or text ("txt") file named
/// `name` at first.
#[cfg(windows)]
fn save_dialog(owner: Option<&tauri::WebviewWindow>, name: &str, kind: &str) -> Option<PathBuf> {
    use windows_sys::Win32::UI::Controls::Dialogs::{GetSaveFileNameW, OFN_NOCHANGEDIR, OFN_OVERWRITEPROMPT, OFN_PATHMUSTEXIST, OPENFILENAMEW};
    let mut file = vec![0u16; 1024];
    for (i, c) in name.encode_utf16().take(file.len() - 1).enumerate() {
        file[i] = c;
    }
    let (filter, ext) = if kind == "docx" {
        ("Word (*.docx)\0*.docx\0All files (*.*)\0*.*\0\0", "docx\0")
    } else if kind == "pdf" {
        ("PDF (*.pdf)\0*.pdf\0All files (*.*)\0*.*\0\0", "pdf\0")
    } else if kind == "zip" {
        ("Zip (*.zip)\0*.zip\0All files (*.*)\0*.*\0\0", "zip\0")
    } else if kind == "txt" {
        ("Text (*.txt)\0*.txt\0All files (*.*)\0*.*\0\0", "txt\0")
    } else {
        ("Markdown (*.md)\0*.md\0All files (*.*)\0*.*\0\0", "md\0")
    };
    let filter: Vec<u16> = filter.encode_utf16().collect();
    let ext: Vec<u16> = ext.encode_utf16().collect();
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
fn save_dialog(_owner: Option<&tauri::WebviewWindow>, _name: &str, _kind: &str) -> Option<PathBuf> {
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

/// W15 (E2): one list of the call page (decisions or risks) replaced by the PM's rows: the core appends a call picture
/// line (`livetips_m0.call_page_edit`) and answers with the lists as the page shows them now.
#[tauri::command]
async fn pn_call_lists_edit(app: AppHandle, bundled: State<'_, Bundled>, id: String, list: String, items: serde_json::Value) -> Result<serde_json::Value, String> {
    if list != "decisions" && list != "risks" && list != "agenda" {
        return Err("Unknown list".into());
    }
    let md = calls::for_change(&project_dir(&app)?, &id, true)?; // G8 (M2): an opened copy is read only
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || {
        let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.call_page_edit");
        c.arg("--md").arg(&md);
        let r = winact::run_text(c, &serde_json::json!({ "list": list, "items": items }).to_string());
        if list != "agenda" && r.is_ok() {
            pull::send_later(&app, &core, &data, &md, call_slug(&core, &data, &md)); // C10: the edit goes to the server too
        }
        r
    })
    .await
}

/// W15 (parity G6): the web console inside the app (the Mac's Console tab). A one-time link from the server
/// (`console_handoff`, the app's own sign-in, 60 s, one use) opens in its own window with no data kept on disk
/// (incognito); the console's own pages stay there, any other link opens in the browser. `next`: a console page.
#[tauri::command]
async fn pn_console_open(app: AppHandle, bundled: State<'_, Bundled>, next: Option<String>) -> Result<serde_json::Value, String> {
    let l = line::current();
    if l.console.is_empty() {
        return Err("This build has no console".into());
    }
    let (core, data) = core_and_data(&bundled)?;
    let version = app.package_info().version.to_string();
    let l2 = l.clone();
    let req = serde_json::json!({"op": "console_handoff", "next": next.unwrap_or_default()});
    let v = off_main(move || account::run(&core.python, &core.root, &data, &l2, &version, &req)).await?;
    let Some(url) = v.get("url").and_then(|u| u.as_str()).and_then(|u| u.parse::<tauri::Url>().ok()) else {
        return Ok(v); // signed_in false or console_error: the page says why
    };
    if let Some(w) = app.get_webview_window("console") {
        let _ = w.navigate(url);
        let _ = w.show();
        let _ = w.set_focus();
        return Ok(serde_json::json!({"ok": true, "opened": true}));
    }
    let console = l.console.clone();
    WebviewWindowBuilder::new(&app, "console", WebviewUrl::External(url))
        .title(format!("{} Console", l.product_name))
        .inner_size(1100.0, 760.0)
        .min_inner_size(640.0, 420.0)
        .incognito(true)
        .on_navigation(move |u| match account::console_nav(u.as_str(), &console) {
            account::ConsoleNav::Allow => true,
            account::ConsoleNav::Browser => {
                let _ = std::process::Command::new("explorer.exe").arg(u.as_str()).spawn();
                false
            }
            account::ConsoleNav::Ignore => false,
        })
        .build()
        .map_err(|e| e.to_string())?;
    Ok(serde_json::json!({"ok": true, "opened": true}))
}

/// W15 (C13): the call analysis of a saved call against a standard (`livetips_m0.call_analysis_run`, the Mac's
/// CallAnalysisJob): `view` reads `<stem>.analysis.json`, `run` makes one run on the key or Claude Code (one request,
/// one retry for a malformed answer, the month's cap on the key), with `preset` for "Analyse again with"; C13: `delete`
/// takes every run of the call (never under a run), `view` also says how the after-call switch resolves (`analysis.rs`).
#[tauri::command]
async fn pn_call_analysis(app: AppHandle, bundled: State<'_, Bundled>, id: String, op: String, preset: Option<String>) -> Result<serde_json::Value, String> {
    // C13: the page's view, run and delete; the run after a call (`auto`) only from the call loop
    if op == "auto" || !analysis::OPS.contains(&op.as_str()) {
        return Err("Unknown analysis action".into());
    }
    let md = calls::for_change(&project_dir(&app)?, &id, op == "run")?; // G8 (M2): an opened copy is read only
    let preset = analysis::preset(preset);
    let (core, data) = core_and_data(&bundled)?;
    let target = line::current().credential_target;
    let key = if analysis::asks(&op) { aijobs::key_or_code(&target)? } else { None };
    #[cfg(windows)]
    let user = if op == "view" { analysis::session_user(secret::get(&account::session_target(&target)).ok().flatten().as_deref()) } else { String::new() };
    #[cfg(not(windows))]
    let user = String::new();
    off_main(move || {
        let mut c = if analysis::asks(&op) {
            aijobs::command(&core.python, &core.root, &data, analysis::MODULE, key.as_deref(), "after", "call_analysis")
        } else {
            history::module_cmd(&core.python, &core.root, &data, analysis::MODULE)
        };
        c.args(analysis::args(&op, &md, &data.join("state"), &preset, &user));
        one_shot(c)
    })
    .await
}

/// W15 (D13): the series of a saved call (`livetips_m0.call_series`, the Mac's CallSeriesBook in
/// `<data>\call-series.json`): `view` with an optional search, or a change on the PM's click (add, take_out, rename),
/// always within this project's calls.
#[tauri::command]
async fn pn_series(app: AppHandle, bundled: State<'_, Bundled>, op: String, id: String, call: Option<String>, name: Option<String>, q: Option<String>) -> Result<serde_json::Value, String> {
    if !["view", "page", "add", "take_out", "rename"].contains(&op.as_str()) {
        return Err("Unknown series action".into());
    }
    let project = project_dir(&app)?;
    let md = calls::transcript(&project, &id)?;
    let file = md.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || {
        let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.call_series");
        c.arg(&op).arg("--root").arg(&project);
        if op == "page" {
            // PB-450: the page of the series (the Mac's DaySeries), read only
            c.args(["--file", &file]);
            return one_shot(c);
        }
        if op == "view" {
            c.args(["--file", &file, "--q", &q.unwrap_or_default().chars().take(80).collect::<String>()]);
            return one_shot(c);
        }
        let body = serde_json::json!({ "file": file, "call": call.unwrap_or_default(), "name": name.unwrap_or_default().chars().take(120).collect::<String>() });
        winact::run_text(c, &body.to_string())
    })
    .await
}

/// W15 (B14, E4): the commitments register of the project (`<project>\live\commitments.jsonl`) for Home's On you,
/// and a tick (done, reopen, drop, agree) through the core's fold (`livetips_m0.register_view`).
#[tauri::command]
async fn pn_register(app: AppHandle, bundled: State<'_, Bundled>, op: String, id: Option<String>) -> Result<serde_json::Value, String> {
    if !["list", "done", "reopen", "drop", "agree"].contains(&op.as_str()) {
        return Err("Unknown register action".into());
    }
    let id: String = id.unwrap_or_default().chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-' || *c == '_').take(80).collect();
    if op != "list" && id.is_empty() {
        return Err("Which item?".into());
    }
    let folder = project_dir(&app)?.join("live");
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || {
        let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.register_view");
        c.arg(&op).arg("--folder").arg(&folder);
        if op != "list" {
            c.args(["--id", &id]);
        }
        one_shot(c)
    })
    .await
}

/// W15 (D1): the Start call setup of the last call with this title (type, audience, interview role), or null.
#[tauri::command]
fn pn_call_setup(app: AppHandle, title: String) -> Result<Option<serde_json::Value>, String> {
    let data = line::data_dir(&line::current(), line::appdata())?;
    let project = project_dir(&app)?;
    let name = project.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    Ok(callkind::setup_of(&data, &name, &title))
}

/// W10: the calls whose transcript or notes have the words, best first (the core's word match, nothing sent).
#[tauri::command]
async fn pn_calls_search(app: AppHandle, bundled: State<'_, Bundled>, q: String) -> Result<serde_json::Value, String> {
    let Some(q) = history::query(&q) else { return Ok(serde_json::json!({ "ok": true, "hits": [] })) };
    let project = project_dir(&app)?;
    let (core, data) = core_and_data(&bundled)?;
    let also: Vec<PathBuf> = sheet::current_slug(&data).and_then(|s| m2::folder_of(&data, &s)).into_iter().collect();
    off_main(move || one_shot(history::search_cmd(&core.python, &core.root, &data, &project, &q, &also))).await
}

/// W10: a follow-up email draft of the call (livetips_m0.followup, Claude with the line's key). Nothing is sent.
/// W15 (C5): `--learn`: the PM's recurring corrections go into the draft, the instruction and the hand edits since
/// `written` (the draft as the AI last wrote it) go to edits.jsonl; `op` "edits" only logs the hand edits (Copy, mail).
#[tauri::command]
async fn pn_call_followup(
    app: AppHandle,
    bundled: State<'_, Bundled>,
    id: String,
    draft: Option<serde_json::Value>,
    instruction: Option<String>,
    written: Option<serde_json::Value>,
    op: Option<String>,
) -> Result<serde_json::Value, String> {
    // G8 (M2): the draft of an opened copy works (the Mac's followup.wiped), its hand edits are a change
    let md = calls::for_change(&project_dir(&app)?, &id, op.as_deref() == Some("edits"))?;
    let edits_only = op.as_deref() == Some("edits");
    // W15: the key, or Claude Code on the person's account without one (as the notes do); the edits ask no AI
    let key = if edits_only { None } else { aijobs::key_or_code(&line::current().credential_target)? };
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || {
        let mut c = aijobs::command(&core.python, &core.root, &data, "livetips_m0.followup", key.as_deref(), "after", "followup");
        c.arg("--md").arg(&md).args(["--lang", "auto", "--model", "claude-sonnet-5-5", "--learn"]);
        // W15 (C5): Revise by instruction: the current draft and the instruction in plain words
        let ins: String = instruction.unwrap_or_default().trim().chars().take(400).collect();
        let state = data.join("state");
        let _ = std::fs::create_dir_all(&state);
        let (tmp, wtmp) = (state.join("followup-draft.json"), state.join("followup-written.json"));
        let mut files = vec![];
        if let Some(d) = draft {
            std::fs::write(&tmp, d.to_string()).map_err(|e| e.to_string())?;
            c.arg("--draft").arg(&tmp);
            files.push(tmp.clone());
            if !ins.is_empty() && !edits_only {
                c.args(["--instruction", &ins]);
            }
        }
        if let Some(w) = written {
            std::fs::write(&wtmp, w.to_string()).map_err(|e| e.to_string())?;
            c.arg("--written").arg(&wtmp);
            files.push(wtmp.clone());
        }
        if edits_only {
            c.arg("--edits-only");
        }
        let r = one_shot(c);
        for f in files {
            let _ = std::fs::remove_file(f);
        }
        r
    })
    .await
}

/// W15 (C11): Delete call on this computer. "select" lists what goes, "delete" moves it to the Recycle Bin and takes
/// the call's items out of its register (`livetips_m0.call_files`); never while a call runs.
#[tauri::command]
async fn pn_call_delete(app: AppHandle, bundled: State<'_, Bundled>, id: String, op: String) -> Result<serde_json::Value, String> {
    if !["select", "delete", "copy_delete", "notion_plan", "notion", "notion_extras", "hubspot_plan", "hubspot", "hubspot_extras"].contains(&op.as_str()) {
        return Err("Unknown step".into());
    }
    if (op == "delete" || !op.ends_with("_plan") && op != "select") && app.state::<Call>().0.lock().map(|g| g.is_some()).unwrap_or(true) {
        return Err("A call is running: delete it after the call".into());
    }
    let md = calls::local_transcript(&project_dir(&app)?, &id)?; // G8 (M2): never a workspace copy
    let (core, data) = core_and_data(&bundled)?;
    let version = app.package_info().version.to_string();
    off_main(move || match op.as_str() {
        // G8 (M3): the call's objects on the server, its entries in the copy and its files, under the copy's lock
        "copy_delete" => {
            let slug = sheet::current_slug(&data).ok_or("No project")?;
            sx3::run(&core.python, &core.root, &data, &line::current(), &version, "delete_call", &slug,
                &serde_json::json!({ "file": md.to_string_lossy() }), |_| {})
        }
        // W15 (C11): the Notion step, before the files (its record goes to the Recycle Bin with them)
        "notion_plan" => one_shot(notion::delete_cmd(&core.python, &core.root, &data, "plan", &md)),
        "notion" => one_shot(notion::delete_now(&core.python, &core.root, &data, "delete", &md)),
        // W15 (C11, PB-6 4.4 HubSpot): the Call and the notes and tasks made from the call, before Notion's
        "hubspot_plan" => hubspot::delete_step(&core, &data, "plan", &md),
        "hubspot" => hubspot::delete_step(&core, &data, "call", &md),
        "hubspot_extras" => hubspot::delete_step(&core, &data, "extras", &md),
        // W15 (C11, PB-6 4.4 Extras): the decision and risk pages made from the call, before the call's page
        "notion_extras" => one_shot(notion::delete_now(&core.python, &core.root, &data, "extras", &md)),
        _ => {
            let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.call_files");
            c.arg(&op).arg("--file").arg(&md);
            one_shot(c)
        }
    })
    .await
}

/// G8 (M2): the project of a call's file: a call in a workspace folder belongs to its own project, not the current one.
fn call_slug(core: &sidecar::Core, data: &std::path::Path, md: &std::path::Path) -> Option<String> {
    m2::slug_of(&core.python, &core.root, data, md).or_else(|| sheet::current_slug(data))
}

/// W15 (C10): the call page's server line and its steps (status, sync, skip, allow, remove) through the core's
/// `livetips_m0.call_sync` (`sync.rs`); the call's project is its own (`call_slug`).
#[tauri::command]
async fn pn_call_sync(app: AppHandle, bundled: State<'_, Bundled>, id: String, op: String) -> Result<serde_json::Value, String> {
    if !sync::OPS.contains(&op.as_str()) {
        return Err("Unknown step".into());
    }
    let md = calls::for_change(&project_dir(&app)?, &id, op != "status")?; // G8 (M2): an opened copy is read only
    let (core, data) = core_and_data(&bundled)?;
    let version = app.package_info().version.to_string();
    off_main(move || {
        let slug = call_slug(&core, &data, &md);
        let v = sync::run(&core.python, &core.root, &data, &line::current(), &version, &op, &md, slug.as_deref(), None)?;
        pull::tell(&app, &v, &md);
        Ok(v)
    })
    .await
}

/// E7, G4, G5, H20: one step of a core module against the Pacenote server (`server.rs` lists the modules and steps);
/// the saved session goes to the core only, the turned-over one is saved again.
#[tauri::command]
async fn pn_server(app: AppHandle, bundled: State<'_, Bundled>, module: String, op: String, args: Option<serde_json::Value>) -> Result<serde_json::Value, String> {
    if !server::allowed(&module, &op) {
        return Err("Unknown step".into());
    }
    let (core, data) = core_and_data(&bundled)?;
    let version = app.package_info().version.to_string();
    let mut args = args.unwrap_or_default();
    // G4: the call page's "Update the project state?" names no project: the current one is meant
    if module == "livetips_m0.org_projects" && args.get("slug").is_none() && args.get("root").is_none() {
        if let (Some(o), Some(s)) = (args.as_object_mut(), sheet::current_slug(&data)) {
            o.insert("slug".into(), serde_json::json!(s));
        }
    }
    off_main(move || {
        let out = server::run(&core.python, &core.root, &data, &line::current(), &version, &module, &op, &args);
        // G5: a change in Settings applies at once, not at the next 5-minute sync
        if module == server::CALENDAR && op == "set" && out.as_ref().map(|o| o["ok"] == true).unwrap_or(false) {
            let _ = server::calendar_sync(&core.python, &core.root, &data, &line::current(), &version, "sync");
        }
        out
    })
    .await
}

/// G8, G9: one storage op of a project (plan, move, switch, the graph, the backfill, Export); progress goes to the
/// window as `pn://sx3` events.
#[tauri::command]
async fn pn_sx3(app: AppHandle, bundled: State<'_, Bundled>, op: String, slug: String, args: Option<serde_json::Value>) -> Result<serde_json::Value, String> {
    if !sx3::OPS.contains(&op.as_str()) {
        return Err("Unknown step".into());
    }
    let (core, data) = core_and_data(&bundled)?;
    let version = app.package_info().version.to_string();
    let mut args = args.unwrap_or_default();
    if op == "export" {
        // the zip goes where the PM chooses (never a path the page names)
        let name = format!("{}-pacenote-export.zip", slug.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-').collect::<String>());
        let Some(dest) = save_dialog(app.get_webview_window("main").as_ref(), &name, "zip") else { return Ok(serde_json::json!({ "ok": false, "cancelled": true })) };
        args = serde_json::json!({ "dest": dest.to_string_lossy() });
    }
    off_main(move || {
        let s = slug.clone();
        sx3::run(&core.python, &core.root, &data, &line::current(), &version, &op, &slug, &args,
            |ev| { let _ = app.emit("pn://sx3", serde_json::json!({ "slug": s, "event": ev })); })
    })
    .await
}

/// E7: a colleague's recording or transcript in Google Drive (TeamCalls.driveURL: only Drive and Docs links open).
#[tauri::command]
fn pn_open_drive(url: String) -> Result<(), String> {
    if !server::drive_url(&url) {
        return Err("refused to open a link outside Google Drive".into());
    }
    gcal::open_url(&url)
}

/// G5: Join on the Team calendar (only Meet, Zoom and Teams https links).
#[tauri::command]
fn pn_open_call_link(url: String) -> Result<(), String> {
    if !server::call_link(&url) {
        return Err("refused to open a link that is not a call link".into());
    }
    gcal::open_url(&url)
}

/// B16: Settings > Project memory: status, Update now (tick index_now), on or off, Delete; the core decides the rest.
#[tauri::command]
async fn pn_memory(app: AppHandle, bundled: State<'_, Bundled>, op: String, args: Option<serde_json::Value>) -> Result<serde_json::Value, String> {
    let ops = ["status", "tick", "flag", "pause", "delete", "hide", "hidden", "preview", "choices", "remember", "index", "index_status"];
    if !ops.contains(&op.as_str()) {
        return Err("Unknown step".into());
    }
    let (core, data) = core_and_data(&bundled)?;
    let key = secret::get(&secret::target(&line::current().credential_target)).ok().flatten();
    let mut args = args.unwrap_or_default();
    let root = project_dir(&app)?;
    if op == "hide" {
        // the call page names its call by id; the core keeps the transcript's path (the Mac's history record)
        let id = args.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string();
        args["file"] = serde_json::json!(calls::transcript(&root, &id)?.display().to_string());
    }
    off_main(move || {
        // C6: the project index behind Ask (Reindex tries at once) and whether it is there
        if op == "index" {
            return evidence::index(&core.python, &core.root, &data, &root, true);
        }
        if op == "index_status" {
            let req = evidence::index_request(&core.python, &data, &root, false);
            return gcal::run_core(evidence::index_cmd(&core.python, &core.root, &data, "status"), &req, |_| {});
        }
        if op == "tick" {
            return evidence::tick(&core.python, &core.root, &data, args, key).ok_or_else(|| "busy".to_string());
        }
        evidence::run(&core.python, &core.root, &data, &op, &args, key.as_deref(), |_| {})
    })
    .await
}

/// W15 (C10): a project's "Sync to Pacenote server" (`serverSync` in projects.json, off by default); `on` None reads it.
#[tauri::command]
async fn pn_project_sync(bundled: State<'_, Bundled>, slug: String, on: Option<bool>) -> Result<serde_json::Value, String> {
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || sync::project_switch(&core.python, &core.root, &data, &slug, on)).await
}

/// W15 (D14): Change project of a call. The core moves its files, its register items and takes it out of its series
/// (`livetips_m0.call_move`), the project named by its slug in projects.json; never while a call runs.
#[tauri::command]
async fn pn_call_move(app: AppHandle, bundled: State<'_, Bundled>, id: String, slug: String, title: Option<String>) -> Result<serde_json::Value, String> {
    if app.state::<Call>().0.lock().map(|g| g.is_some()).unwrap_or(true) {
        return Err("A call is running: move it after the call".into());
    }
    let md = calls::local_transcript(&project_dir(&app)?, &id)?; // G8 (M2): never a workspace copy
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || {
        let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.call_move");
        c.args(["move", "--file"]).arg(&md).args(["--slug", &slug, "--support"]).arg(&data);
        if let Some(t) = title.filter(|t| !t.trim().is_empty()) {
            c.args(["--title", &t]);
        }
        one_shot(c)
    })
    .await
}

/// W15 (C3): Export of a call: "draft" builds the Markdown from the notes (the sections chosen, the transcript when
/// asked), "save" writes the edited text as Word or Markdown in Documents\<product>\Exports and shows it in Explorer.
#[tauri::command]
async fn pn_call_export(
    app: AppHandle,
    bundled: State<'_, Bundled>,
    id: String,
    op: String,
    sections: Option<Vec<String>>,
    transcript: Option<bool>,
    format: Option<String>,
    text: Option<String>,
    title: Option<String>,
) -> Result<serde_json::Value, String> {
    let md = calls::transcript(&project_dir(&app)?, &id)?;
    let (core, data) = core_and_data(&bundled)?;
    let label = if ui_lang() == "uk" { "\u{0422}\u{0440}\u{0430}\u{043d}\u{0441}\u{043a}\u{0440}\u{0438}\u{043f}\u{0442}" } else { "Transcript" };
    match op.as_str() {
        "draft" => off_main(move || {
            let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.doc_export");
            c.args(["draft", "--file"]).arg(&md).args(["--transcript-label", label]);
            if let Some(s) = sections {
                c.args(["--sections", &s.join("\u{1f}")]);
            }
            if transcript.unwrap_or(false) {
                c.arg("--transcript");
            }
            one_shot(c)
        })
        .await,
        "save" => {
            let fmt = format.unwrap_or_else(|| "docx".into());
            if fmt != "docx" && fmt != "md" {
                return Err("Unknown format".into());
            }
            let body = text.unwrap_or_default();
            let title = title.unwrap_or_else(|| "Call".into());
            // C3: where it goes, as the Mac's NSSavePanel asks; Cancel writes nothing
            let name = format!("{}.{fmt}", export_name(&title));
            let Some(path) = save_dialog(app.get_webview_window("main").as_ref(), &name, &fmt) else {
                return Ok(serde_json::json!({"ok": true, "cancelled": true}));
            };
            off_main(move || {
                let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.doc_export");
                c.args(["save", "--format", &fmt, "--title", &title]).arg("--path").arg(&path);
                winact::run_text(c, &body)
            })
            .await
        }
        _ => Err("Unknown step".into()),
    }
}

/// A file name from the call's title: no characters Windows refuses, at most 80, "Call" when nothing is left.
fn export_name(title: &str) -> String {
    let s: String = title.chars().map(|c| if "<>:\"/\\|?*".contains(c) || c.is_control() { ' ' } else { c }).collect();
    let s = s.split_whitespace().collect::<Vec<_>>().join(" ");
    let s: String = s.trim_matches('.').chars().take(80).collect();
    if s.trim().is_empty() { "Call".into() } else { s.trim().to_string() }
}

/// W15 (A14): the call page's speakers (`view`) and one change of them (`edit` with a step): the core's
/// `livetips_m0.call_speakers` checks the step and plans it (a name another speaker has is a merge), the recorder's
/// `fromfile.py edit` applies it (speakers.json, named.md, the voices library); the page gets the new view. Never while
/// a call runs.
#[tauri::command]
async fn pn_call_speakers(app: AppHandle, bundled: State<'_, Bundled>, id: String, op: String, step: Option<serde_json::Value>) -> Result<serde_json::Value, String> {
    if op != "view" && op != "edit" {
        return Err("Unknown step".into());
    }
    let flags = if op == "edit" { speakers::step_args(step.as_ref().ok_or("Unknown step")?)? } else { vec![] };
    if op == "edit" && app.state::<Call>().0.lock().map(|g| g.is_some()).unwrap_or(true) {
        return Err("A call is running: change the speakers after the call".into());
    }
    let md = calls::for_change(&project_dir(&app)?, &id, op == "edit")?; // G8 (M2): an opened copy is read only
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || {
        let cfg: serde_json::Value = std::fs::read(data.join("config.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
        let me = cfg.get("me_label").and_then(|v| v.as_str()).unwrap_or("Me").to_string();
        let view = |core: &sidecar::Core| {
            let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.call_speakers");
            c.arg("view").arg("--md").arg(&md).args(["--me", &me]);
            one_shot(c)
        };
        if op == "view" {
            return view(&core);
        }
        let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.call_speakers");
        c.arg("plan").arg("--md").arg(&md).args(&flags);
        let plan = one_shot(c)?;
        if plan["ok"] != serde_json::json!(true) {
            return Ok(plan);
        }
        let args: Vec<String> = plan["args"].as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default();
        let python = setup::venv_python(&data);
        let done = one_shot(speakers::edit_cmd(&python, &data, &md, &args)?)?;
        if done["ok"] != serde_json::json!(true) {
            return Ok(serde_json::json!({"ok": false, "error": done["error"].as_str().unwrap_or("edit")}));
        }
        let mut v = view(&core)?;
        v["voicesLearned"] = done["voices"].clone();
        Ok(v)
    })
    .await
}

/// W15 (C4): the quality judge's turn: the first waiting call, unless one runs or a call is on (CallEngine.pumpJudge).
/// It runs in the background with its output in logs/judge.log and calls the next one when it ends.
fn judge_pump(app: AppHandle) {
    std::thread::spawn(move || {
        let call_on = app.state::<Call>().0.lock().map(|g| g.is_some()).unwrap_or(true);
        let Some(job) = judge::QUEUE.lock().ok().and_then(|mut q| q.next(call_on)) else { return };
        let Ok((core, data)) = core_and_data(&app.state::<Bundled>()) else { return };
        let st = settings::read(&data);
        let key = secret::get(&secret::target(&line::current().credential_target)).ok().flatten().filter(|k| !k.is_empty());
        let route = tips::ai_route(key.as_deref());
        let available = key.is_some() || tips::find_claude_cli(std::env::var_os("PATH")).is_some();
        let why = judge::job_why(judge::app_why(judge::share_quality(&st), judge::analytics_on(&st), route, available), &job);
        let cfg: serde_json::Value = std::fs::read(data.join("config.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
        let me = cfg.get("me_label").and_then(|v| v.as_str()).unwrap_or("Me").to_string();
        let mut a = judge::args(&job, &why, &me, &data.join("state"));
        if settings::flag(&st, "qualityEveryCall", false) {
            a.push("--owner".into()); // PB-257: every own call of 5 minutes or more
        }
        let mut c = judge::command(&core.python, &core.root, &data, &a, key.as_deref(), why.is_empty(), &judge::call_tag(&job.file));
        let _ = std::fs::create_dir_all(data.join("logs"));
        if let Ok(f) = std::fs::OpenOptions::new().create(true).append(true).open(data.join("logs").join("judge.log")) {
            if let Ok(f2) = f.try_clone() {
                c.stdout(f).stderr(f2);
            }
        }
        let status = match c.spawn() {
            Ok(mut child) => {
                let _ = job::adopt(&child);
                if let Ok(mut q) = judge::QUEUE.lock() {
                    q.running = Some((job.clone(), child.id()));
                }
                child.wait().ok().and_then(|s| s.code())
            }
            Err(e) => {
                tips::log_window(&data, &format!("judge: not started ({e})"));
                if let Ok(mut q) = judge::QUEUE.lock() {
                    q.running = None;
                }
                return;
            }
        };
        let mark = judge::QUEUE.lock().ok().and_then(|mut q| q.finished(&job, status));
        if let Some(w) = mark {
            // a Privacy switch went off: the run's scores are marked not to be sent (quality_judge --mark)
            let mut m = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.quality_judge");
            m.args(["--md", &job.file, "--mark", &w]);
            let _ = one_shot(m);
        }
        // G8 (M2): a call kept on the server alone waited on this PC for the verdict (workspace_m2.judge_pending): the
        // rating is uploaded now, and only then may the call leave
        if m2::in_workspace(&data, std::path::Path::new(&job.file)) {
            if let Some(slug) = m2::slug_of(&core.python, &core.root, &data, std::path::Path::new(&job.file)) {
                let v = app.package_info().version.to_string();
                let a = sx3::run(&core.python, &core.root, &data, &line::current(), &v, "after_call", &slug, &serde_json::json!({}), |_| {});
                if m2::again(&a) {
                    m2::keep_uploading(core.python.clone(), core.root.clone(), data.clone(), v, slug, |_| {});
                }
            }
        }
        judge_pump(app);
    });
}

/// W15 (C4): a call ended: it joins the judge's queue, whose turn comes 60 s later (the notes go first).
fn judge_after_call(app: &AppHandle, file: &str, minutes: u64, req: &serde_json::Value) {
    let ended = judge::now_iso();
    let p = judge::Pending { file: file.to_string(), ended, facts: judge::facts(minutes, req), stops: 0, why: String::new() };
    if let Ok(mut q) = judge::QUEUE.lock() {
        q.add(p);
    }
    let app = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_secs(judge::DELAY_AFTER_CALL_S));
        judge_pump(app);
    });
}

/// W15 (C4): at start, the calls a quit left without a final quality state go back to the queue with their real end
/// (`quality_judge --leftover`, the current project's live folder); the judge closes the old ones as expired.
fn judge_leftovers(app: AppHandle) {
    std::thread::spawn(move || {
        let Ok((core, data)) = core_and_data(&app.state::<Bundled>()) else { return };
        let Ok(root) = project_dir(&app) else { return };
        let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.quality_judge");
        c.arg("--leftover").arg(root.join("live"));
        c.args(m2::live_folders(&data)); // G8 (M2): the calls of the temporary workspace too
        c.arg("--state-dir").arg(data.join("state"));
        let Ok(child) = c.spawn() else { return };
        let _ = job::adopt(&child);
        let Ok(o) = child.wait_with_output() else { return };
        let rows: serde_json::Value = String::from_utf8_lossy(&o.stdout).lines().rev().find_map(|l| serde_json::from_str(l.trim()).ok()).unwrap_or_default();
        let found = judge::leftovers(&rows);
        if found.is_empty() {
            return;
        }
        tips::log_window(&data, &format!("judge: {} calls from before go back to the queue", found.len()));
        if let Ok(mut q) = judge::QUEUE.lock() {
            for p in found {
                q.add(p);
            }
        }
        std::thread::sleep(std::time::Duration::from_secs(judge::DELAY_AFTER_CALL_S));
        judge_pump(app);
    });
}

/// PB-257 (CallEngine.scheduleNightJudge): on the owner's PC (`qualityEveryCall` in settings.json) the calls a day or
/// week cap sent to the night are read again from 01:05 local time (`quality_judge --leftover` lists them only inside
/// the night window, or when too old to close them as expired) and judged one by one while no call is on. A check a
/// minute against the wall clock, so a PC asleep at 01:05 does it on a wake before 06:00.
fn night_judge_loop(app: AppHandle) {
    let mut last: Option<String> = None;
    loop {
        std::thread::sleep(std::time::Duration::from_secs(60));
        let Ok((_, data)) = core_and_data(&app.state::<Bundled>()) else { continue };
        if !settings::flag(&settings::read(&data), "qualityEveryCall", false) {
            continue;
        }
        if let Some(night) = judge::night_due(&chrono_now(), last.as_deref()) {
            tips::log_window(&data, &format!("judge: the night pass of {night}"));
            last = Some(night);
            judge_leftovers(app.clone());
        }
    }
}

/// W15 (H14): the page's marks for the stall watch: the screen it shows, an action that ended (a command and its
/// milliseconds), or a long task of the webview's own main thread (written as a stall line at once).
/// W15 (H14): each command's own time on the main thread, for the stall line's last action. The page cannot time its
/// commands: Tauri 2 makes `__TAURI_INTERNALS__.invoke` read-only.
fn timed_commands<F>(handler: F) -> impl Fn(tauri::ipc::Invoke<tauri::Wry>) -> bool + Send + Sync + 'static
where
    F: Fn(tauri::ipc::Invoke<tauri::Wry>) -> bool + Send + Sync + 'static,
{
    move |invoke| {
        let cmd = invoke.message.command().to_string();
        // PB-445: signed out, only the sign-in screen's commands run; every other one answers signed out
        let d = gate(invoke.message.webview_ref().app_handle());
        if d != signin::Decision::Open {
            let op = match invoke.message.payload() {
                tauri::ipc::InvokeBody::Json(v) => signin::op_of(v).map(String::from),
                _ => None,
            };
            if !signin::allowed(&cmd, op.as_deref(), d) {
                invoke.resolver.reject(signin::SIGNED_OUT);
                return true;
            }
        }
        let t0 = std::time::Instant::now();
        let r = handler(invoke);
        stall::dispatched(&cmd, t0.elapsed());
        r
    }
}

#[tauri::command]
async fn pn_ui_mark(screen: Option<String>, action: Option<String>, ms: Option<u64>, stall: Option<u64>, switch: Option<u64>, cached: Option<bool>) -> Result<(), String> {
    stall::mark(screen.as_deref(), action.as_deref().zip(ms));
    if let Some(ms) = switch.filter(|ms| *ms < 600_000) {
        // H14 (PB-164): the call page's switch time, for tools/stall_report.py --switches
        let data = line::data_dir(&line::current(), line::appdata())?;
        stall::write(&data, &stall::switch_line(ms, cached.unwrap_or(false)));
    }
    if let Some(ms) = stall.filter(|ms| *ms > stall::BUDGET_MS && *ms < 600_000) {
        let data = line::data_dir(&line::current(), line::appdata())?;
        stall::write(&data, &stall::stall_line(ms));
    }
    Ok(())
}

/// W15 (A14): the speakers were changed after the notes were written (`<stem>.speakers.json` edited_at newer than the
/// notes): the call page offers Rewrite notes.
#[tauri::command]
fn pn_notes_stale(app: AppHandle, id: String) -> Result<bool, String> {
    let md = calls::transcript(&project_dir(&app)?, &id)?;
    Ok(notes_stale(&md))
}

fn notes_stale(md: &std::path::Path) -> bool {
    let Some(notes) = tips::find_notes(md) else { return false };
    let Some(sp) = speakers::candidates(md).into_iter().find(|p| p.exists()) else { return false };
    let edited = std::fs::read_to_string(&sp).ok().and_then(|t| serde_json::from_str::<serde_json::Value>(&t).ok()).and_then(|v| v["edited_at"].as_f64());
    let written = std::fs::metadata(&notes).and_then(|m| m.modified()).ok().and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map(|d| d.as_secs_f64());
    matches!((edited, written), (Some(e), Some(n)) if e > n + 1.0)
}

/// W15 (A14): Rewrite notes; the end comes as `pn://call-notes`, like the notes after a call.
#[tauri::command]
fn pn_notes_rewrite(app: AppHandle, bundled: State<'_, Bundled>, id: String) -> Result<(), String> {
    let md = calls::for_change(&project_dir(&app)?, &id, true)?; // G8 (M2): an opened copy is read only
    if calls::notes_read_only(&md) {
        return Err(calls::READ_ONLY_NOTES.into()); // G8 (M3): the copy's notes, before any AI request
    }
    let (core, data) = core_and_data(&bundled)?;
    let ident = line::current().credential_target;
    aijobs::key_or_code(&ident)?;
    std::thread::spawn(move || {
        if write_notes_as(&app, &core.python, &core.root, &data, &ident, md.clone(), true) {
            pull::send_later(&app, &core, &data, &md, call_slug(&core, &data, &md));
        }
    });
    Ok(())
}

/// Owed notes (QA live, 0.36.1; the Mac's CallPage makeMeetingNotes): Make meeting notes for a call without notes
/// whose files are here; the end comes as `pn://call-notes`. Then the call's server copy, and for a project on the
/// server alone the pass that uploads the notes and lets the call leave.
#[tauri::command]
fn pn_notes_make(app: AppHandle, bundled: State<'_, Bundled>, id: String) -> Result<(), String> {
    let md = calls::for_change(&project_dir(&app)?, &id, true)?; // G8 (M2): an opened copy is read only
    if calls::notes_read_only(&md) {
        return Err(calls::READ_ONLY_NOTES.into());
    }
    let (core, data) = core_and_data(&bundled)?;
    let ident = line::current().credential_target;
    aijobs::key_or_code(&ident)?;
    let version = app.package_info().version.to_string();
    std::thread::spawn(move || {
        if write_notes(&app, &core.python, &core.root, &data, &ident, md.clone()) {
            after_owed(&app, &core, &data, &md, &version);
        }
    });
    Ok(())
}

/// Owed notes: `status` for the call page (owed, tries, last error, and `waits`: a call of a project on the server
/// alone that stays on this PC for them), `declined`: Send without notes (the mark goes and the call may leave).
#[tauri::command]
async fn pn_notes_owed(app: AppHandle, bundled: State<'_, Bundled>, id: String, op: String) -> Result<serde_json::Value, String> {
    if op != "status" && op != "declined" {
        return Err("Unknown step".into());
    }
    let md = calls::transcript(&project_dir(&app)?, &id)?;
    let (core, data) = core_and_data(&bundled)?;
    let version = app.package_info().version.to_string();
    off_main(move || {
        if op == "declined" {
            let v = notesowed::run(&core.python, &core.root, &data, "clear", Some(&md), &[("why", "declined")])?;
            after_owed(&app, &core, &data, &md, &version);
            return Ok(v);
        }
        let mut v = notesowed::run(&core.python, &core.root, &data, "status", Some(&md), &[])?;
        v["waits"] = serde_json::json!(m2::in_workspace(&data, &md) && v["owed"] == true);
        Ok(v)
    })
    .await
}

/// After owed notes were written or declined: the call's server copy, and for a workspace call its project's pass.
fn after_owed(app: &AppHandle, core: &sidecar::Core, data: &std::path::Path, md: &std::path::Path, version: &str) {
    pull::send_later(app, core, data, md, call_slug(core, data, md));
    if m2::in_workspace(data, md) {
        if let Some(slug) = m2::slug_of(&core.python, &core.root, data, md) {
            m2::keep_uploading(core.python.clone(), core.root.clone(), data.to_path_buf(), version.to_string(), slug, |_| {});
        }
    }
}

/// W10: opens a new email in the default mail app with the draft (a mailto link the shell builds). Returns whether
/// the body fits in the link; when not, the window has copied it and says to paste it.
#[tauri::command]
fn pn_open_mail(subject: String, body: String) -> Result<bool, String> {
    let (url, with_body) = history::mailto(&subject, &body);
    std::process::Command::new("explorer.exe").arg(url).spawn().map_err(|e| format!("mail: {e}"))?;
    Ok(with_body)
}

/// W15 (H3): the settings (the core's app_settings) and whether Pacenote starts at sign-in (the Run key).
#[tauri::command]
async fn pn_settings_get(bundled: State<'_, Bundled>) -> Result<serde_json::Value, String> {
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || {
        let v = settings::run(&core.python, &core.root, &data, "get", None)?;
        Ok(settings::view(v["settings"].clone(), settings::autostart_on(&line::current().product_name)))
    })
    .await
}

/// W15 (H3): saves a change. Start at login writes or removes the Run key. The call's shortcuts are not here: they
/// live in `state/shortcuts.json` (pn_shortcut_set, Settings > Call shortcuts).
#[tauri::command]
async fn pn_settings_set(app: AppHandle, bundled: State<'_, Bundled>, mut patch: serde_json::Value) -> Result<serde_json::Value, String> {
    let (core, data) = core_and_data(&bundled)?;
    if let Some(o) = patch.as_object_mut() {
        o.remove("hotkeys");
    }
    let data2 = data.clone();
    let mut v = off_main(move || settings::run(&core.python, &core.root, &data2, "set", Some(&patch)).map(|v| (v, patch)).map(|(mut v, p)| {
        v["patch"] = p;
        v
    }))
    .await?;
    let name = line::current().product_name;
    if let Some(on) = v["patch"].get("startAtLogin").and_then(|x| x.as_bool()) {
        let exe = std::env::current_exe().map_err(|e| e.to_string())?;
        settings::set_autostart(&name, &exe, on)?;
    }
    v["startAtLogin"] = serde_json::json!(settings::autostart_on(&name));
    // W15 (C4): Rate tips or Help improve Pacenote turned off stops a running judge at once (CallEngine.stopJudge)
    let off = |k: &str| v["patch"].get(k).and_then(|x| x.as_bool()) == Some(false);
    if off("shareQuality") {
        judge::stop(Some("off"));
    } else if off("shareUsage") || off("usageLog") {
        judge::stop(Some("analytics_off"));
    }
    // W15 (H13): a new style or mode applies at once in the tips window too, as on the Mac
    if v["patch"].get("appearance").is_some() || v["patch"].get("appearanceStyle").is_some() {
        let look = tips::look_in(&settings::read(&data), &line::current().default_style);
        app.state::<TipsPage>().push(&app, tips::look_js(&look));
    }
    Ok(v)
}

/// The end of a call for the core: first the Continue offer (`part`, only for a call that was saved), then call_end. In
/// between, the storage passes would see a call that is over and that nobody may continue, and could put the server's
/// older transcript back over a continued one. call_end runs whatever happens to the offer.
fn close_call(
    part: Option<&serde_json::Value>,
    offer: impl FnOnce(&serde_json::Value) -> Result<(), String>,
    call_end: impl FnOnce() -> Result<(), String>,
    log: impl Fn(&str),
) {
    if let Some(Err(e)) = part.map(offer) {
        log(&format!("continue: state not saved: {e}"));
    }
    if let Err(e) = call_end() {
        log(&format!("project memory: {e}"));
    }
}

/// W15 (A16, PB-130): one step of the core's `livetips_m0.resumable_call` (ended, offer, start).
fn resumable(python: &std::path::Path, root: &std::path::Path, data: &std::path::Path, args: &[&str], stdin: Option<&serde_json::Value>) -> Result<serde_json::Value, String> {
    let mut c = history::module_cmd(python, root, data, "livetips_m0.resumable_call");
    c.args(args).arg("--data").arg(data);
    winact::run_text(c, &stdin.map(|v| v.to_string()).unwrap_or_default())
}

/// The local time as the core reads it (ISO, seconds).
fn chrono_now() -> String {
    windows_time()
}

#[cfg(windows)]
fn windows_time() -> String {
    use windows_sys::Win32::System::SystemInformation::GetLocalTime;
    let mut t = unsafe { std::mem::zeroed::<windows_sys::Win32::Foundation::SYSTEMTIME>() };
    unsafe { GetLocalTime(&mut t) };
    format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond)
}

#[cfg(not(windows))]
fn windows_time() -> String {
    String::new()
}

/// W15 (A16): the Continue call button (Home, or the call page of `page`), or null.
#[tauri::command]
async fn pn_continue_offer(bundled: State<'_, Bundled>, page: Option<String>) -> Result<serde_json::Value, String> {
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || {
        let mut a = vec!["offer"];
        if let Some(p) = page.as_deref() {
            a.extend(["--page", p]);
        }
        resumable(&core.python, &core.root, &data, &a, None).map(|v| v.get("offer").cloned().unwrap_or(serde_json::Value::Null))
    })
    .await
}

/// W15 (A17): the Windows Open dialog for a recording; null when cancelled.
#[tauri::command]
async fn pn_transcribe_pick(app: AppHandle, title: String) -> Result<Option<String>, String> {
    let w = app.get_webview_window("main");
    let t = title.chars().filter(|c| !c.is_control()).take(60).collect::<String>();
    tauri::async_runtime::spawn_blocking(move || transcribe::open_dialog(w.as_ref(), &t).map(|p| p.display().to_string()))
        .await
        .map_err(|e| e.to_string())
}

/// W15 (A17): transcribes the recording `path`, or the `link`, into a call of the project folder; progress as `pn://transcribe`,
/// the result (done with the call's id, or error) as the answer. Never during a call, one job at a time.
#[tauri::command]
#[allow(clippy::too_many_arguments)]
async fn pn_transcribe_start(
    app: AppHandle,
    bundled: State<'_, Bundled>,
    call: State<'_, Call>,
    job: State<'_, transcribe::Job>,
    path: String,
    link: Option<String>,
    title: String,
    langs: Vec<String>,
    speakers: Option<u32>,
) -> Result<serde_json::Value, String> {
    let busy = call.0.lock().map(|mut g| g.as_mut().is_some_and(|c| matches!(c.try_wait(), Ok(None)))).unwrap_or(true);
    if busy {
        return Err("Wait for the call to end".into());
    }
    if job.0.lock().map(|g| g.is_some()).unwrap_or(true) {
        return Err("A recording is being transcribed".into());
    }
    let input = PathBuf::from(&path);
    let link = link.map(|l| l.trim().to_string()).filter(|l| !l.is_empty());
    match &link {
        Some(l) if !transcribe::link_ok(l) => return Err("Type a web address (http or https)".into()),
        None if !input.is_absolute() || !input.is_file() => return Err("The file is not there".into()),
        _ => {}
    }
    let langs = transcribe::langs_arg(&langs).unwrap_or_else(|| "uk+en".into());
    let project = project_dir(&app)?;
    let (core, data) = core_and_data(&bundled)?;
    if !data.join("src").join("transcriber.py").exists() {
        return Err("The recorder is not installed yet: update the speech engine".into());
    }
    let linkdl = match &link {
        Some(_) => {
            let root = bundled.0.clone().ok_or("This build carries no speech engine")?;
            let pin = setup::read_linkdl_pin(&root).ok_or("This build carries no Link downloader")?;
            Some((setup::linkdl_exe(&data, &pin), root.join(setup::LINKDL_PIN)))
        }
        None => None,
    };
    let slot = transcribe::Job(job.0.clone());
    let ui = ui_lang();
    let app2 = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let source = match (&link, &linkdl) {
            (Some(url), Some((exe, pin))) => transcribe::Source::Link { url, exe, pin },
            _ => transcribe::Source::File(&input),
        };
        let c = transcribe::command(&core.python, &core.root, &data, &project, &source, &title, &langs, speakers.unwrap_or(0), &ui);
        let last = transcribe::run(&slot, c, |v| {
            let _ = app2.emit("pn://transcribe", v);
        });
        transcribe::clean(&data);
        tips::log_window(&data, &format!("transcribe: {}", last["stage"].as_str().unwrap_or("?")));
        Ok(last)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// W15 (A17): Stop the running transcription.
#[tauri::command]
fn pn_transcribe_stop(job: State<'_, transcribe::Job>) -> bool {
    transcribe::stop(&job)
}

/// W15 (E3): the Statistics screen's numbers. The calls are the shell's own list (the ones Home shows); the core
/// (`livetips_m0.call_stats`) counts the period, the period before, the days, how the calls went and this month's AI.
#[tauri::command]
#[allow(clippy::too_many_arguments)]
async fn pn_stats(
    app: AppHandle,
    bundled: State<'_, Bundled>,
    period: String,
    from: Option<String>,
    to: Option<String>,
    day: Option<String>,
    sales: Option<bool>,
    scope: Option<String>,
) -> Result<serde_json::Value, String> {
    if !["week", "lastweek", "month", "30", "today", "custom"].contains(&period.as_str()) {
        return Err("Unknown period".into());
    }
    let is_day = |d: &Option<String>| d.as_deref().is_none_or(|d| d.len() == 10 && d.chars().all(|c| c.is_ascii_digit() || c == '-'));
    if !(is_day(&from) && is_day(&to) && is_day(&day)) {
        return Err("Unknown day".into());
    }
    // PB-450: the scope menu's choice, "p:<slug>" or "w:<workspace name>" (no control characters, a bounded length)
    let scope = scope.unwrap_or_default();
    if scope.chars().count() > 120 || scope.chars().any(|c| c.is_control()) || (!scope.is_empty() && !scope.starts_with("p:") && !scope.starts_with("w:")) {
        return Err("Unknown scope".into());
    }
    let project = project_dir(&app)?;
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || {
        let rows: Vec<serde_json::Value> = project_calls(&app)
            .unwrap_or_else(|_| calls::list(&project))
            .into_iter()
            .map(|r| serde_json::json!({"id": r.id, "date": r.date, "time": r.time, "title": r.title, "minutes": r.minutes}))
            .collect();
        let cfg: serde_json::Value = std::fs::read(data.join("config.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
        let me = cfg.get("me_label").and_then(|v| v.as_str()).unwrap_or("Me").to_string();
        let cap = settings::read(&data).pointer("/budget/monthlyHardUSD").and_then(|v| v.as_f64()).unwrap_or(100.0);
        let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.call_stats");
        c.args(["--period", &period, "--me", &me, "--cap", &cap.to_string()]).arg("--ledger").arg(data.join("state").join(tips::SPEND_FILE));
        for (flag, v) in [("--from", &from), ("--to", &to), ("--day", &day)] {
            if let Some(v) = v {
                c.args([flag, v]);
            }
        }
        if sales.unwrap_or(false) {
            c.arg("--sales");
        }
        if !scope.is_empty() {
            c.args(["--scope", &scope]);
        }
        if let Some(slug) = sheet::current_slug(&data) {
            c.args(["--project", &slug]);      // PB-450: a call whose title names no project is the window's own
        }
        winact::run_text(c, &serde_json::json!({"calls": rows, "root": project}).to_string())
    })
    .await
}

/// W15 (A8b, PB-255): Settings > Dictionary through the core (`livetips_m0.pm_dictionary`): get, save, accept, dismiss.
#[tauri::command]
async fn pn_dictionary(bundled: State<'_, Bundled>, op: String, body: Option<serde_json::Value>) -> Result<serde_json::Value, String> {
    if !["get", "save", "accept", "dismiss"].contains(&op.as_str()) {
        return Err("Unknown dictionary action".into());
    }
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || {
        let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.pm_dictionary");
        c.arg(&op);
        winact::run_text(c, &body.map(|b| b.to_string()).unwrap_or_default())
    })
    .await
}

/// PB-449 (parity E9, PB-373): the colours of projects through the core (`livetips_m0.day_plan colours`): "get" (every
/// project of the registry with its colour) or "set" (`key` "project:<slug>", `slot` a palette slot or null for
/// Automatic). The file is the Mac's `<data>/project-colours.json`.
#[tauri::command]
async fn pn_project_colours(bundled: State<'_, Bundled>, op: String, key: Option<String>, slot: Option<i64>) -> Result<serde_json::Value, String> {
    if op != "get" && op != "set" {
        return Err("Unknown colour action".into());
    }
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || {
        let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.day_plan");
        c.arg("colours");
        winact::run_text(c, &serde_json::json!({ "op": op, "key": key, "slot": slot }).to_string())
    })
    .await
}

/// PB-403 (parity E9): Home's day through the core (`livetips_m0.day_plan day`): "day" (the strip, the hours, every
/// call of the day with its lane, colour and standing, the call the screen opens on) or "join" (the PM joins one of
/// the calls at the same time, kept in the Mac's `<data>/day-choices.json`). The body holds the calendar's events and
/// the recorded calls as the page has them.
#[tauri::command]
async fn pn_day_plan(bundled: State<'_, Bundled>, op: String, body: serde_json::Value) -> Result<serde_json::Value, String> {
    let mut body = day_plan_body(&op, body)?;
    let (core, data) = core_and_data(&bundled)?;
    if op == "calls" {
        // PB-450: a call whose title names no project belongs to the window's own project (its colour)
        if let Some(slug) = sheet::current_slug(&data) {
            body["default_project"] = serde_json::json!(slug);
        }
    }
    off_main(move || {
        let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.day_plan");
        c.arg("day");
        winact::run_text(c, &body.to_string())
    })
    .await
}

/// The request of `pn_day_plan`: only "day", "join" and "calls" (PB-450), an object body, the op inside it.
fn day_plan_body(op: &str, body: serde_json::Value) -> Result<serde_json::Value, String> {
    if op != "day" && op != "join" && op != "calls" {
        return Err("Unknown day action".into());
    }
    let mut body = match body {
        serde_json::Value::Object(m) => serde_json::Value::Object(m),
        _ => return Err("Bad day request".into()),
    };
    body["op"] = serde_json::json!(op);
    Ok(body)
}

#[cfg(test)]
mod day_plan_tests {
    use super::day_plan_body;

    #[test]
    fn only_day_join_and_calls_with_an_object_body() {
        let b = day_plan_body("join", serde_json::json!({ "id": "a", "op": "colours" })).unwrap();
        assert_eq!(b["op"], "join");
        assert_eq!(b["id"], "a");
        assert_eq!(day_plan_body("calls", serde_json::json!({ "q": "x", "op": "day" })).unwrap()["op"], "calls");
        assert!(day_plan_body("colours", serde_json::json!({})).is_err());
        assert!(day_plan_body("day", serde_json::json!([1])).is_err());
    }
}

/// W15 (F10, H11): the system check rows ("check") or the redacted diagnostics text ("text"), from the core.
#[tauri::command]
async fn pn_diagnostics(app: AppHandle, bundled: State<'_, Bundled>, op: String) -> Result<serde_json::Value, String> {
    if op != "check" && op != "text" && op != "mic" {
        return Err("Unknown diagnostics".into());
    }
    let (core, data) = core_and_data(&bundled)?;
    let l = line::current();
    let key = secret::get(&secret::target(&l.credential_target)).ok().flatten().is_some();
    let f = diag::facts(&app.package_info().version.to_string(), key, tips::find_claude_cli(std::env::var_os("PATH")).is_some(), &core.root, &l.line);
    off_main(move || winact::run(diag::command(&core.python, &core.root, &data, &op, None), &f)).await
}

/// W15 (H11): the support bundle (redacted logs and state) in Documents, shown in Explorer. Nothing is sent.
#[tauri::command]
async fn pn_support_bundle(app: AppHandle, bundled: State<'_, Bundled>) -> Result<serde_json::Value, String> {
    let (core, data) = core_and_data(&bundled)?;
    let out = app.path().document_dir().map_err(|e| e.to_string())?;
    let l = line::current();
    let key = secret::get(&secret::target(&l.credential_target)).ok().flatten().is_some();
    let f = diag::facts(&app.package_info().version.to_string(), key, tips::find_claude_cli(std::env::var_os("PATH")).is_some(), &core.root, &l.line);
    let v = off_main(move || winact::run(diag::command(&core.python, &core.root, &data, "bundle", Some(&out)), &f)).await?;
    if let Some(p) = v.get("path").and_then(|x| x.as_str()) {
        let _ = open_call(std::path::Path::new(p), "folder");
    }
    Ok(v)
}

/// W15 (F10): the fix of a check row: Windows privacy or sound settings (only these two pages).
#[tauri::command]
fn pn_open_fix(fix: String) -> Result<(), String> {
    let t = diag::fix_target(&fix).ok_or("Unknown fix")?;
    std::process::Command::new("explorer.exe").arg(t).spawn().map(|_| ()).map_err(|e| e.to_string())
}

/// W15 (E6): What's new on Windows, `livetips_m0.whats_new` over rules/whatsnew-windows.yaml with this build's
/// version: "view" (the items since the last version seen, and the whole list), "seen" (the window's Got it).
#[tauri::command]
async fn pn_whats_new(app: AppHandle, bundled: State<'_, Bundled>, op: String, lang: Option<String>) -> Result<serde_json::Value, String> {
    if op != "view" && op != "seen" {
        return Err("Unknown step".into());
    }
    let version = app.package_info().version.to_string();
    let lang = if lang.as_deref() == Some("uk") { "uk" } else { "en" };
    let (core, data) = core_and_data(&bundled)?;
    off_main(move || {
        let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.whats_new");
        c.arg(&op).args(["--current", &version, "--lang", lang]);
        one_shot(c)
    })
    .await
}

/// W15 (E5): the Pacenote browser. "open" the typed address (the core normalizes it); "state": the page shown and
/// its capture plan (a LinkedIn profile offers its detail pages); "capture" reads the page by its plan with the
/// sections ticked and leaves the parts in state/sheet/browser-capture.json for `pn_sheet capture`; "cancel" stops it.
#[tauri::command]
async fn pn_browser(app: AppHandle, bundled: State<'_, Bundled>, op: String, url: Option<String>, sections: Option<Vec<String>>) -> Result<serde_json::Value, String> {
    let (core, data) = core_and_data(&bundled)?;
    let plan = |u: String, secs: Option<Vec<String>>| {
        let (core, data) = (core.clone(), data.clone());
        off_main(move || {
            let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.sheet.browser");
            c.args(["plan", "--url", &u]);
            if let Some(s) = secs {
                c.args(["--sections", &s.iter().filter(|x| x.chars().all(|c| c.is_ascii_lowercase())).cloned().collect::<Vec<_>>().join(",")]);
            }
            one_shot(c)
        })
    };
    match op.as_str() {
        "open" => {
            let p = plan(url.unwrap_or_default(), None).await?;
            let u = p["url"].as_str().ok_or("bad_address")?.to_string();
            let title = if ui_lang() == "uk" { "Браузер Pacenote" } else { "Pacenote browser" };
            browser::open(&app, &u, title)?;
            Ok(serde_json::json!({"ok": true, "url": u}))
        }
        "state" => match browser::current(&app) {
            Some(u) => Ok(serde_json::json!({"open": true, "url": u, "plan": plan(u.clone(), None).await.ok().map(|p| p["plan"].clone())})),
            None => Ok(serde_json::json!({"open": app.get_webview_window(browser::LABEL).is_some(), "url": null})),
        },
        "capture" => {
            if app.try_state::<Call>().map(|c| c.0.lock().map(|g| g.is_some()).unwrap_or(true)).unwrap_or(false) {
                return Err("call_running".into());
            }
            let u = browser::current(&app).ok_or("closed")?;
            let p = plan(u, Some(sections.unwrap_or_default())).await?;
            let parts = browser::capture(&app, &p["plan"]).await?;
            let f = data.join("state").join("sheet");
            std::fs::create_dir_all(&f).map_err(|e| e.to_string())?;
            std::fs::write(f.join("browser-capture.json"), serde_json::to_vec(&parts).unwrap_or_default()).map_err(|e| e.to_string())?;
            Ok(serde_json::json!({"ok": true, "pages": parts["parts"].as_array().map(|a| a.len()).unwrap_or(0)}))
        }
        "cancel" => {
            browser::CANCEL.store(true, std::sync::atomic::Ordering::SeqCst);
            Ok(serde_json::json!({"ok": true}))
        }
        _ => Err("Unknown step".into()),
    }
}

/// W15 (H10): Settings > Data folder. "view"; "move" asks for a move to `path` at the next start (empty: back to
/// the default folder); "cancel" drops it; "open" shows it in Explorer; "restart" restarts Pacenote now to run it (never during a call).
#[tauri::command]
async fn pn_data_folder(app: AppHandle, op: String, path: Option<String>) -> Result<serde_json::Value, String> {
    let def = line::default_dir(&line::current(), line::appdata())?;
    match op.as_str() {
        "view" => Ok(datafolder::view(&def)),
        "move" => datafolder::ask(&def, path.as_deref().unwrap_or("")),
        "cancel" => datafolder::cancel(&def),
        "open" => {
            let d = datafolder::resolve(&def);
            std::process::Command::new("explorer.exe").arg(&d).spawn().map(|_| serde_json::json!({"ok": true})).map_err(|e| e.to_string())
        }
        "restart" => {
            let busy = app.try_state::<Call>().map(|c| c.0.lock().map(|g| g.is_some()).unwrap_or(true)).unwrap_or(false);
            if busy {
                return Err("call_running".into());
            }
            stop_core(&app);
            app.restart();
        }
        _ => Err("Unknown step".into()),
    }
}

/// W15 (E8): Ask about Pacenote, `livetips_m0.docs_ask` over the guide and the help cards shipped with the core.
/// Only the question goes to the AI; with no AI way the best help card answers.
#[tauri::command]
async fn pn_ask_about(bundled: State<'_, Bundled>, question: String, lang: String, history: Option<serde_json::Value>) -> Result<serde_json::Value, String> {
    let q: String = question.trim().chars().take(500).collect();
    if q.is_empty() {
        return Err("Type a question".into());
    }
    let (core, data) = core_and_data(&bundled)?;
    let key = aijobs::key_or_code(&line::current().credential_target).ok().flatten();
    off_main(move || {
        let mut c = aijobs::command(&core.python, &core.root, &data, "livetips_m0.docs_ask", key.as_deref(), "prep", "ask_about");
        c.args(["--question", &q, "--lang", if lang == "uk" { "uk" } else { "en" }]).arg("--repo-root").arg(&core.root);
        let hist = history.filter(|h| h.as_array().is_some_and(|a| !a.is_empty()));
        let tmp = data.join("state").join("ask-history.json");
        if let Some(h) = &hist {
            std::fs::write(&tmp, h.to_string()).map_err(|e| e.to_string())?;
            c.arg("--history").arg(&tmp);
        }
        let r = one_shot(c);
        let _ = std::fs::remove_file(&tmp);
        r
    })
    .await
}

/// W15 (C6): a question in plain words over this project's calls (`livetips_m0.memory`, the Mac's Call memory): the
/// word match finds the passages, Claude (the key or Claude Code) answers with one quote; `id` names the call.
#[tauri::command]
async fn pn_calls_ask(app: AppHandle, bundled: State<'_, Bundled>, q: String, lang: String) -> Result<serde_json::Value, String> {
    let _ = lang; // PB-381: the answer is in the language of the calls found, not the window's
    let q: String = q.trim().chars().take(300).collect();
    if q.chars().count() < 3 {
        return Err("Type a question".into());
    }
    let project = project_dir(&app)?;
    let (core, data) = core_and_data(&bundled)?;
    let key = aijobs::key_or_code(&line::current().credential_target)?;
    off_main(move || {
        // C6: the project index finds the passages first when the project has one (`--lt`), the word match fills in
        let lt = evidence::ask_lt(&core.python, &core.root, &data, &project);
        let mut c = aijobs::command(&core.python, &core.root, &data, "livetips_m0.memory", key.as_deref(), "prep", "memory");
        c.arg("--root").arg(&project).args(["--q", &q, "--lang", "auto"]).args(&lt);
        let mut v = one_shot(c)?;
        let id = v.get("file").and_then(|f| f.as_str()).and_then(|f| std::path::Path::new(f).file_name().map(|n| n.to_string_lossy().into_owned()));
        if let Some(o) = v.as_object_mut() {
            o.remove("file");
            o.insert("id".into(), serde_json::json!(id.unwrap_or_default()));
        }
        Ok(v)
    })
    .await
}

/// W15 (D11): open a meeting in the right place. Without `way`: the ways this PC has, ranked by what worked
/// (`livetips_m0.meeting_launch plan`); with `auto` the first opens at once. With `way`: opens that one and remembers
/// it; `wrong` marks the last start of the series with that way as the wrong place.
#[tauri::command]
async fn pn_open_meeting(
    bundled: State<'_, Bundled>,
    link: String,
    series: Option<String>,
    way: Option<String>,
    wrong: Option<bool>,
) -> Result<serde_json::Value, String> {
    let (core, data) = core_and_data(&bundled)?;
    let lang = ui_lang();
    off_main(move || {
        let run = |op: &str, extra: &[&str]| {
            let mut c = history::module_cmd(&core.python, &core.root, &data, "livetips_m0.meeting_launch");
            c.args([op, "--link", &link, "--series", series.as_deref().unwrap_or(""), "--lang", &lang]).args(extra);
            one_shot(c)
        };
        if wrong.unwrap_or(false) {
            return run("record", &["--way", way.as_deref().unwrap_or(""), "--wrong"]);
        }
        let mut plan = run("plan", &[])?;
        let pick = match &way {
            Some(id) => plan["ways"].as_array().and_then(|w| w.iter().find(|x| x["id"] == id.as_str()).cloned()),
            None if plan["auto"] == true => plan["ways"].get(0).cloned(),
            None => None,
        };
        if let Some(w) = pick {
            meeting_open(&w)?;
            run("record", &["--way", w["id"].as_str().unwrap_or("")])?;
            plan["opened"] = w["id"].clone();
        }
        Ok(plan)
    })
    .await
}

/// Runs one way of a meeting plan: Chrome's own exe with its arguments, or a meeting link handed to Windows. Anything
/// else (another program, a file link) is refused.
fn meeting_open(w: &serde_json::Value) -> Result<(), String> {
    if let Some(argv) = w["argv"].as_array() {
        let a: Vec<String> = argv.iter().filter_map(|x| x.as_str().map(str::to_string)).collect();
        let exe = a.first().ok_or("No program")?;
        if !exe.to_ascii_lowercase().ends_with("\\chrome.exe") || !std::path::Path::new(exe).is_file() {
            return Err("Only Chrome opens a meeting".into());
        }
        std::process::Command::new(exe).args(&a[1..]).spawn().map(|_| ()).map_err(|e| e.to_string())
    } else if let Some(u) = w["url"].as_str() {
        let low = u.to_ascii_lowercase();
        if !["https://", "http://", "zoommtg://", "msteams:/"].iter().any(|p| low.starts_with(p)) {
            return Err("Not a meeting link".into());
        }
        std::process::Command::new("explorer.exe").arg(u).spawn().map(|_| ()).map_err(|e| e.to_string())
    } else {
        Err("Nothing to open".into())
    }
}

/// W15 (D15): a link waiting for the window (the first start opens with it), with its time.
struct PendingLink(std::sync::Mutex<Option<(std::time::Instant, serde_json::Value)>>);

/// W15 (D15): what a `pacenote://` link does on Windows: a call page, the call form with a title, or a notice.
fn open_link(app: &AppHandle, url: &str) {
    let Some(l) = links::parse(url) else { return };
    // PB-445: signed out the link finds no call; it waits for the sign-in (signin::KEEP_FOR_S) and opens once after it
    if gate(app) != signin::Decision::Open {
        if let Some(p) = app.try_state::<GatedLink>() {
            if let Ok(mut g) = p.0.lock() {
                *g = Some((std::time::Instant::now(), url.to_string()));
            }
        }
        if let Ok(d) = line::data_dir(&line::current(), line::appdata()) {
            tips::log_window(&d, "link: waits for the sign-in");
        }
        show_main(app);
        return;
    }
    if let Ok(d) = line::data_dir(&line::current(), line::appdata()) {
        tips::log_window(&d, &format!("link: {}", match &l { links::Link::Call(_) => "call", links::Link::Start { .. } => "start", links::Link::Invite(_) => "invite", links::Link::Malformed(w) => w }));
    }
    let t = notices::texts(&ui_lang());
    let ev = match &l {
        links::Link::Call(key) => {
            let ids: Vec<String> = project_calls(app).map(|rows| rows.into_iter().map(|r| r.id).collect()).unwrap_or_default();
            match links::resolve(key, ids.iter().map(String::as_str)) {
                Some(id) => serde_json::json!({"kind": "call", "id": id}),
                None => {
                    notices::post(app, t.link_not_found, notices::Level::Info, None);
                    return;
                }
            }
        }
        links::Link::Start { project, meeting, title } => {
            if project.is_some() || meeting.is_some() {
                notices::post(app, t.link_project, notices::Level::Info, None);
            }
            serde_json::json!({"kind": "start", "title": title})
        }
        links::Link::Invite(_) => {
            notices::post(app, t.link_invite, notices::Level::Info, None);
            return;
        }
        links::Link::Malformed(_) => {
            notices::post(app, t.link_damaged, notices::Level::Warning, None);
            return;
        }
    };
    if let Some(p) = app.try_state::<PendingLink>() {
        if let Ok(mut g) = p.0.lock() {
            *g = Some((std::time::Instant::now(), ev.clone()));
        }
    }
    let _ = app.emit("pn://link", ev);
}

/// PB-445: a `pacenote://` link that came while the sign-in gate was closed, with its time.
#[derive(Default)]
struct GatedLink(std::sync::Mutex<Option<(std::time::Instant, String)>>);

/// PB-445: the sign-in gate for the page: `open`, `wait` or `signIn`, and whether this build has Continue with Google
/// (the Google button of the sign-in screen; pn_google_status lists calendar accounts and stays closed signed out).
#[tauri::command]
fn pn_signin_gate(app: AppHandle) -> serde_json::Value {
    let d = signin::fresh(&line::current(), || call_live(&app));
    serde_json::json!({ "decision": d.as_str(), "google": gcal::client().is_some() })
}

/// PB-445: what follows a change of the sign-in gate. Closed (sign-out, a session the server ended, the end of a call
/// signed out): the page covers itself with the sign-in screen (`pn://signin-gate`), every other window closes
/// (`signin::CLOSE_SIGNED_OUT`: the console, the Pacenote browser, the tips window with its after-call screen, the
/// call strip), the meeting offer goes. Open: a link that waited for the sign-in opens once. Local files stay.
/// It reads the saved session again every 5 seconds too, so a change made outside `session.rs` is seen.
fn signin_watch(app: AppHandle) {
    let mut last: Option<signin::Decision> = None;
    let mut seen = signin::changes();
    loop {
        let d = signin::fresh(&line::current(), || call_live(&app));
        if last != Some(d) {
            if let Ok(data) = line::data_dir(&line::current(), line::appdata()) {
                tips::log_window(&data, &format!("sign-in gate: {}", d.as_str()));
            }
            let _ = app.emit("pn://signin-gate", serde_json::json!({ "decision": d.as_str() }));
            if d == signin::Decision::Open {
                let mut waiting = None;
                if let Some(p) = app.try_state::<GatedLink>() {
                    if let Ok(mut g) = p.0.lock() {
                        waiting = g.take();
                    }
                }
                if let Some((at, url)) = waiting {
                    if signin::pending(d, true, at.elapsed().as_secs()) == signin::Pending::Run {
                        open_link(&app, &url);
                    }
                }
            } else {
                for label in signin::CLOSE_SIGNED_OUT {
                    if let Some(w) = app.get_webview_window(label) {
                        let _ = w.destroy();
                    }
                }
                set_offer(&app, None);
                if d == signin::Decision::SignIn {
                    // a waiting link outlives the sign-out only for its own time
                    if let Some(p) = app.try_state::<GatedLink>() {
                        if let Ok(mut g) = p.0.lock() {
                            if g.as_ref().is_some_and(|(at, _)| signin::pending(d, true, at.elapsed().as_secs()) == signin::Pending::Drop) {
                                *g = None;
                            }
                        }
                    }
                }
            }
            last = Some(d);
        }
        seen = signin::wait_change(seen, std::time::Duration::from_secs(5));
    }
}

/// W15 (D15): the link the window has not taken yet (at most PENDING_MAX_S old), once.
#[tauri::command]
fn pn_take_link(app: AppHandle) -> Option<serde_json::Value> {
    let p = app.try_state::<PendingLink>()?;
    let mut g = p.0.lock().ok()?;
    g.take().filter(|(at, _)| at.elapsed().as_secs() <= links::PENDING_MAX_S).map(|(_, v)| v)
}

#[tauri::command]
fn pn_set_lang(app: AppHandle, lang: String) -> Result<(), String> {
    let known = if lang == "uk" { "uk" } else { "en" };
    if let Ok(mut l) = UI_LANG.lock() {
        *l = known.into();
    }
    if let Ok(d) = line::data_dir(&line::current(), line::appdata()) {
        keep_lang(&d, known);
    }
    let m = app.try_state::<CallMenu>().ok_or("The tray is not ready")?;
    let t = calls::tray_texts(&lang, &line::current().product_name);
    m.open.set_text(&t.open).map_err(|e| e.to_string())?;
    m.start.set_text(t.start).map_err(|e| e.to_string())?;
    m.end.set_text(t.end).map_err(|e| e.to_string())?;
    m.folder.set_text(t.folder).map_err(|e| e.to_string())?;
    m.quit.set_text(t.quit).map_err(|e| e.to_string())
}

/// W15 (B10): the tray's status and spending lines, every 10 s (the Mac's menu bar panel refreshes each second while
/// it is open; a Windows tray menu has no open event, so a slow timer keeps it current).
fn tray_status_timer(app: AppHandle) {
    std::thread::spawn(move || loop {
        let lang = ui_lang();
        let running = app.try_state::<Call>().map(|c| c.0.lock().map(|g| g.is_some()).unwrap_or(false)).unwrap_or(false);
        if let (Some(m), Ok(data)) = (app.try_state::<CallMenu>(), line::data_dir(&line::current(), line::appdata())) {
            let title = running.then(|| call::read_status(&data).map(|s| call::view(&s).title).unwrap_or_default());
            let _ = m.status.set_text(calls::tray_status(&lang, title.as_deref()));
            let month: String = chrono_now().chars().take(7).collect();
            let cap = settings::read(&data).pointer("/budget/monthlyHardUSD").and_then(|v| v.as_f64()).unwrap_or(100.0);
            let _ = m.spend.set_text(calls::tray_spend(&lang, calls::month_spend(&data, &month), cap));
        }
        // W15 (H14a): 5 times slower on battery while no call runs (the Mac's menu poll)
        std::thread::sleep(power::scaled(std::time::Duration::from_secs(10), power::on_battery() && !running));
    });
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
    apps::shutdown(); // PB-454: the Ask your computer link ends with the app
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
    // H10: a data folder move asked in Settings, and the recovery of engine parts left behind, before anything opens
    // a file in the data folder
    if let Ok(def) = line::default_dir(&l, line::appdata()) {
        let said = datafolder::at_start(&def);
        if let Ok(d) = line::data_dir(&l, line::appdata()) {
            for m in said {
                tips::log_window(&d, &m);
            }
        }
    }
    let mut builder = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, args, _cwd| {
            show_main(app);
            if let Some(u) = links::find(&args) {
                open_link(app, &u);
            }
        }))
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
        .manage(notices::State::default())
        .manage(PendingLink(std::sync::Mutex::new(None)))
        .manage(GatedLink::default())
        .manage(Shortcuts(Mutex::new(line::data_dir(&line::current(), line::appdata()).map(|d| hotkeys::load(&d)).unwrap_or_default())))
        .manage(Offer::default())
        .manage(transcribe::Job::default())
        .invoke_handler(timed_commands(tauri::generate_handler![pn_overview, pn_engine_info, pn_engine_remove, pn_speech_model, pn_bench, pn_setup, pn_call_start, pn_call_stop, pn_call_state, pn_tips_action, pn_key_status, pn_key_set, pn_key_clear, pn_open_call, pn_update_check, pn_update_install, pn_calls_list, pn_call_notes, pn_notes_save, pn_set_lang, pn_prepare, pn_shortcuts, pn_shortcut_set, pn_strip, pn_call_page, pn_call_lists_edit, pn_call_setup, calllang::pn_call_langs, pn_register, pn_calls_ask, pn_series, pn_call_analysis, pn_local_ai_install, pn_linkdl, pn_linkdl_change, pn_console_open, power::pn_power, pn_calls_search, pn_call_followup, pn_open_mail, pn_account, pn_account_google, pn_account_google_cancel, pn_ai_way, pn_local_ai, pn_meeting_offer, pn_meeting_dismiss, pn_meeting_prefs, pn_meeting_prefs_set, notices::pn_notices, notices::pn_notice, notices::pn_ask_answer, pn_settings_get, pn_settings_set, pn_diagnostics, pn_dictionary, pn_support_bundle, pn_open_fix, pn_ask_about, pn_browser, pn_whats_new, pn_data_folder, pn_call_delete, pn_call_move, pn_call_sync, pull::pn_pull, pn_memory, pn_server, pn_sx3, pn_open_drive, pn_open_call_link, pn_project_sync, pn_account_lock, pn_apps, pn_recovery_codes_save, pn_analytics, pn_call_export, pn_notes_stale, pn_notes_rewrite, pn_notes_make, pn_notes_owed, pn_call_speakers, pn_ui_mark, pn_take_link, pn_open_meeting, pn_stats, pn_continue_offer, pn_transcribe_pick, pn_transcribe_start, pn_transcribe_stop, gcal::pn_google_status, gcal::pn_google_signin, gcal::pn_google_remove, gcal::pn_calendar_set, gcal::pn_upnext, gcal::pn_upnext_started, phoneprep::pn_phone_prep_notices, phoneprep::pn_phone_prep_open, mscal::pn_outlook_status, mscal::pn_outlook_signin, mscal::pn_outlook_remove, mscal::pn_outlook_calendar_set, notion::pn_notion_status, notion::pn_notion_connect, notion::pn_notion_key, notion::pn_notion_databases, notion::pn_notion_set, notion::pn_notion_disconnect, notion::pn_notion_open, drive::pn_drive_status, drive::pn_drive_allow, drive::pn_drive_roots, drive::pn_drive_reset, drive::pn_drive_call, drive::pn_drive_upload, drive::pn_drive_open, drive::pn_google_doc, sheetexport::pn_sheet_export, gcal::pn_google_allow_links, notionmirror::pn_notion_mirror, hubspot::pn_hubspot_status, hubspot::pn_hubspot_connect, hubspot::pn_hubspot_test, hubspot::pn_hubspot_disconnect, hubspot::pn_hubspot_call, tasksrc::pn_tasks, tasksrc::pn_task_act, tasksrc::pn_tasks_setup, tasksrc::pn_task_open, tasksrc::pn_task_choices, tasksrc::pn_task_add, tasksrc::pn_task_item, tasksrc::pn_task_undo_adds, tasksrc::pn_tracker, tasksrc::pn_tracker_new, gmeet::pn_google_allow_meet, gmeet::pn_meet_read, gmeet::pn_meet_pick, pn_ai, pn_ai_key_set, pn_ai_key_clear, pn_ai_signin, pn_agent_component, pn_agent_install, pn_m2_open, pn_signin_gate, pn_project_colours, pn_day_plan,
            pn_sheet, pn_projects, pn_brief,
            slice7::pn_rec_settings, slice7::pn_rec_sources, slice7::pn_rec_thumb, slice7::pn_rec_choose, slice7::pn_rec_cancel, slice7::pn_rec_state,
            slice7::pn_rec_ready, slice7::pn_call_recording, slice7::pn_deck_pick, slice7::pn_deck_talk, slice7::pn_talk, slice7::pn_rehearse,
            slice7::pn_sales_methods, slice7::pn_cards, slice7::pn_call_sales, slice7::pn_play_opened, slice7::pn_open_opened,
            audio::pn_mic_check, audio::pn_open_privacy_settings]))
        .register_uri_scheme_protocol("pnrec", |_ctx, req| slice7::protocol(&req))
        .setup(move |app| {
            let core = sidecar::bundled_core(app.path().resource_dir().ok());
            let tails_core = core.clone();
            app.manage(Bundled(core.clone()));
            // B3: the AI plan of this start (what is connected now, the routes that follow it); F8: the spending alerts
            // that are due, then every 30 minutes (SpendWatch.check), each once a month per level
            {
                let core = core.clone();
                let h = app.handle().clone();
                std::thread::spawn(move || {
                    let log = |m: String| {
                        if let Ok(d) = line::data_dir(&line::current(), line::appdata()) {
                            tips::log_window(&d, &m);
                        }
                    };
                    if let Err(e) = ai_run(core.clone(), &serde_json::json!({"op": "plan"})) {
                        log(format!("AI plan: {e}"));
                    }
                    loop {
                        match ai_run(core.clone(), &serde_json::json!({"op": "alerts"})) {
                            Ok(v) => {
                                for row in v["alerts"].as_array().cloned().unwrap_or_default() {
                                    let level = if row["level"].as_str() == Some("capped") { notices::Level::Error } else { notices::Level::Warning };
                                    notices::post(&h, &ai::spend_text(&row, ui_lang() == "uk"), level, Some((notices::Act::SettingsAt("ai.spend".into()), notices::texts(&ui_lang()).settings.into())));
                                }
                            }
                            Err(e) => log(format!("spending alerts: {e}")),
                        }
                        std::thread::sleep(std::time::Duration::from_secs(1800));
                    }
                });
            }
            slice7::init(app.handle());
            let (handle, slot) = (app.handle().clone(), app.state::<Call>().0.clone());
            let ahandle = app.handle().clone();
            std::thread::spawn(move || meeting_watch(handle, slot, core));
            // PB-445: the sign-in gate's changes (sign-out, a session the server ended, the end of a call signed out)
            let ghandle = app.handle().clone();
            std::thread::spawn(move || signin_watch(ghandle));
            // W15 (G7): app_launch now, then this week's calls and a send after 60 s and every hour (AnalyticsTracker)
            std::thread::spawn(move || analytics_loop(ahandle));
            // W15 (A22, A25): a dead call's status closed, a quit's tail finished (CallEngine.finishLeftTails)
            let lhandle = app.handle().clone();
            std::thread::spawn(move || {
                finish_left_tails(tails_core.clone());
                write_left_notes(&lhandle, tails_core); // QA live (0.36.1): notes a quit left unwritten (G8, M2)
            });
            // W15 (C4): the quality judge's leftovers from before
            judge_leftovers(app.handle().clone());
            // PB-257: the owner's night pass from 01:05
            let nhandle = app.handle().clone();
            std::thread::spawn(move || night_judge_loop(nhandle));
            // W15 (H14): the stall watch, a probe a second to the main thread, stalls and a heartbeat in logs/app.log
            if let Ok(data) = line::data_dir(&line::current(), line::appdata()) {
                let h = app.handle().clone();
                // PB-380 (H14b): logs/perf.jsonl every 5 s while a call runs, its CPU line in app.log at the end
                let hc = h.clone();
                perf::watch(data.clone(), move || hc.try_state::<Call>().map(|c| c.0.lock().map(|g| g.is_some()).unwrap_or(false)).unwrap_or(false));
                stall::watch(data, move |f| h.run_on_main_thread(f).is_ok());
            }
            notices::start_timer(app.handle().clone());
            pull::start_worker(app.handle().clone()); // C10: changes made on the phone
            notionmirror::start_timer(app.handle().clone());
            // B16: project memory's background moments (every 10 minutes: folder changes, idle and on power hourly)
            if let Ok(c) = sidecar::probe_here(app.state::<Bundled>().0.clone()) {
                if let Ok(d) = line::data_dir(&line::current(), line::appdata()) {
                    let target = secret::target(&line::current().credential_target);
                    server::start_calendar_worker(c.python.clone(), c.root.clone(), d.clone(), app.package_info().version.to_string());
                    // PB-453 (H21, H22): Prepare my call from the phone, outside a call and only with Show my calls on the phone on
                    phoneprep::start_worker(app.handle().clone(), c.clone(), d.clone(), app.package_info().version.to_string());
                    calls::set_data(&d); // G8 (M2): a call's page finds its transcript in the temporary workspace too
                    // G8: the folder watcher of every project kept as the server and a copy on this PC
                    {
                        let (py, root, dd, v, h) = (c.python.clone(), c.root.clone(), d.clone(), app.package_info().version.to_string(), app.handle().clone());
                        m3watch::start(d.clone(), move |slug, trigger| {
                            sx3::run(&py, &root, &dd, &line::current(), &v, "mirror", slug, &serde_json::json!({ "trigger": trigger }), |_| {})
                        }, move |slug, a| {
                            let _ = h.emit("pn://sx3-copy", m3watch::event(slug, a));
                            let (files, days) = m3watch::new_restores(a);
                            if let Some(t) = m3watch::restored_text(&files, days, ui_lang() == "uk") {
                                notices::post(&h, &t, notices::Level::Info, None);
                            }
                        });
                    }
                    // G8 (M2): the crash scan and the start cleanup of the temporary workspace, then a pass for every
                    // project kept on the server alone (each asks again every 5 minutes while files wait)
                    {
                        let h = app.handle().clone();
                        m2::on_changed(move || { let _ = h.emit("pn://m2-calls", ()); });
                        let (py, root, dd, v) = (c.python.clone(), c.root.clone(), d.clone(), app.package_info().version.to_string());
                        let hn = app.handle().clone();
                        std::thread::spawn(move || {
                            let cut = m2::cut_moves(&dd);
                            if !cut.is_empty() {
                                wait_for_lang();
                            }
                            for name in cut {
                                let t = notices::texts(&ui_lang());
                                notices::post(&hn, &t.move_cut.replace("{project}", &name), notices::Level::Warning, Some((notices::Act::SettingsAt(notices::MOVE_CUT_TARGET.into()), t.settings.into())));
                            }
                            std::thread::sleep(std::time::Duration::from_secs(20));
                            match sx3::run(&py, &root, &dd, &line::current(), &v, "workspace_start", "", &serde_json::json!({}), |_| {}) {
                                Err(e) => tips::log_window(&dd, &format!("storage: start: {e}")),
                                Ok(a) => {
                                    if let Some(c) = m2::refusal(&a) {
                                        tips::log_window(&dd, &format!("storage: start: {c}"));
                                    }
                                }
                            }
                            m2::changed();
                            for slug in m2::waiting_projects(&dd) {
                                // the list of calls kept on the server alone is a cache: rebuilt from the server's
                                // (one that left M2 lists its calls from its own folder: only rows left from then are checked)
                                let r = if !m2::needs_place(&dd, &slug) && m2::removed_rows(&dd, &slug).is_empty() { Ok(serde_json::json!({ "ok": true })) } else { server::run(&py, &root, &dd, &line::current(), &v, "livetips_m0.m2_calls", "rebuild", &serde_json::json!({ "slug": slug })) };
                                match &r {
                                    Err(e) => tips::log_window(&dd, &format!("storage: calls of {slug}: {e}")),
                                    Ok(a) => {
                                        if let Some(c) = m2::refusal(a) {
                                            tips::log_window(&dd, &format!("storage: calls of {slug}: {c}"));
                                        }
                                    }
                                }
                                let a = sx3::run(&py, &root, &dd, &line::current(), &v, "after_call", &slug, &serde_json::json!({}), |_| {});
                                m2::changed();
                                m2::log_waits(&dd, &slug, &a);
                                if m2::again(&a) {
                                    m2::keep_uploading(py.clone(), root.clone(), dd.clone(), v.clone(), slug, |_| {});
                                }
                            }
                        });
                    }
                    company::start_worker(c.python.clone(), c.root.clone(), d.clone(), app.package_info().version.to_string());
                    // PB-454: Ask your computer, one link process while signed in, awake and switched on (off by default)
                    apps::set_app(app.handle().clone());
                    apps::start(apps::Env { python: c.python.clone(), core: c.root.clone(), data: d.clone(), version: app.package_info().version.to_string() });
                    evidence::start_worker(c.python, c.root, d, move || secret::get(&target).ok().flatten());
                }
            }
            // W15 (D15): pacenote:// opens this app (per user, no admin; Prod always claims it), and a first start
            // with a link opens it once the window asks for it (pn_take_link)
            {
                let h = app.handle().clone();
                std::thread::spawn(move || {
                    let l = line::current();
                    if let Ok(exe) = std::env::current_exe() {
                        if let Err(e) = links::ensure(&exe.display().to_string(), &l.product_name, l.line == "prod") {
                            if let Ok(d) = line::data_dir(&l, line::appdata()) {
                                tips::log_window(&d, &format!("link scheme not registered: {e}"));
                            }
                        }
                    }
                    if let Some(u) = links::find(&std::env::args().collect::<Vec<_>>()) {
                        open_link(&h, &u);
                    }
                });
            }
            // W15 (H9): started by the Run key at sign-in: the tray only, the window stays closed
            if settings::started_in_tray(&std::env::args().collect::<Vec<_>>()) {
                if let Some(w) = app.get_webview_window("main") {
                    let _ = w.hide();
                }
            }
            let open = MenuItem::with_id(app, "open", format!("Open {}", l.product_name), true, None::<&str>)?;
            let start = MenuItem::with_id(app, "start", "Start call...", true, None::<&str>)?;
            let end = MenuItem::with_id(app, "end", "End call", false, None::<&str>)?;
            let folder = MenuItem::with_id(app, "folder", "Open last call folder", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let status = MenuItem::with_id(app, "status", calls::tray_status("en", None), false, None::<&str>)?;
            let spend = MenuItem::with_id(app, "spend", calls::tray_spend("en", 0.0, 0.0), false, None::<&str>)?;
            let sep = tauri::menu::PredefinedMenuItem::separator(app)?;
            let menu = Menu::with_items(app, &[&status, &spend, &sep, &open, &start, &end, &folder, &quit])?;
            power::watch(app.handle().clone());
            tray_status_timer(app.handle().clone());
            app.manage(CallMenu { status: status.clone(), spend: spend.clone(), open: open.clone(), start: start.clone(), end: end.clone(), folder: folder.clone(), quit: quit.clone() });
            let mut tray = TrayIconBuilder::with_id("pn-tray").tooltip(&l.product_name).menu(&menu);
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.on_menu_event(|app, e| match e.id().as_ref() {
                "open" | "start" => show_main(app),
                // W15 (D16): End the call? and Quit during a call are asked in the main window, never a system alert
                "end" => notices::ask_end_call(app, "window"),
                // PB-445: signed out the last call's folder stays closed; the window shows the sign-in screen
                "folder" => match last_call_file().filter(|_| gate(app) == signin::Decision::Open) {
                    Some(md) => {
                        let _ = open_call(&md, "folder");
                    }
                    None => show_main(app),
                },
                "quit" => {
                    let busy = app.try_state::<Call>().map(|c| c.0.lock().map(|g| g.is_some()).unwrap_or(false)).unwrap_or(false);
                    if busy {
                        notices::ask_quit(app);
                    } else {
                        stop_core(app);
                        app.exit(0);
                    }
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
            if matches!(e, tauri::WindowEvent::Focused(true)) && w.label() == "main" {
                pull::ask(w.app_handle(), false);
            }
        })
        .build(tauri::generate_context!())
        .expect("build the Pacenote shell")
        .run(|app, e| {
            if let tauri::RunEvent::Exit = e {
                // app_quit, the clean-quit mark and the queue sealed (G7); PB-471: the mark alone if that step failed
                // (it can stop at the session read before the core starts)
                if !analytics_step(app, &["quit".into()]) {
                    mark_clean(app, true);
                }
                stop_core(app);
            }
        });
}

#[cfg(test)]
mod w15_tests {
    /// Review of the storage fix (0.36.1): the offer to continue is saved while the call still counts as running.
    #[test]
    fn the_offer_is_saved_before_the_call_ends_and_the_end_always_runs() {
        let part = serde_json::json!({"file": "a.app.md"});
        for (part, saved, want) in [
            (Some(&part), Ok(()), vec!["offer", "call_end"]),
            (Some(&part), Err("disk full".to_string()), vec!["offer", "continue: state not saved: disk full", "call_end"]),
            (None, Ok(()), vec!["call_end"]), // the recorder died, or there is no file
        ] {
            let seen = std::cell::RefCell::new(Vec::<String>::new());
            let see = |s: &str| seen.borrow_mut().push(s.to_string());
            super::close_call(
                part,
                |_| {
                    see("offer");
                    saved
                },
                || {
                    see("call_end");
                    Ok(())
                },
                see,
            );
            assert_eq!(*seen.borrow(), want);
        }
    }

    #[test]
    fn an_export_is_named_after_the_call_without_what_windows_refuses() {
        assert_eq!(super::export_name("Weekly sync: Mike / Emily?"), "Weekly sync Mike Emily");
        assert_eq!(super::export_name(" ... "), "Call");
        assert_eq!(super::export_name(&"x".repeat(200)).len(), 80);
    }

    #[test]
    fn a_meeting_opens_only_through_chrome_or_a_meeting_link() {
        assert!(super::meeting_open(&serde_json::json!({"argv": ["C:\\Windows\\System32\\calc.exe", "x"]})).is_err());
        assert!(super::meeting_open(&serde_json::json!({"url": "file:///C:/Windows/System32/calc.exe"})).is_err());
        assert!(super::meeting_open(&serde_json::json!({"url": "ms-settings:privacy"})).is_err());
        assert!(super::meeting_open(&serde_json::json!({})).is_err());
    }

    #[test]
    fn notes_are_stale_only_when_the_speakers_changed_after_them() {
        let d = std::env::temp_dir().join(format!("pn-w15-stale-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(d.join(".work")).unwrap();
        let md = d.join("2026-12-04-1000-weekly-sync.app.md");
        std::fs::write(&md, "# Weekly sync\n").unwrap();
        assert!(!super::notes_stale(&md), "no notes yet");
        std::fs::write(d.join("2026-12-04-1000-weekly-sync.app.notes.md"), "notes").unwrap();
        let sp = d.join(".work").join("2026-12-04-1000-weekly-sync.app.speakers.json");
        std::fs::write(&sp, r#"{"edited_at": 1.0}"#).unwrap();
        assert!(!super::notes_stale(&md), "edited long before the notes");
        let later = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_secs_f64() + 60.0;
        std::fs::write(&sp, format!(r#"{{"edited_at": {later}}}"#)).unwrap();
        assert!(super::notes_stale(&md));
        let _ = std::fs::remove_dir_all(&d);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_page_is_told_to_stand_still_on_battery_or_when_covered() {
        assert_eq!(calm_js(true, false), "window.LiveTips && LiveTips.setCalm({battery:true,covered:false})");
        assert_eq!(calm_js(false, true), "window.LiveTips && LiveTips.setCalm({battery:false,covered:true})");
    }

    #[test]
    fn minutes_left_count_down_to_the_events_end() {
        let s = serde_json::json!({"state": "recording"});
        assert_eq!(with_minutes_left(&s, None, 0), s);
        assert_eq!(with_minutes_left(&s, Some(10 * 60_000 + 1), 0)["minutes_left"], 11);
        assert_eq!(with_minutes_left(&s, Some(0), 60_000)["minutes_left"], 0);
    }

    #[test]
    fn a_notice_before_the_window_speaks_the_language_it_had_last_time() {
        let d = std::env::temp_dir().join(format!("pn-lang-{}", std::process::id()));
        std::fs::create_dir_all(d.join("control")).unwrap();
        assert_eq!(saved_lang(&d), "en");
        std::fs::write(d.join("control").join("start.json"), r#"{"ui_lang":"uk"}"#).unwrap();
        assert_eq!(saved_lang(&d), "uk");                     // a build that kept nothing yet: the last call's
        keep_lang(&d, "en");
        assert_eq!(saved_lang(&d), "en");                     // the window's own word wins over an old call's
        std::fs::remove_file(d.join("control").join("start.json")).unwrap();
        keep_lang(&d, "uk");
        assert_eq!(saved_lang(&d), "uk");                     // no call runs: QA's case
        std::fs::remove_dir_all(&d).unwrap();
    }
}
