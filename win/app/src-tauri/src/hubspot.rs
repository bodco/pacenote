//! F4: HubSpot. The logic is the core's `livetips_m0.hubspot`; this file only keeps the Service key in Credential
//! Manager (`<credentialTarget>/hubspot`), hands it to the core on stdin (or to the preparation's child in
//! PN_HUBSPOT), and keeps the portal's name in `<data>/state/hubspot.json` (no secret).

use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use tauri::AppHandle;

pub fn key_target(cred: &str) -> String {
    format!("{cred}/hubspot")
}

fn state_path(data: &Path) -> PathBuf {
    data.join("state").join("hubspot.json")
}

#[cfg(windows)]
fn get(t: &str) -> Option<String> {
    crate::secret::get(t).ok().flatten()
}
#[cfg(not(windows))]
fn get(_t: &str) -> Option<String> {
    None
}
#[cfg(windows)]
fn set(t: &str, v: &str) -> Result<(), String> {
    crate::secret::set(t, &crate::line::current().product_name, v)
}
#[cfg(not(windows))]
fn set(_t: &str, _v: &str) -> Result<(), String> {
    Ok(())
}
#[cfg(windows)]
fn del(t: &str) -> Result<(), String> {
    crate::secret::delete(t)
}
#[cfg(not(windows))]
fn del(_t: &str) -> Result<(), String> {
    Ok(())
}

fn key() -> Option<String> {
    get(&key_target(&crate::line::current().credential_target)).filter(|k| !k.trim().is_empty())
}

/// The saved key for a core step's stdin (E4: the task sources), never an argument or a log.
pub fn key_now() -> Option<String> {
    key()
}

/// The env value of the preparation's child: the key as JSON, only while HubSpot is connected.
pub fn prepare_env() -> Option<String> {
    key().map(|k| json!({ "key": k }).to_string())
}

/// The ops the call page may run, with the arguments the core takes; anything else is refused.
pub fn args_for(op: &str, md: &str, extra: &Value) -> Result<Vec<String>, String> {
    let s = |k: &str| extra.get(k).and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
    let plain = |v: &str| v.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_');
    let mut a: Vec<String> = vec![op.into()];
    match op {
        "view" | "undo" => a.extend(["--md".into(), md.into()]),
        "plan" | "apply" => {
            a.extend(["--md".into(), md.into()]);
            let f = s("follow_up");
            if !f.is_empty() {
                a.extend(["--follow-up".into(), f.chars().take(250).collect()]);
            }
            let due = s("due");
            if !due.is_empty() {
                if due.len() != 10 || !due.chars().all(|c| c.is_ascii_digit() || c == '-') {
                    return Err("hubspot_bad_date".into());
                }
                a.extend(["--due".into(), due]);
            }
            if op == "apply" {
                let rows: Vec<String> = extra.get("rows").and_then(|r| r.as_array()).into_iter().flatten()
                    .filter_map(|r| r.as_str()).filter(|r| ["note", "call", "deal", "task"].contains(r)).map(String::from).collect();
                if rows.is_empty() {
                    return Err("hubspot_no_rows".into());
                }
                a.extend(["--rows".into(), rows.join(",")]);
                if extra.get("transcript").and_then(|b| b.as_bool()) == Some(true) {
                    a.push("--transcript".into());
                }
            }
        }
        "link" => {
            a.extend(["--md".into(), md.into()]);
            let c = s("contact");
            if !c.is_empty() {
                if !plain(&c) {
                    return Err("hubspot_bad_id".into());
                }
                a.extend(["--contact".into(), c]);
            }
            let emails: Vec<String> = extra.get("emails").and_then(|r| r.as_array()).into_iter().flatten()
                .filter_map(|e| e.as_str()).filter(|e| e.contains('@') && !e.contains(',') && e.len() < 200).map(String::from).collect();
            if !emails.is_empty() {
                a.extend(["--emails".into(), emails.join(",")]);
            }
        }
        "search" => a.extend(["--q".into(), s("q").chars().take(100).collect()]),
        _ => return Err("hubspot_bad_op".into()),
    }
    Ok(a)
}

/// The PM's own domains (the connected Google accounts, free mail left out): never a client company.
pub fn own_domains(emails: &[String]) -> String {
    let free = ["gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "icloud.com", "yahoo.com"];
    let mut out: Vec<String> = Vec::new();
    for e in emails {
        if let Some((_, d)) = e.rsplit_once('@') {
            let d = d.trim().to_lowercase();
            if !d.is_empty() && !free.contains(&d.as_str()) && !out.contains(&d) {
                out.push(d);
            }
        }
    }
    out.join(",")
}

fn run(core: &crate::sidecar::Core, data: &Path, args: &[String], with_key: bool) -> Result<Value, String> {
    let refs: Vec<&str> = args.iter().map(|s| s.as_str()).collect();
    let input = if with_key {
        json!({ "key": key().ok_or("hubspot_not_connected")? })
    } else {
        json!({})
    };
    let mut cmd = crate::gcal::module_cmd(&core.python, &core.root, data, "livetips_m0.hubspot", &refs);
    let mine: Vec<String> = crate::gcal::load(data).into_iter().map(|a| a.email).collect();
    cmd.env("PN_OWN_DOMAINS", own_domains(&mine));
    crate::gcal::run_core(cmd, &input, |_| {})
}

/// W15 (C11, PB-6 4.4 HubSpot): one step of Delete call (`livetips_m0.call_delete_hubspot`): "plan" (no key; says
/// whether HubSpot is connected), "call" the Call, "extras" the notes and tasks made from the call (the key on stdin).
/// A failed step is an error, so the call page keeps everything for Retry.
pub fn delete_step(core: &crate::sidecar::Core, data: &Path, op: &str, md: &Path) -> Result<Value, String> {
    if !["plan", "call", "extras"].contains(&op) {
        return Err("Unknown step".into());
    }
    let md = md.display().to_string();
    let k = key();
    let input = match (op, &k) {
        ("plan", _) => json!({}),
        (_, Some(k)) => json!({ "key": k }),
        (_, None) => return Err("HubSpot is not connected".into()),
    };
    let cmd = crate::gcal::module_cmd(&core.python, &core.root, data, "livetips_m0.call_delete_hubspot", &[op, "--md", &md]);
    let mut v = crate::gcal::run_core(cmd, &input, |_| {})?;
    if v.get("ok").and_then(Value::as_bool) != Some(true) {
        return Err(v.get("error").and_then(Value::as_str).unwrap_or("HubSpot did not answer").to_string());
    }
    if op == "plan" {
        v["connected"] = json!(k.is_some());
    }
    Ok(v)
}

/// Settings > Integrations > HubSpot: connected or not, and the portal's name.
#[tauri::command]
pub fn pn_hubspot_status() -> Result<Value, String> {
    let data = crate::gcal::data_dir()?;
    let st: Value = std::fs::read(state_path(&data)).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or(json!({}));
    Ok(json!({ "connected": key().is_some(), "portal": st.get("portal").cloned().unwrap_or(json!("")),
               "portal_id": st.get("portal_id").cloned().unwrap_or(json!("")), "user": st.get("user").cloned().unwrap_or(json!("")) }))
}

/// Connect: the pasted Service key is checked with HubSpot first, then kept in Credential Manager.
#[tauri::command]
pub async fn pn_hubspot_connect(bundled: tauri::State<'_, crate::Bundled>, key: String) -> Result<Value, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let k = key.trim().to_string();
        if k.is_empty() || k.len() > 400 || k.chars().any(|c| c.is_whitespace()) {
            return Err("hubspot_bad_key".into());
        }
        let core = crate::sidecar::probe_here(bundled)?;
        let data = crate::gcal::data_dir()?;
        let r = crate::gcal::run_core(crate::gcal::module_cmd(&core.python, &core.root, &data, "livetips_m0.hubspot", &["test"]),
                                      &json!({ "key": k }), |_| {})?;
        if r.get("ok").and_then(|b| b.as_bool()) != Some(true) {
            return Ok(r);
        }
        set(&key_target(&crate::line::current().credential_target), &k)?;
        std::fs::create_dir_all(data.join("state")).map_err(|e| e.to_string())?;
        let st = json!({ "portal": r.get("portal"), "portal_id": r.get("portal_id"), "user": r.get("user") });
        std::fs::write(state_path(&data), st.to_string()).map_err(|e| e.to_string())?;
        Ok(r)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Test again with the saved key (the portal and the user).
#[tauri::command]
pub async fn pn_hubspot_test(bundled: tauri::State<'_, crate::Bundled>) -> Result<Value, String> {
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let core = crate::sidecar::probe_here(bundled)?;
        let data = crate::gcal::data_dir()?;
        run(&core, &data, &["test".into()], true)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Disconnect: the key leaves Credential Manager; the calls' links and logs stay with the calls.
#[tauri::command]
pub fn pn_hubspot_disconnect() -> Result<(), String> {
    let data = crate::gcal::data_dir()?;
    del(&key_target(&crate::line::current().credential_target))?;
    let _ = std::fs::remove_file(state_path(&data));
    Ok(())
}

/// The call page's Update HubSpot: view, plan (no key), link, search, apply, undo (with the key).
#[tauri::command]
pub async fn pn_hubspot_call(app: AppHandle, bundled: tauri::State<'_, crate::Bundled>, id: String, op: String,
                             extra: Option<Value>) -> Result<Value, String> {
    let md = crate::calls::for_change(&crate::project_dir(&app)?, &id, !["view", "plan", "search"].contains(&op.as_str()))?; // G8 (M2)
    let bundled = bundled.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let args = args_for(&op, &md.display().to_string(), &extra.unwrap_or(json!({})))?;
        let core = crate::sidecar::probe_here(bundled)?;
        let data = crate::gcal::data_dir()?;
        run(&core, &data, &args, !matches!(op.as_str(), "view" | "plan"))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn key_lives_under_the_line_target() {
        assert_eq!(key_target("Pacenote Dev"), "Pacenote Dev/hubspot");
    }

    #[test]
    fn apply_takes_only_known_rows_and_a_real_date() {
        let a = args_for("apply", "C:/x.md", &json!({"rows": ["note", "evil", "call"], "due": "2026-12-24", "transcript": true})).unwrap();
        assert_eq!(a, vec!["apply", "--md", "C:/x.md", "--due", "2026-12-24", "--rows", "note,call", "--transcript"]);
        assert_eq!(args_for("apply", "m", &json!({"rows": ["evil"]})).unwrap_err(), "hubspot_no_rows");
        assert_eq!(args_for("plan", "m", &json!({"due": "tomorrow"})).unwrap_err(), "hubspot_bad_date");
    }

    #[test]
    fn link_checks_ids_and_emails() {
        let a = args_for("link", "m", &json!({"contact": "P1", "emails": ["emily@northwind.example", "bad", "a,b@x.example"]})).unwrap();
        assert_eq!(a, vec!["link", "--md", "m", "--contact", "P1", "--emails", "emily@northwind.example"]);
        assert_eq!(args_for("link", "m", &json!({"contact": "1 --rows"})).unwrap_err(), "hubspot_bad_id");
    }

    #[test]
    fn own_domains_skip_free_mail() {
        let v = vec!["mike@pacenote.example".to_string(), "mike@gmail.com".into(), "emily@Pacenote.example".into(), "bad".into()];
        assert_eq!(own_domains(&v), "pacenote.example");
    }

    #[test]
    fn delete_steps_are_only_the_three() {
        let core = crate::sidecar::Core { python: "py".into(), root: "r".into(), source: "test" };
        assert_eq!(delete_step(&core, Path::new("d"), "undo", Path::new("x.md")).unwrap_err(), "Unknown step");
    }

    #[test]
    fn unknown_ops_are_refused() {
        assert_eq!(args_for("test", "m", &json!({})).unwrap_err(), "hubspot_bad_op");
        assert_eq!(args_for("search", "m", &json!({"q": "Emily"})).unwrap(), vec!["search", "--q", "Emily"]);
    }
}
