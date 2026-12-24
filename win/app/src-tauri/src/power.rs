//! W15 (parity H14a, PB-274): battery mode, the Mac's PowerWatch and BatteryMode. The power source comes from
//! `GetSystemPowerStatus`; a slow watcher sends `pn://power` when it changes, and the window's page timers
//! (`src/pagetimer.ts`) run 5 times slower on battery and not at all while the window is hidden. The tray's status line
//! slows the same way when no call runs. Windows has no per-process energy counter, so the call's energy is not shown.
//! PB-354 (rules/asr.yaml > load_mode): the load mode's signals for the recorder, `<data>\state\power.json` (on
//! battery, the level, the memory load as the Mac's words; Windows has no thermal state here, so "unknown"), written at
//! start and on a change, and the person's choice Automatic / Full / Light in `<data>\asr_model.json` > load_mode
//! (`pn_power` with `load`). The recorder decides once at the start of a call (transcriber.resolve_load).

use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;
use tauri::{AppHandle, Emitter};

static ON_BATTERY: AtomicBool = AtomicBool::new(false);

/// The page timers' slowdown on battery (BatteryMode.batterySlowdown).
pub const BATTERY_SLOWDOWN: u32 = 5;

/// ACLineStatus of SYSTEM_POWER_STATUS: 0 offline (battery), 1 online, 255 unknown (a desktop without a battery says 1).
pub fn battery_of(ac_line_status: u8) -> bool {
    ac_line_status == 0
}

/// PB-354: what the recorder's load mode reads: the power source, the battery level (None: no battery or unknown)
/// and the memory load in percent (None: unknown).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Signals {
    pub battery: bool,
    pub percent: Option<u8>,
    pub memory_load: Option<u32>,
}

/// PB-354: BatteryLifePercent of SYSTEM_POWER_STATUS: 0 to 100, 255 unknown (a desktop).
pub fn percent_of(life: u8) -> Option<u8> {
    if life <= 100 { Some(life) } else { None }
}

/// PB-354: the Mac's memory pressure words (PerfSampler.pressureWord) from the Windows memory load in percent.
pub fn memory_word(load: Option<u32>) -> &'static str {
    match load {
        Some(l) if l >= 95 => "critical",
        Some(l) if l >= 90 => "warn",
        Some(_) => "normal",
        None => "unknown",
    }
}

/// PB-354: `state/power.json` as transcriber.load_signals reads it: numbers and fixed words only.
pub fn signals_json(s: &Signals) -> serde_json::Value {
    let mut o = serde_json::json!({ "on_battery": s.battery, "thermal": "unknown", "memory": memory_word(s.memory_load) });
    if let Some(p) = s.percent {
        o["battery_percent"] = serde_json::json!(p);
    }
    o
}

#[cfg(windows)]
fn read_signals() -> Signals {
    use windows_sys::Win32::System::Power::{GetSystemPowerStatus, SYSTEM_POWER_STATUS};
    use windows_sys::Win32::System::SystemInformation::{GlobalMemoryStatusEx, MEMORYSTATUSEX};
    let mut s: SYSTEM_POWER_STATUS = unsafe { std::mem::zeroed() };
    let (battery, percent) = if unsafe { GetSystemPowerStatus(&mut s) } == 0 {
        (false, None)
    } else {
        (battery_of(s.ACLineStatus), percent_of(s.BatteryLifePercent))
    };
    let mut m: MEMORYSTATUSEX = unsafe { std::mem::zeroed() };
    m.dwLength = std::mem::size_of::<MEMORYSTATUSEX>() as u32;
    let memory_load = if unsafe { GlobalMemoryStatusEx(&mut m) } == 0 { None } else { Some(m.dwMemoryLoad) };
    Signals { battery, percent, memory_load }
}

#[cfg(not(windows))]
fn read_signals() -> Signals {
    Signals { battery: false, percent: None, memory_load: None }
}

/// Writes a file through a temporary one, so a reader never sees half of it.
fn write_atomic(path: &Path, text: &str) -> Result<(), String> {
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    let tmp = path.with_extension("json.tmp");
    std::fs::write(&tmp, text).map_err(|e| e.to_string())?;
    std::fs::rename(&tmp, path).map_err(|e| e.to_string())
}

/// PB-354: `<data>\state\power.json`.
pub fn write_signals(data: &Path, s: &Signals) -> Result<(), String> {
    write_atomic(&data.join("state").join("power.json"), &signals_json(s).to_string())
}

/// PB-354 (rules/asr.yaml > load_mode > modes): the choices, Automatic first (the default).
pub const LOAD_MODES: [&str; 3] = ["auto", "full", "light"];

/// PB-354: the person's load mode in `asr_model.json`; anything else reads as "auto" (transcriber.load_setting).
pub fn load_mode_of(state: &serde_json::Value) -> &'static str {
    let v = state.get("load_mode").and_then(|v| v.as_str()).unwrap_or("").to_lowercase();
    LOAD_MODES.iter().copied().find(|m| *m == v).unwrap_or("auto")
}

/// PB-354: `asr_model.json` with load_mode set; every other key stays (the measures, the speech model choice).
pub fn with_load_mode(state: serde_json::Value, mode: &str) -> serde_json::Value {
    let mut o = match state {
        serde_json::Value::Object(o) => o,
        _ => serde_json::Map::new(),
    };
    let m = LOAD_MODES.iter().copied().find(|x| *x == mode).unwrap_or("auto");
    o.insert("load_mode".into(), serde_json::json!(m));
    serde_json::Value::Object(o)
}

fn read_state(path: &Path) -> serde_json::Value {
    std::fs::read_to_string(path).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or(serde_json::json!({}))
}

/// PB-354: reads the load mode, or sets it first when `set` is given. -> the mode now.
pub fn load_mode(data: &Path, set: Option<&str>) -> Result<&'static str, String> {
    let path = data.join("asr_model.json");
    let state = read_state(&path);
    if let Some(m) = set {
        let next = with_load_mode(state, m);
        let text = serde_json::to_string_pretty(&next).map_err(|e| e.to_string())?;
        write_atomic(&path, &text)?;
        return Ok(load_mode_of(&next));
    }
    Ok(load_mode_of(&state))
}

fn data_dir() -> Option<std::path::PathBuf> {
    crate::line::data_dir(&crate::line::current(), crate::line::appdata()).ok()
}

pub fn on_battery() -> bool {
    ON_BATTERY.load(Ordering::Relaxed)
}

/// An interval scaled for the power source: `base` on mains, `base` x 5 on battery.
pub fn scaled(base: Duration, battery: bool) -> Duration {
    if battery { base * BATTERY_SLOWDOWN } else { base }
}

/// Reads the power source now and every 20 s; a change goes to the window as `pn://power` {battery}. PB-354: the
/// load mode's signals go to `state/power.json` at start and whenever what it says changes.
pub fn watch(app: AppHandle) {
    let first = read_signals();
    ON_BATTERY.store(first.battery, Ordering::Relaxed);
    let data = data_dir();
    let mut written = data.as_deref().and_then(|d| write_signals(d, &first).ok()).map(|_| signals_json(&first));
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_secs(20));
        let s = read_signals();
        let now = s.battery;
        if ON_BATTERY.swap(now, Ordering::Relaxed) != now {
            let _ = app.emit("pn://power", serde_json::json!({ "battery": now }));
        }
        let j = signals_json(&s);
        if written.as_ref() != Some(&j) {
            if let Some(d) = data.as_deref() {
                if write_signals(d, &s).is_ok() {
                    written = Some(j);
                }
            }
        }
    });
}

/// The power source for the page timers; PB-354: with `load` ("auto", "full", "light") it sets the load mode first,
/// and it always says the mode now (`loadMode`; null when the data folder cannot be found).
#[tauri::command]
pub fn pn_power(load: Option<String>) -> Result<serde_json::Value, String> {
    let mode = match data_dir() {
        Some(d) => Some(load_mode(&d, load.as_deref())?),
        None if load.is_some() => return Err("no data folder".into()),
        None => None,
    };
    Ok(serde_json::json!({ "battery": on_battery(), "slowdown": BATTERY_SLOWDOWN, "loadMode": mode }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_a_battery_slows_the_timers() {
        assert!(battery_of(0));
        assert!(!battery_of(1) && !battery_of(255), "mains or unknown (a desktop) is not battery");
        assert_eq!(scaled(Duration::from_secs(10), true), Duration::from_secs(50));
        assert_eq!(scaled(Duration::from_secs(10), false), Duration::from_secs(10));
    }

    #[test]
    fn the_signals_use_the_recorders_words() {
        assert_eq!(percent_of(15), Some(15));
        assert_eq!(percent_of(255), None, "255 is unknown, a desktop");
        assert_eq!(memory_word(Some(50)), "normal");
        assert_eq!(memory_word(Some(90)), "warn");
        assert_eq!(memory_word(Some(97)), "critical");
        assert_eq!(memory_word(None), "unknown");
        let j = signals_json(&Signals { battery: true, percent: Some(15), memory_load: Some(40) });
        assert_eq!(j, serde_json::json!({ "on_battery": true, "battery_percent": 15, "thermal": "unknown", "memory": "normal" }));
        let j = signals_json(&Signals { battery: false, percent: None, memory_load: None });
        assert!(j.get("battery_percent").is_none());
        let _ = read_signals();
    }

    #[test]
    fn the_load_mode_keeps_the_other_keys() {
        let d = std::env::temp_dir().join(format!("pn-pb354-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        assert_eq!(load_mode(&d, None).unwrap(), "auto", "no file: Automatic");
        std::fs::write(d.join("asr_model.json"), r#"{"choice": "auto", "speed_power": {"x": 1.5}}"#).unwrap();
        assert_eq!(load_mode(&d, Some("light")).unwrap(), "light");
        let st: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(d.join("asr_model.json")).unwrap()).unwrap();
        assert_eq!(st["speed_power"]["x"], 1.5);
        assert_eq!(st["choice"], "auto");
        assert_eq!(load_mode(&d, Some("bogus")).unwrap(), "auto", "an unknown mode is saved as Automatic");
        assert_eq!(load_mode_of(&serde_json::json!({ "load_mode": "FULL" })), "full");
        write_signals(&d, &Signals { battery: true, percent: Some(10), memory_load: Some(20) }).unwrap();
        let p: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(d.join("state").join("power.json")).unwrap()).unwrap();
        assert_eq!(p["battery_percent"], 10);
        let _ = std::fs::remove_dir_all(&d);
    }
}
