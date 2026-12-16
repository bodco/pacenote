//! Pacenote for Windows: the shell. Tray, one window, the line's folder and the Python core as a sidecar.
//! The call logic stays in the shared Python core; this crate only does OS work.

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

fn stop_core(app: &AppHandle) {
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
        .invoke_handler(tauri::generate_handler![pn_overview, pn_speech_model, pn_bench, pn_setup])
        .setup(move |app| {
            app.manage(Bundled(sidecar::bundled_core(app.path().resource_dir().ok())));
            let open = MenuItem::with_id(app, "open", format!("Open {}", l.product_name), true, None::<&str>)?;
            let start = MenuItem::with_id(app, "start", "Start call (coming soon)", false, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &start, &quit])?;
            let mut tray = TrayIconBuilder::with_id("pn-tray").tooltip(&l.product_name).menu(&menu);
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.on_menu_event(|app, e| match e.id().as_ref() {
                "open" => show_main(app),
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
