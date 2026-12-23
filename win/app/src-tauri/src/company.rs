//! G4: the Company playbook's copy on this PC (the Mac's CompanyPlaybookSync and CompanyPlaybook.sidecarBlock). The
//! sync itself is the core's `livetips_m0.company_sync` (never during a call: it checks call-active.json before every
//! request); here are its hourly run, the sign-out that removes every copy, and the call's `company_playbook` block.
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

pub const MODULE: &str = "livetips_m0.company_sync";
pub const SYNC_EVERY_S: u64 = 3600;
const FIRST_AFTER_S: u64 = 90;

/// CompanyPlaybook.key: only ASCII letters, digits, "-" and "_", at most 64.
pub fn key(org: &str) -> String {
    org.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-' || *c == '_').take(64).collect()
}

fn has_files(d: &Path) -> bool {
    std::fs::read_dir(d)
        .map(|it| it.flatten().any(|e| {
            let n = e.file_name().to_string_lossy().to_string();
            !n.starts_with('.') && n != "README.md"
        }))
        .unwrap_or(false)
}

fn same_path(a: &str, b: &str) -> bool {
    let n = |s: &str| s.replace('/', "\\").trim_end_matches('\\').to_lowercase();
    !a.is_empty() && n(a) == n(b)
}

/// The organization of a call's playbook: where the project's calls go (its linked organization project's
/// organization, else its own), else the one new calls went to when the account was last read.
pub fn org_for(data: &Path, project_dir: &str) -> String {
    let reg: Value = std::fs::read(data.join("projects.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    let home = reg["projects"].as_array().into_iter().flatten()
        .find(|p| same_path(p["root"].as_str().unwrap_or(""), project_dir))
        .map(|p| {
            let s = |k: &str| p[k].as_str().unwrap_or("").to_string();
            if !s("orgProjectID").is_empty() && !s("orgProjectOrg").is_empty() { s("orgProjectOrg") } else { s("orgID") }
        })
        .unwrap_or_default();
    if !key(&home).is_empty() {
        return home;
    }
    let last: Value = std::fs::read(data.join("company").join(".sync").join("last-default.json")).ok()
        .and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    last["org"].as_str().unwrap_or("").to_string()
}

/// The call's `company_playbook` config; None when the organization has no copy here or its copy is empty (then
/// nothing changes for the call: no no-evidence rule, no playbook card).
pub fn block(data: &Path, project_dir: &str) -> Option<Value> {
    let k = key(&org_for(data, project_dir));
    if k.is_empty() {
        return None;
    }
    let d = data.join("company").join(&k);
    has_files(&d).then(|| json!({ "dir": d.display().to_string(), "org": k }))
}

/// The hourly sync while the app runs (the first one shortly after start); a call in progress is the core's to skip.
pub fn start_worker(python: PathBuf, core: PathBuf, data: PathBuf, version: String) {
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_secs(FIRST_AFTER_S));
        loop {
            match crate::server::run(&python, &core, &data, &crate::line::current(), &version, MODULE, "sync", &json!({})) {
                Ok(v) if v["ok"] == json!(true) || v["signed_in"] == json!(false) => {}
                Ok(v) => crate::tips::log_window(&data, &format!("company playbook: {}", v["error"].as_str().unwrap_or("not synced"))),
                Err(e) => crate::tips::log_window(&data, &format!("company playbook: {e}")),
            }
            std::thread::sleep(std::time::Duration::from_secs(SYNC_EVERY_S));
        }
    });
}

/// Signed out: no organization's playbook stays on this PC (its copies and their sync state, nothing else).
pub fn signed_out(data: &Path) {
    let dir = data.join("company");
    if dir.exists() {
        if let Err(e) = std::fs::remove_dir_all(&dir) {
            crate::tips::log_window(data, &format!("company playbook: not removed at sign-out: {e}"));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_call_gets_the_playbook_of_its_projects_organization_or_the_last_default() {
        let d = std::env::temp_dir().join(format!("pn-company-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(d.join("company").join(".sync")).unwrap();
        std::fs::write(d.join("projects.json"), json!({"projects": [
            {"root": "C:\\work\\nw", "orgID": "org-a", "orgProjectID": "op-1", "orgProjectOrg": "org-b"},
            {"root": "C:/work/solo", "orgID": "org-a"}]}).to_string()).unwrap();
        std::fs::write(d.join("company").join(".sync").join("last-default.json"), r#"{"org": "org-p"}"#).unwrap();
        assert_eq!(org_for(&d, "c:/work/nw/"), "org-b");
        assert_eq!(org_for(&d, "C:\\work\\solo"), "org-a");
        assert_eq!(org_for(&d, ""), "org-p");
        assert_eq!(block(&d, "C:/work/solo"), None);           // no copy here
        std::fs::create_dir_all(d.join("company").join("org-a")).unwrap();
        std::fs::write(d.join("company").join("org-a").join("README.md"), "x").unwrap();
        assert_eq!(block(&d, "C:/work/solo"), None);           // an empty playbook is no playbook
        std::fs::write(d.join("company").join("org-a").join("Rates-it.md"), "# Rates").unwrap();
        assert_eq!(block(&d, "C:/work/solo").unwrap()["org"], json!("org-a"));
        assert_eq!(key("../org a"), "orga");
        let _ = std::fs::remove_dir_all(&d);
    }
}
