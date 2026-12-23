//! B16: project memory (the Mac's EvidenceService) through the core's `livetips_m0.evidence.app`. The rules (the flag,
//! the uids in projects.json, when a pass may run, call-active.json, the live and notes blocks) are all in the core;
//! the shell starts that one-shot at the Mac's moments and shows its answer in Settings > Project memory:
//!   - every 10 minutes: a folder_change tick (the core keeps the 10-minute quiet time) and, idle 5 minutes and on
//!     power, the hourly idle tick (GetLastInputInfo and GetSystemPowerStatus stand in for CGEventSource and IOKit);
//!   - after a call's notes: the after_notes tick; a call's start and end write and remove call-active.json;
//!   - Settings: status, Update now (index_now), on or off, Delete, the hidden calls with Show again;
//!   - at the start and every 10 minutes: `resend` (unapplied hides, revokes and forgets go again, the ledger's
//!     calls a store lacks);
//!   - the call page's Hide, the sheet wizard's preview and the series' choices (`hide`, `preview`, `choices`,
//!     `remember`); a sheet, a call's delete and the Notion mirror call the core's hooks themselves;
//!   - after the notes and on Reindex: the project index behind Ask (`livetips_m0.project_index`, C6).
//! One tick at a time in this app (BUSY) and in the core (its app.lock).

use serde_json::{json, Value};
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};

pub const OPS: &[&str] = &[
    "status", "tick", "changed", "call_start", "call_end", "flag", "pause", "delete", "live", "hide", "hidden", "resend",
    "preview", "choices", "remember",
];
pub const TRIGGERS: &[&str] = &["after_notes", "folder_change", "idle_hourly", "index_now"];
/// The Mac's idle threshold for the hourly pass (EvidenceService.tick: 300 seconds without input).
pub const IDLE_S: u64 = 300;
pub const TICK_S: u64 = 600;

static BUSY: AtomicBool = AtomicBool::new(false);

pub fn command(python: &Path, core: &Path, data: &Path, op: &str, key: Option<&str>) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.evidence.app", op]).current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    crate::tips::ai_env(&mut c, key);
    c.env("LT_AI_STATE", data.join("state").join("ai-state.json"))
        .env("LT_AI_JOB", "evidence")
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .env_remove("LT_EVIDENCE")
        .stdin(Stdio::piped());
    c
}

/// The request of one step, with only the fields that step reads.
pub fn request(op: &str, args: &Value) -> Result<Value, String> {
    if !OPS.contains(&op) {
        return Err("Unknown step".into());
    }
    let s = |k: &str| args.get(k).and_then(|v| v.as_str()).unwrap_or("").to_string();
    Ok(match op {
        "tick" => {
            let t = s("trigger");
            if !TRIGGERS.contains(&t.as_str()) {
                return Err("Unknown trigger".into());
            }
            json!({"trigger": t, "slug": s("slug"), "idle": args.get("idle").and_then(|v| v.as_bool()).unwrap_or(false),
                   "on_power": args.get("on_power").and_then(|v| v.as_bool()).unwrap_or(true)})
        }
        "changed" => json!({"root": s("root")}),
        "call_start" => json!({"pid": std::process::id()}),
        "flag" | "pause" => json!({"on": args.get("on").and_then(|v| v.as_bool()).unwrap_or(true)}),
        "delete" => json!({"slug": s("slug")}),
        "live" => json!({"root": s("root"), "file": s("file")}),
        "hide" => json!({"file": s("file"), "hidden": args.get("hidden").and_then(|v| v.as_bool()).unwrap_or(true)}),
        "preview" => json!({"request": args.get("request").cloned().unwrap_or(json!({})), "lang": s("lang"),
                            "choices": args.get("choices").cloned().unwrap_or(json!({}))}),
        "choices" => json!({"title": s("title"), "series": s("series")}),
        "remember" => json!({"title": s("title"), "series": s("series"),
                             "off": args.get("off").and_then(|v| v.as_bool()).unwrap_or(false),
                             "unticked": args.get("unticked").cloned().unwrap_or(json!([])),
                             "exclude_paths": args.get("exclude_paths").cloned().unwrap_or(json!([]))}),
        _ => json!({}),
    })
}

pub fn run(python: &Path, core: &Path, data: &Path, op: &str, args: &Value, key: Option<&str>, on_line: impl FnMut(&Value)) -> Result<Value, String> {
    let req = request(op, args)?;
    crate::gcal::run_core(command(python, core, data, op, key), &req, on_line)
}

/// A tick in the background unless one runs already (a later moment comes again in 10 minutes).
pub fn tick(python: &Path, core: &Path, data: &Path, args: Value, key: Option<String>) -> Option<Value> {
    if BUSY.swap(true, Ordering::SeqCst) {
        return None;
    }
    let r = run(python, core, data, "tick", &args, key.as_deref(), |_| {});
    BUSY.store(false, Ordering::SeqCst);
    match r {
        Ok(v) => Some(v),
        Err(e) => {
            crate::tips::log_window(data, &format!("project memory: {e}"));
            None
        }
    }
}

/// The `--evidence` arguments of the call's notes (none with project memory off or the call outside a project).
pub fn notes_args(python: &Path, core: &Path, data: &Path, md: &Path) -> Vec<String> {
    run(python, core, data, "live", &json!({"file": md.display().to_string()}), None, |_| {})
        .ok()
        .and_then(|v| v.get("notes_args").and_then(|a| a.as_array()).cloned())
        .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
        .unwrap_or_default()
}

/// The live engine's block for sidecar-config.json (`features` and `evidence`), merged in when there is one.
pub fn merge_live(cfg: &mut Value, block: &Value) {
    if let Some(b) = block.as_object() {
        for (k, v) in b {
            cfg[k] = v.clone();
        }
    }
}

/// Seconds since the last keyboard or mouse input (GetLastInputInfo); 0 when it cannot tell (never idle).
pub fn idle_seconds() -> u64 {
    #[cfg(windows)]
    {
        use windows_sys::Win32::System::SystemInformation::GetTickCount;
        use windows_sys::Win32::UI::Input::KeyboardAndMouse::{GetLastInputInfo, LASTINPUTINFO};
        let mut li = LASTINPUTINFO { cbSize: std::mem::size_of::<LASTINPUTINFO>() as u32, dwTime: 0 };
        if unsafe { GetLastInputInfo(&mut li) } == 0 {
            return 0;
        }
        let now = unsafe { GetTickCount() };
        (now.wrapping_sub(li.dwTime) / 1000) as u64
    }
    #[cfg(not(windows))]
    {
        0
    }
}

/// C6: `livetips_m0.project_index` with the bundled `lt` (`<data>\bin\lt`).
pub fn index_cmd(python: &Path, core: &Path, data: &Path, op: &str) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.project_index", op]).current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env("LT_AI_STATE", data.join("state").join("ai-state.json")).stdin(Stdio::piped());
    c
}

pub fn index_request(python: &Path, data: &Path, root: &Path, reset: bool) -> Value {
    json!({"root": root.display().to_string(), "lt": [python.display().to_string(), data.join("bin").join("lt").display().to_string()],
           "components": env!("CARGO_PKG_VERSION"), "reset": reset})
}

/// C6: the project index of `root` (incremental `lt index`; the core says call, wait, stopped or done).
pub fn index(python: &Path, core: &Path, data: &Path, root: &Path, reset: bool) -> Result<Value, String> {
    crate::gcal::run_core(index_cmd(python, core, data, "run"), &index_request(python, data, root, reset), |_| {})
}

/// C6: the `--lt` arguments Ask passes to the call memory, only when the project has an index.
pub fn ask_lt(python: &Path, core: &Path, data: &Path, root: &Path) -> Vec<String> {
    crate::gcal::run_core(index_cmd(python, core, data, "lt"), &index_request(python, data, root, false), |_| {})
        .ok()
        .and_then(|v| v.get("args").and_then(|a| a.as_array()).cloned())
        .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
        .unwrap_or_default()
}

/// The background moments: the resend at the start and before every 10-minute wait, the folder-change tick and, idle and on
/// power, the hourly one.
pub fn start_worker(python: std::path::PathBuf, core: std::path::PathBuf, data: std::path::PathBuf, key: impl Fn() -> Option<String> + Send + 'static) {
    std::thread::spawn(move || loop {
        if let Err(e) = run(&python, &core, &data, "resend", &json!({}), None, |_| {}) {
            crate::tips::log_window(&data, &format!("project memory: {e}"));
        }
        std::thread::sleep(std::time::Duration::from_secs(TICK_S));
        tick(&python, &core, &data, json!({"trigger": "folder_change"}), key());
        let idle = idle_seconds() >= IDLE_S;
        let on_power = !crate::power::on_battery();
        if idle && on_power {
            tick(&python, &core, &data, json!({"trigger": "idle_hourly", "idle": true, "on_power": true}), key());
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_known_steps_and_triggers_reach_the_core() {
        assert!(request("rm", &json!({})).is_err());
        assert!(request("tick", &json!({"trigger": "now"})).is_err());
        assert!(request("forget", &json!({})).is_err(), "a forget comes from the delete step in the core only");
        assert_eq!(request("hide", &json!({"file": "C:/p/a.md", "hidden": false})).unwrap(), json!({"file": "C:/p/a.md", "hidden": false}));
        let r = request("remember", &json!({"title": "Weekly", "off": true, "unticked": ["0123456789abcdef"], "x": 1})).unwrap();
        assert_eq!(r, json!({"title": "Weekly", "series": "", "off": true, "unticked": ["0123456789abcdef"], "exclude_paths": []}));
        let ix = index_request(Path::new("C:/py/python.exe"), Path::new("C:/data"), Path::new("C:/p"), true);
        assert_eq!(ix["lt"][1], json!(Path::new("C:/data").join("bin").join("lt").display().to_string()));
        assert_eq!(ix["reset"], json!(true));
        let t = request("tick", &json!({"trigger": "index_now", "slug": "northwind", "extra": "x"})).unwrap();
        assert_eq!(t, json!({"trigger": "index_now", "slug": "northwind", "idle": false, "on_power": true}));
        assert_eq!(request("delete", &json!({"slug": "a", "root": "C:/x"})).unwrap(), json!({"slug": "a"}));
        assert_eq!(request("call_start", &json!({"pid": 1})).unwrap()["pid"], json!(std::process::id()));
    }

    #[test]
    fn the_core_step_runs_the_app_module_with_the_state_file() {
        let c = command(Path::new("py.exe"), Path::new(r"C:\core"), Path::new(r"C:\data"), "status", None);
        let args: Vec<String> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(args, ["-m", "livetips_m0.evidence.app", "status"]);
        let env: std::collections::HashMap<String, Option<String>> =
            c.get_envs().map(|(k, v)| (k.to_string_lossy().into_owned(), v.map(|v| v.to_string_lossy().into_owned()))).collect();
        assert_eq!(env["LT_AI_STATE"].as_deref(), Some(r"C:\data\state\ai-state.json"));
        assert_eq!(env["LT_AI_JOB"].as_deref(), Some("evidence"));
        assert_eq!(env["LT_EVIDENCE"], None); // removed: the flag comes from config.json only
    }

    #[test]
    fn the_live_block_joins_the_engine_config() {
        let mut cfg = json!({"variant": "app", "features": {}});
        merge_live(&mut cfg, &json!({"features": {"evidence_store": true}, "evidence": {"uid": "u1"}}));
        assert_eq!(cfg["evidence"]["uid"], json!("u1"));
        assert_eq!(cfg["features"]["evidence_store"], json!(true));
        merge_live(&mut cfg, &Value::Null);
        assert_eq!(cfg["variant"], json!("app"));
    }
}
