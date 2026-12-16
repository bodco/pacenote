//! Pacenote for Windows: the shell. Tray, one window, the line's folder and the Python core as a sidecar.
//! The call logic stays in the shared Python core; this crate only does OS work.

pub mod call;
pub mod job;
pub mod line;
pub mod setup;
pub mod sidecar;

use serde::Serialize;
use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::Child;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Emitter, Manager, State};

/// The running core step, so Quit and a second Measure never leave a Python behind.
#[derive(Default)]
struct Running(Arc<Mutex<Option<Child>>>);

/// The recorder of the call in progress (W4 step 5). One call at a time, as on the Mac.
#[derive(Default)]
struct Call(Arc<Mutex<Option<Child>>>);

/// The core the installer carries (resources/core), found once at start.
struct Bundled(Option<PathBuf>);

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
    let docs = app.path().document_dir().map_err(|e| e.to_string())?;
    let req = call::start_request(&args, &call::default_project_dir(&docs, &l.product_name))?;
    call::prepare(&data, &req)?;
    let child = call::recorder(&core.python, &data)?.spawn().map_err(|e| format!("cannot start the recorder: {e}"))?;
    let _ = job::adopt(&child);
    *guard = Some(child);
    drop(guard);
    set_call_menu(&app, true);
    std::thread::spawn(move || {
        let mut last: Option<call::CallView> = None;
        let ok = loop {
            if let Some(s) = call::read_status(&data) {
                let v = call::view(&s);
                if last.as_ref() != Some(&v) {
                    let _ = app.emit("pn://call-status", v.clone());
                    last = Some(v);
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
            std::thread::sleep(std::time::Duration::from_secs(1));
        };
        if let Ok(mut g) = slot.lock() {
            *g = None;
        }
        set_call_menu(&app, false);
        let file = call::read_status(&data).map(|s| call::view(&s).file).or(last.map(|v| v.file)).unwrap_or_default();
        let error = (!ok).then(|| recorder_tail(&data));
        let _ = app.emit("pn://call-done", CallDone { ok, file, error });
    });
    Ok(())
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
    start: MenuItem<tauri::Wry>,
    end: MenuItem<tauri::Wry>,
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
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| show_main(app)))
        .manage(Running::default())
        .manage(Installing::default())
        .manage(Call::default())
        .invoke_handler(tauri::generate_handler![pn_overview, pn_speech_model, pn_bench, pn_setup, pn_call_start, pn_call_stop, pn_call_state])
        .setup(move |app| {
            app.manage(Bundled(sidecar::bundled_core(app.path().resource_dir().ok())));
            let open = MenuItem::with_id(app, "open", format!("Open {}", l.product_name), true, None::<&str>)?;
            let start = MenuItem::with_id(app, "start", "Start call...", true, None::<&str>)?;
            let end = MenuItem::with_id(app, "end", "End call", false, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &start, &end, &quit])?;
            app.manage(CallMenu { start: start.clone(), end: end.clone() });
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
