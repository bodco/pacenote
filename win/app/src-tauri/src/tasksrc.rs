//! Parity E4: the PM's Notion and HubSpot tasks in Home's On you, as on the Mac (NotionTasks.swift, HubSpotTasks.swift,
//! rules/notion-tasks.yaml, rules/hubspot-tasks.yaml). The core's `livetips_m0.task_sources` reads, ticks and removes;
//! this shell only hands it the Notion token (`notion::token_now`) and the HubSpot key (Credential Manager) on stdin,
//! never in an argument or a log. Nothing is written to Notion or HubSpot without the PM's click.
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

const SOURCES: [&str; 2] = ["notion", "hubspot"];
const OPS: [&str; 4] = ["tick", "untick", "remove", "restore"];

/// A task id as Notion (a UUID) or HubSpot (digits) gives it; anything else is refused before the core runs.
pub fn clean_id(s: &str) -> Result<String, String> {
    let ok = !s.is_empty() && s.len() <= 64 && s.chars().all(|c| c.is_ascii_alphanumeric() || c == '-');
    if ok { Ok(s.to_string()) } else { Err("Which task?".into()) }
}

/// The status a task had before a tick (Undo writes it back): a Notion option name or a HubSpot status.
pub fn clean_value(s: &str) -> String {
    s.chars().filter(|c| !c.is_control()).take(100).collect()
}

/// The arguments of one core step.
pub fn args_for(op: &str, data: &Path, folder: &Path, source: &str, id: &str, value: &str, portal: &str) -> Result<Vec<String>, String> {
    let mut a = vec![op.to_string(), "--data".into(), data.display().to_string(), "--folder".into(), folder.display().to_string()];
    match op {
        "view" | "sync" => {
            if source != "both" && !SOURCES.contains(&source) {
                return Err("Unknown source".into());
            }
            a.extend(["--source".into(), source.to_string()]);
        }
        "setup" => {
            if !SOURCES.contains(&source) {
                return Err("Unknown source".into());
            }
            a.extend(["--source".into(), source.to_string()]);
        }
        _ => {
            if !SOURCES.contains(&source) || !OPS.contains(&op) {
                return Err("Unknown task action".into());
            }
            a = vec!["act".into(), "--data".into(), data.display().to_string(), "--folder".into(), folder.display().to_string(),
                     "--source".into(), source.to_string(), "--op".into(), op.to_string(), "--id".into(), clean_id(id)?];
            if !value.is_empty() {
                a.extend(["--value".into(), clean_value(value)]);
            }
            if !portal.is_empty() {
                a.extend(["--portal".into(), portal.chars().filter(|c| c.is_ascii_digit()).take(20).collect()]);
            }
        }
    }
    Ok(a)
}

/// A HubSpot task page: the app host of its data region, nothing else.
pub fn hubspot_url(url: &str) -> bool {
    ["https://app.hubspot.com/tasks/", "https://app-eu1.hubspot.com/tasks/"].iter().any(|p| url.starts_with(p))
        && !url.chars().any(|c| c.is_whitespace() || c == '"')
}

/// The emails the Matching owner is looked up by (the connected Google accounts), as the Mac's ownerAuto does.
fn emails(data: &Path) -> Vec<String> {
    crate::gcal::load(data).into_iter().map(|a| a.email).take(10).collect()
}

/// What the core gets on stdin: the token and the key only for the service the step needs.
fn request(core: &crate::sidecar::Core, data: &Path, source: &str, patch: Option<Value>) -> Value {
    let mut r = json!({});
    if source != "hubspot" {
        if let Ok((tok, _)) = crate::notion::token_now(&core.python, &core.root, data) {
            r["notion_token"] = json!(tok);
        }
    }
    if source != "notion" {
        if let Some(k) = crate::hubspot::key_now() {
            r["hubspot_key"] = json!(k);
        }
        r["emails"] = json!(emails(data));
    }
    if let Some(p) = patch {
        r["patch"] = p;
    }
    r
}

fn run(bundled: Option<PathBuf>, _folder: PathBuf, args: Vec<String>, source: String, patch: Option<Value>) -> Result<Value, String> {
    let core = crate::sidecar::probe_here(bundled)?;
    let data = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
    let req = if args[0] == "view" { json!({}) } else { request(&core, &data, &source, patch) };
    let refs: Vec<&str> = args.iter().map(String::as_str).collect();
    crate::gcal::run_core(crate::gcal::module_cmd(&core.python, &core.root, &data, "livetips_m0.task_sources", &refs), &req, |_| {})
}

/// On you's tasks: `view` from the caches (no request), `sync` asks Notion and HubSpot (every 5 minutes while Home is open).
#[tauri::command]
pub async fn pn_tasks(app: tauri::AppHandle, bundled: tauri::State<'_, crate::Bundled>, op: String, source: Option<String>) -> Result<Value, String> {
    if op != "view" && op != "sync" {
        return Err("Unknown task action".into());
    }
    let source = source.unwrap_or_else(|| "both".into());
    let data = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
    let folder = crate::project_dir(&app)?.join("live");
    let args = args_for(&op, &data, &folder, &source, "", "", "")?;
    let b = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || run(b, folder, args, source, None)).await.map_err(|e| e.to_string())?
}

/// A tick, its Undo (untick), Remove and its Undo (restore, Notion only) on one task.
/// Parity G3: the Mac lets a Notion tick through only when `ModuleGate.allow("notion", "write")`; the page asks
/// `src/taskrows.ts` > `writeAllowed` before it calls this.
#[tauri::command]
pub async fn pn_task_act(app: tauri::AppHandle, bundled: tauri::State<'_, crate::Bundled>, source: String, op: String, id: String,
                         value: Option<String>, portal: Option<String>) -> Result<Value, String> {
    let data = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
    let folder = crate::project_dir(&app)?.join("live");
    let args = args_for(&op, &data, &folder, &source, &id, &value.unwrap_or_default(), &portal.unwrap_or_default())?;
    let b = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || run(b, folder, args, source, None)).await.map_err(|e| e.to_string())?
}

/// Settings > Notion > Tasks and Settings > HubSpot > Tasks: on, off, the database (Notion) or whose tasks (HubSpot).
#[tauri::command]
pub async fn pn_tasks_setup(app: tauri::AppHandle, bundled: tauri::State<'_, crate::Bundled>, source: String, patch: Value) -> Result<Value, String> {
    let data = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
    let folder = crate::project_dir(&app)?.join("live");
    let args = args_for("setup", &data, &folder, &source, "", "", "")?;
    let keep = ["enabled", "database", "databaseName", "whose", "periodDays"];
    let patch = json!(patch.as_object().map(|o| o.iter().filter(|(k, _)| keep.contains(&k.as_str()))
        .map(|(k, v)| (k.clone(), v.clone())).collect::<serde_json::Map<_, _>>()).unwrap_or_default());
    let b = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || run(b, folder, args, source, Some(patch))).await.map_err(|e| e.to_string())?
}

/// Open in Notion or Open in HubSpot.
#[tauri::command]
pub fn pn_task_open(url: String) -> Result<(), String> {
    if !(crate::notion::page_url(&url) || hubspot_url(&url)) {
        return Err("not a task page".into());
    }
    crate::gcal::open_url(&url)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ids_and_values_are_cleaned() {
        assert_eq!(clean_id("1a2b-3c").unwrap(), "1a2b-3c");
        assert!(clean_id("").is_err() && clean_id("../x").is_err() && clean_id("a b").is_err());
        assert!(clean_id(&"9".repeat(65)).is_err());
        assert_eq!(clean_value("In\nprogress"), "Inprogress");
    }

    #[test]
    fn the_core_gets_one_known_action() {
        let (d, f) = (Path::new("C:/d"), Path::new("C:/p/live"));
        let a = args_for("tick", d, f, "notion", "p1", "In progress", "").unwrap();
        assert_eq!(a[0], "act");
        assert!(a.windows(2).any(|w| w == ["--op", "tick"]) && a.windows(2).any(|w| w == ["--value", "In progress"]));
        let h = args_for("untick", d, f, "hubspot", "5", "NOT_STARTED", "47x11").unwrap();
        assert!(h.windows(2).any(|w| w == ["--portal", "4711"]));
        assert!(args_for("delete", d, f, "notion", "p1", "", "").is_err());
        assert!(args_for("tick", d, f, "jira", "p1", "", "").is_err());
        assert!(args_for("tick", d, f, "notion", "x y", "", "").is_err());
        assert_eq!(args_for("sync", d, f, "both", "", "", "").unwrap()[0], "sync");
        assert!(args_for("setup", d, f, "both", "", "", "").is_err());
    }

    #[test]
    fn only_hubspot_task_pages_open() {
        assert!(hubspot_url("https://app.hubspot.com/tasks/4711/view/all/task/5"));
        assert!(hubspot_url("https://app-eu1.hubspot.com/tasks/4711/view/all/task/5"));
        assert!(!hubspot_url("https://evil.example.com/tasks/"));
        assert!(!hubspot_url("http://app.hubspot.com/tasks/1"));
    }
}
