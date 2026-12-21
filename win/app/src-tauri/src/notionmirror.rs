//! The Notion local copy (parity F3), as the Mac's built-in mirror (PB-167): the core's `livetips_m0.notion_mirror`
//! runs the bundled `notion-mirror/mirror.py` with its config, state and logs in `<data>\notion-mirror` and writes the
//! copy into `<work>\_notion`. Where the Mac has a 10-minute Timer, Windows has a thread: every 10 minutes it asks the
//! core whether a run is due (every 2 hours from 7:00 to 21:59), never while a call runs, and only then fetches a
//! Notion token, which goes to that child alone in NOTION_TOKEN. The section (root page, the Meetings database) has
//! no secret.

use serde_json::{json, Value};
use std::path::Path;
use std::process::Command;
use tauri::{AppHandle, Manager, State};

pub const OPS: &[&str] = &["status", "setup", "run", "off"];

/// The "pacenote" section of the mirror's config: Pacenote's root page and the chosen Meetings database.
pub fn section(root: Option<String>, meetings_db: &str) -> Value {
    let mut dbs = serde_json::Map::new();
    if !meetings_db.trim().is_empty() {
        dbs.insert("meetings".into(), json!(meetings_db.trim()));
    }
    let mut o = json!({ "databases": dbs });
    if let Some(r) = root.filter(|r| !r.is_empty()) {
        o["root_page_id"] = json!(r);
    }
    o
}

pub fn cmd(python: &Path, root: &Path, data: &Path, op: &str, busy: bool, token: Option<&str>) -> Command {
    let mut c = crate::history::module_cmd(python, root, data, "livetips_m0.notion_mirror");
    c.args([op, "--data"]).arg(data);
    if busy {
        c.arg("--busy");
    }
    c.env_remove("NOTION_TOKEN");
    if let Some(t) = token {
        c.env("NOTION_TOKEN", t);
    }
    c
}

fn step(core: &crate::sidecar::Core, data: &Path, op: &str, busy: bool, with_token: bool) -> Result<Value, String> {
    let token = if with_token { Some(crate::notion::token_now(&core.python, &core.root, data)?.0) } else { None };
    let req = json!({ "section": section(crate::notion::root_page(), &crate::notion::load(data).meetings_db) });
    crate::gcal::run_core(cmd(&core.python, &core.root, data, op, busy, token.as_deref()), &req, |_| {})
}

/// Settings > Notion > Local copy: status, setup (find the databases, then a full run), run (Run now), off.
#[tauri::command]
pub async fn pn_notion_mirror(app: AppHandle, bundled: State<'_, crate::Bundled>, op: String) -> Result<Value, String> {
    if !OPS.contains(&op.as_str()) {
        return Err("Unknown step".into());
    }
    let bundled = bundled.0.clone();
    let busy = call_running(&app);
    tauri::async_runtime::spawn_blocking(move || {
        let core = crate::sidecar::probe_here(bundled)?;
        let data = crate::gcal::data_dir()?;
        if busy && (op == "setup" || op == "run") {
            return Err("notion_mirror_busy".into());
        }
        step(&core, &data, &op, false, op == "setup" || op == "run")
    })
    .await
    .map_err(|e| e.to_string())?
}

fn call_running(app: &AppHandle) -> bool {
    app.try_state::<crate::Call>().map(|c| c.0.lock().map(|g| g.is_some()).unwrap_or(true)).unwrap_or(false)
}

/// The schedule: every 10 minutes, a tick; when it is due, the token and the run.
pub fn start_timer(app: AppHandle) {
    std::thread::spawn(move || loop {
        std::thread::sleep(std::time::Duration::from_secs(600));
        let Some(b) = app.try_state::<crate::Bundled>().map(|b| b.0.clone()) else { continue };
        let (Ok(core), Ok(data)) = (crate::sidecar::probe_here(b), crate::gcal::data_dir()) else { continue };
        if !data.join("notion-mirror").join("mirror.config.json").is_file() {
            continue;
        }
        let busy = call_running(&app);
        match step(&core, &data, "tick", busy, false) {
            Ok(v) if v["due"].as_bool() == Some(true) && !call_running(&app) => {
                let r = step(&core, &data, "run", false, true);
                crate::tips::log_window(&data, &format!("notion mirror: {}", r.map(|v| v["health"].to_string()).unwrap_or_else(|e| e)));
            }
            _ => {}
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_section_has_no_secret_and_skips_empty_ids() {
        assert_eq!(section(None, " "), json!({"databases": {}}));
        assert_eq!(section(Some("root-1".into()), "0123456789abcdef0123456789abcdef"),
                   json!({"databases": {"meetings": "0123456789abcdef0123456789abcdef"}, "root_page_id": "root-1"}));
    }

    #[test]
    fn the_token_goes_only_to_the_child_that_runs() {
        let c = cmd(Path::new("py"), Path::new("C:/core"), Path::new("C:/data"), "run", false, Some("secret_x"));
        let envs: Vec<_> = c.get_envs().filter(|(k, _)| *k == "NOTION_TOKEN").map(|(_, v)| v.map(|v| v.to_os_string())).collect();
        assert_eq!(envs.last().cloned().flatten().unwrap(), "secret_x");
        let args: Vec<String> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert!(args.ends_with(&["run".into(), "--data".into(), "C:/data".into()]) && !args.iter().any(|a| a.contains("secret")));
        let t = cmd(Path::new("py"), Path::new("C:/core"), Path::new("C:/data"), "tick", true, None);
        assert!(t.get_envs().any(|(k, v)| k == "NOTION_TOKEN" && v.is_none()));
        assert!(t.get_args().any(|a| a == "--busy"));
    }
}
