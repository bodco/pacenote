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
    let patch = json!(patch.as_object().map(|o| o.iter().filter(|(k, _)| setup_key(k))
        .map(|(k, v)| (k.clone(), v.clone())).collect::<serde_json::Map<_, _>>()).unwrap_or_default());
    let b = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || run(b, folder, args, source, Some(patch))).await.map_err(|e| e.to_string())?
}

/// The settings keys a setup may change (the Mac's NotionTasksSettings and CRMTasksSettings); the core checks types.
pub const SETUP_KEYS: [&str; 28] = [
    "enabled", "database", "databaseName", "whose", "whoseName", "periodDays", "personProperty", "personId", "personName",
    "conditions", "tickProperty", "tickType", "tickValue", "dueProperty", "projectProperty", "projectType", "projectMap",
    "workspaceProperty", "workspaceType", "workspaceMap", "sourceProperty", "autoAdd", "queueId", "queueName", "type",
    "priority", "dueDays", "destination",
];

/// True when a setup patch key may pass to the core.
pub fn setup_key(k: &str) -> bool {
    SETUP_KEYS.contains(&k)
}

// ---------------------------------------------------------------- E4 part 2: livetips_m0.task_flow

const FLOW_OPS: [&str; 9] = ["choices", "add", "after_call", "undo_adds", "item", "call_payload", "call_action", "tracker", "new_task"];

/// One step of the core's task_flow, its arguments checked here (ids, ops, sources, a project slug, the language).
pub struct Flow<'a> {
    pub op: &'a str,
    pub source: &'a str,
    pub id: &'a str,
    pub action: &'a str,
    pub file: Option<&'a Path>,
    pub folder: Option<&'a Path>,
    pub portal: &'a str,
    pub project: &'a str,
    pub lang: &'a str,
    pub notion_on: bool,
}

impl<'a> Flow<'a> {
    pub fn new(op: &'a str) -> Self {
        Flow { op, source: "", id: "", action: "", file: None, folder: None, portal: "", project: "", lang: "en", notion_on: false }
    }
}

pub fn flow_args(f: &Flow, data: &Path) -> Result<Vec<String>, String> {
    if !FLOW_OPS.contains(&f.op) {
        return Err("Unknown task action".into());
    }
    let mut a = vec![f.op.to_string(), "--data".into(), data.display().to_string(), "--lang".into(), if f.lang == "uk" { "uk" } else { "en" }.into()];
    if !f.source.is_empty() {
        if !SOURCES.contains(&f.source) {
            return Err("Unknown source".into());
        }
        a.extend(["--source".into(), f.source.into()]);
    }
    if !f.id.is_empty() {
        let id = f.id.strip_prefix("hs-").unwrap_or(f.id);
        clean_id(id)?;
        a.extend(["--id".into(), f.id.into()]);
    }
    if !f.action.is_empty() {
        if !["done", "reopen", "drop", "tick", "untick", "remove"].contains(&f.action) {
            return Err("Unknown task action".into());
        }
        a.extend(["--op".into(), f.action.into()]);
    }
    if let Some(p) = f.file {
        a.extend(["--file".into(), p.display().to_string()]);
    }
    if let Some(p) = f.folder {
        a.extend(["--folder".into(), p.display().to_string()]);
    }
    if !f.portal.is_empty() {
        a.extend(["--portal".into(), f.portal.chars().filter(|c| c.is_ascii_digit()).take(20).collect()]);
    }
    if !f.project.is_empty() {
        if !f.project.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_') || f.project.len() > 80 {
            return Err("Which project?".into());
        }
        a.extend(["--project".into(), f.project.into()]);
    }
    if f.notion_on {
        a.push("--notion-on".into());
    }
    Ok(a)
}

/// The core's task_flow with the token and the key on stdin (only what the step needs), plus `extra` fields.
pub fn flow(core: &crate::sidecar::Core, data: &Path, args: &[String], source: &str, extra: Value) -> Result<Value, String> {
    let mut req = request(core, data, source, None);
    if let (Some(r), Some(e)) = (req.as_object_mut(), extra.as_object()) {
        for (k, v) in e {
            r.insert(k.clone(), v.clone());
        }
    }
    let refs: Vec<&str> = args.iter().map(String::as_str).collect();
    crate::gcal::run_core(crate::gcal::module_cmd(&core.python, &core.root, data, "livetips_m0.task_flow", &refs), &req, |_| {})
}

fn flow_here(bundled: Option<PathBuf>, f: Flow, source: &str, extra: Value) -> Result<Value, String> {
    let core = crate::sidecar::probe_here(bundled)?;
    let data = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
    let args = flow_args(&f, &data)?;
    flow(&core, &data, &args, source, extra)
}

/// The window's language for the core's words (status names, the "From the call" line).
fn lang() -> String {
    crate::ui_lang()
}

/// Settings > Notion > Tasks and Settings > HubSpot > Tasks: the properties, options, people and related pages of the
/// database, or the queues, types and priorities of the HubSpot account.
#[tauri::command]
pub async fn pn_task_choices(bundled: tauri::State<'_, crate::Bundled>, source: String) -> Result<Value, String> {
    let b = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut f = Flow::new("choices");
        f.source = &source;
        flow_here(b, f, &source, json!({}))
    }).await.map_err(|e| e.to_string())?
}

/// Add to Notion tasks or Add to HubSpot tasks on a register item owned by me (On you, the Tracker, the call page).
#[tauri::command]
pub async fn pn_task_add(app: tauri::AppHandle, bundled: tauri::State<'_, crate::Bundled>, source: String, id: String) -> Result<Value, String> {
    let folder = crate::project_dir(&app).map(|p| p.join("live")).ok();
    let b = bundled.0.clone();
    let l = lang();
    tauri::async_runtime::spawn_blocking(move || {
        let mut f = Flow::new("add");
        (f.source, f.id, f.folder, f.lang) = (&source, &id, folder.as_deref(), &l);
        flow_here(b, f, &source, json!({}))
    }).await.map_err(|e| e.to_string())?
}

/// A tick ("done", "reopen") or Remove ("drop") on a register item, linked to a task or not, in the list or not.
/// A plan that keeps writing to Notion closed: the item alone changes, as the Mac does with a linked Notion page.
#[tauri::command]
pub async fn pn_task_item(app: tauri::AppHandle, bundled: tauri::State<'_, crate::Bundled>, id: String, op: String) -> Result<Value, String> {
    if !["done", "reopen", "drop"].contains(&op.as_str()) {
        return Err("Unknown task action".into());
    }
    let folder = crate::project_dir(&app).map(|p| p.join("live")).ok();
    let (b, version) = (bundled.0.clone(), app.package_info().version.to_string());
    tauri::async_runtime::spawn_blocking(move || {
        let mut f = Flow::new("item");
        (f.id, f.action, f.folder) = (&id, &op, folder.as_deref());
        let core = crate::sidecar::probe_here(b)?;
        let data = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
        let args = flow_args(&f, &data)?;
        flow(&core, &data, &args, write_source(&core, &data, &version), json!({}))
    }).await.map_err(|e| e.to_string())?
}

/// The after-call toast's Undo: the pages or tasks the automatic add made for that call.
#[tauri::command]
pub async fn pn_task_undo_adds(bundled: tauri::State<'_, crate::Bundled>, source: String, file: String, ids: Vec<String>, portal: Option<String>) -> Result<Value, String> {
    let md = PathBuf::from(&file);
    if !md.is_absolute() || md.extension().and_then(|e| e.to_str()) != Some("md") {
        return Err("Which call?".into());
    }
    let ids: Vec<String> = ids.into_iter().filter(|i| clean_id(i).is_ok()).take(50).collect();
    let b = bundled.0.clone();
    let portal = portal.unwrap_or_default();
    tauri::async_runtime::spawn_blocking(move || {
        let mut f = Flow::new("undo_adds");
        (f.source, f.file, f.portal) = (&source, Some(md.as_path()), &portal);
        flow_here(b, f, &source, json!({ "ids": ids }))
    }).await.map_err(|e| e.to_string())?
}

/// The Tracker's rows (local items, the Notion copy when Notion is connected, the HubSpot tasks).
#[tauri::command]
pub async fn pn_tracker(bundled: tauri::State<'_, crate::Bundled>) -> Result<Value, String> {
    let b = bundled.0.clone();
    let l = lang();
    tauri::async_runtime::spawn_blocking(move || {
        let core = crate::sidecar::probe_here(b)?;
        let data = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
        let mut f = Flow::new("tracker");
        f.lang = &l;
        f.notion_on = crate::notion::token_now(&core.python, &core.root, &data).is_ok();
        let args = flow_args(&f, &data)?;
        let refs: Vec<&str> = args.iter().map(String::as_str).collect();
        crate::gcal::run_core(crate::gcal::module_cmd(&core.python, &core.root, &data, "livetips_m0.task_flow", &refs), &json!({}), |_| {})
    }).await.map_err(|e| e.to_string())?
}

/// Tracker > New task: an item of mine in the project's register.
#[tauri::command]
pub async fn pn_tracker_new(bundled: tauri::State<'_, crate::Bundled>, project: String, text: String) -> Result<Value, String> {
    let b = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let core = crate::sidecar::probe_here(b)?;
        let data = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
        let mut f = Flow::new("new_task");
        f.project = &project;
        let args = flow_args(&f, &data)?;
        let refs: Vec<&str> = args.iter().map(String::as_str).collect();
        let t: String = text.chars().filter(|c| !c.is_control()).take(200).collect();
        crate::gcal::run_core(crate::gcal::module_cmd(&core.python, &core.root, &data, "livetips_m0.task_flow", &refs), &json!({ "text": t }), |_| {})
    }).await.map_err(|e| e.to_string())?
}

/// Parity G3, the page's `moduleState(rights, "notion", "write")` (src/gate.ts): true when the plan lets Pacenote write
/// to Notion. Without a checked record nothing is closed.
pub fn notion_write_open(rights: &Value) -> bool {
    let Some(levels) = rights["levels"].as_object() else { return true };
    let ranks: Vec<&str> = rights["ranks"]["notion"].as_array().map(|a| a.iter().filter_map(Value::as_str).collect()).unwrap_or_default();
    let have = levels.get("notion").and_then(Value::as_str).unwrap_or(if rights["ranks"].is_object() { "off" } else { "write" });
    let rank = |l: &str| ranks.iter().position(|r| *r == l).unwrap_or(0);
    have != "off" && (have == "write" || rank(have) >= rank("write"))
}

/// What a write without the page may reach: "both", or "hubspot" when the plan keeps writing to Notion closed. Then
/// the core gets no Notion token and writes nothing there. The rights are the signed ones on this PC, no network.
fn write_source(core: &crate::sidecar::Core, data: &Path, version: &str) -> &'static str {
    let r = crate::account::run(&core.python, &core.root, data, &crate::line::current(), version, &json!({ "op": "rights" }));
    if r.map_or(true, |a| notion_write_open(&a["rights"])) { "both" } else { "hubspot" }
}

/// True when the PM turned on an automatic add after a call (notionTasks.autoAdd, crm.tasks.autoAdd): both are off
/// by default, as on the Mac; with both off nothing runs, not even a token read.
pub fn auto_add_on(settings: &Value) -> bool {
    settings["notionTasks"]["autoAdd"].as_bool() == Some(true) || settings["crm"]["tasks"]["autoAdd"].as_bool() == Some(true)
}

/// rules/notion-tasks.yaml and rules/hubspot-tasks.yaml > after_call: 40 s after the call (NotionAutoAdd.afterCall),
/// on a thread of its own; the main window gets `pn://tasks-added` with what was made, for the toast and its Undo.
pub fn after_call(app: &tauri::AppHandle, data: &Path, md: &Path) {
    let st: Value = std::fs::read(data.join("settings.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or(Value::Null);
    if !auto_add_on(&st) {
        return;
    }
    use tauri::{Emitter, Manager};
    let (app, data, md) = (app.clone(), data.to_path_buf(), md.to_path_buf());
    let bundled = app.try_state::<crate::Bundled>().and_then(|b| b.0.clone());
    let version = app.package_info().version.to_string();
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_secs(40));
        let l = lang();
        let r = crate::sidecar::probe_here(bundled).and_then(|core| {
            let mut f = Flow::new("after_call");
            (f.file, f.lang) = (Some(md.as_path()), &l);
            let args = flow_args(&f, &data)?;
            flow(&core, &data, &args, write_source(&core, &data, &version), json!({}))
        });
        match r {
            Ok(v) => {
                crate::tips::log_window(&data, &format!("tasks after the call: notion {}, hubspot {}",
                    v["notion"].as_array().map_or(0, |a| a.len()), v["hubspot"].as_array().map_or(0, |a| a.len())));
                let _ = app.emit("pn://tasks-added", json!({ "file": md.display().to_string(), "result": v }));
            }
            Err(e) => crate::tips::log_window(&data, &format!("tasks after the call: {e}")),
        }
    });
}

/// The call window's On me groups (Prompter's `LiveTips.setOnYou`), from the core's call_payload.
pub fn onyou_js(v: &Value) -> Option<String> {
    v.get("payload").filter(|p| p.is_object()).map(|p| format!("window.LiveTips && LiveTips.setOnYou({p})"))
}

/// Every 10 s of a call (NotionTasks.callPayload on the tips window's timer): the groups, read from the caches; the
/// caches are synced first when the last sync is older than 5 minutes (HubSpotTasks.merge's refresh).
pub fn call_tick(core: &crate::sidecar::Core, data: &Path, md: &Path, sync: bool) -> Option<String> {
    if sync {
        let folder = md.parent().map(Path::to_path_buf).unwrap_or_default();
        if let Ok(args) = args_for("sync", data, &folder, "both", "", "", "") {
            let refs: Vec<&str> = args.iter().map(String::as_str).collect();
            let req = request(core, data, "both", None);
            let _ = crate::gcal::run_core(crate::gcal::module_cmd(&core.python, &core.root, data, "livetips_m0.task_sources", &refs), &req, |_| {});
        }
    }
    let l = lang();
    let mut f = Flow::new("call_payload");
    (f.file, f.lang) = (Some(md), &l);
    let args = flow_args(&f, data).ok()?;
    let refs: Vec<&str> = args.iter().map(String::as_str).collect();
    let v = crate::gcal::run_core(crate::gcal::module_cmd(&core.python, &core.root, data, "livetips_m0.task_flow", &refs), &json!({}), |_| {}).ok()?;
    onyou_js(&v)
}

/// A tick (`ext-tick`) or Remove (`onme-remove`) in the call window's On me, by id.
pub fn call_action(core: &crate::sidecar::Core, data: &Path, md: &Path, id: &str, op: &str) -> Result<Value, String> {
    let mut f = Flow::new("call_action");
    (f.file, f.id, f.action) = (Some(md), id, op);
    let args = flow_args(&f, data)?;
    flow(core, data, &args, "both", json!({}))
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
    fn the_flow_gets_checked_arguments_only() {
        let d = Path::new("C:/d");
        let mut f = Flow::new("call_action");
        (f.id, f.action, f.file) = ("hs-77", "tick", Some(Path::new("C:/p/live/a.md")));
        let a = flow_args(&f, d).unwrap();
        assert!(a.windows(2).any(|w| w == ["--id", "hs-77"]) && a.windows(2).any(|w| w == ["--op", "tick"]));
        let mut bad = Flow::new("call_action");
        bad.id = "hs-../x";
        assert!(flow_args(&bad, d).is_err());
        let mut bad = Flow::new("item");
        (bad.id, bad.action) = ("c-1", "delete");
        assert!(flow_args(&bad, d).is_err());
        assert!(flow_args(&Flow::new("rm"), d).is_err());
        let mut p = Flow::new("new_task");
        p.project = "atlas ; x";
        assert!(flow_args(&p, d).is_err());
        let mut t = Flow::new("tracker");
        (t.notion_on, t.lang) = (true, "uk");
        let a = flow_args(&t, d).unwrap();
        assert!(a.contains(&"--notion-on".to_string()) && a.windows(2).any(|w| w == ["--lang", "uk"]));
    }

    #[test]
    fn the_automatic_add_runs_only_with_a_switch_on() {
        assert!(!auto_add_on(&json!({})));
        assert!(!auto_add_on(&json!({"notionTasks": {"enabled": true}, "crm": {"tasks": {"enabled": true, "autoAdd": false}}})));
        assert!(auto_add_on(&json!({"notionTasks": {"autoAdd": true}})));
        assert!(auto_add_on(&json!({"crm": {"tasks": {"autoAdd": true}}})));
    }

    #[test]
    fn the_setup_keys_are_the_macs_and_the_page_push_is_set_on_you() {
        for k in ["personId", "conditions", "projectMap", "autoAdd", "queueId", "priority", "dueDays", "destination"] {
            assert!(setup_key(k), "{k}");
        }
        assert!(!setup_key("hubspot_key") && !setup_key("ownerId"));
        assert_eq!(onyou_js(&json!({"ok": true, "payload": {"open": []}})).unwrap(), r#"window.LiveTips && LiveTips.setOnYou({"open":[]})"#);
        assert!(onyou_js(&json!({"ok": false})).is_none());
    }

    #[test]
    fn a_plan_without_notion_write_keeps_the_token_back() {
        let r = |l: &str| json!({"levels": {"notion": l}, "ranks": {"notion": ["off", "read", "write"]}});
        assert!(notion_write_open(&r("write")));
        assert!(!notion_write_open(&r("read")) && !notion_write_open(&r("off")));
        assert!(!notion_write_open(&json!({"levels": {}, "ranks": {"notion": ["off", "read", "write"]}})));
        assert!(notion_write_open(&Value::Null) && notion_write_open(&json!({"levels": {}})));   // no checked record
    }

    #[test]
    fn only_hubspot_task_pages_open() {
        assert!(hubspot_url("https://app.hubspot.com/tasks/4711/view/all/task/5"));
        assert!(hubspot_url("https://app-eu1.hubspot.com/tasks/4711/view/all/task/5"));
        assert!(!hubspot_url("https://evil.example.com/tasks/"));
        assert!(!hubspot_url("http://app.hubspot.com/tasks/1"));
    }
}
