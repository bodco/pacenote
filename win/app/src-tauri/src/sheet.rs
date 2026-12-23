//! W13 (parity D5, D12, D6, D3, D2, B15): the Meeting Sheet, the projects, the brief's freshness and corrections, and
//! the one-call-per-meeting lock, all run by the core (`livetips_m0.sheetcall`, `projects`, `freshness`, `call_lock`).
//! This file only builds their command lines, keeps keys in the child's environment, and checks that a path the
//! window hands back is inside a registered project's calls folder.

use serde_json::Value;
use std::ffi::OsString;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

/// The sheetcall commands the window may run (anything else is refused before a process starts).
pub const SHEET_CMDS: &[&str] = &["draft", "find", "view", "edit", "version", "sameday", "site", "presets", "capture"];
pub const PROJECT_CMDS: &[&str] = &["list", "create", "use", "remove", "adopt", "default", "language"];

/// `python -m livetips_m0.<module> <args>` from <core>/spikes/m0 with no AI key in its environment.
pub fn core_cmd(python: &Path, core: &Path, data: &Path, module: &str, args: &[OsString]) -> Command {
    let mut c = Command::new(python);
    c.arg("-m").arg(format!("livetips_m0.{module}")).args(args).current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("CLAUDE_API")
        .env_remove("ANTHROPIC_API_KEY")
        .env_remove("ANTHROPIC_CUSTOM_HEADERS")
        .env("PYTHONDONTWRITEBYTECODE", "1");
    c
}

/// The AI route of a preparation, as the Windows client chooses it everywhere (tips::ai_route): the Claude API key
/// when there is one, else Claude Code on the person's Claude account.
pub fn route(key: Option<&str>) -> &'static str {
    crate::tips::ai_route(key)
}

/// A preparation (`sheetcall prepare`): the key only in this child's environment and only for the api route
/// (ANTHROPIC_API_KEY for `claude -p`, CLAUDE_API for the packed passes); progress on stdout, errors to
/// logs/sheet-build.log.
pub fn prepare_cmd(python: &Path, core: &Path, data: &Path, request: &Path, key: Option<&str>, claude: Option<&Path>) -> Result<Command, String> {
    fs::create_dir_all(data.join("logs")).map_err(|e| e.to_string())?;
    let log = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(data.join("logs").join("sheet-build.log"))
        .map_err(|e| format!("sheet-build.log: {e}"))?;
    let mut c = core_cmd(python, core, data, "sheetcall", &["prepare".into(), "--request".into(), request.as_os_str().to_owned()]);
    if let Some(k) = key.filter(|k| !k.is_empty()) {
        c.env("ANTHROPIC_API_KEY", k).env("CLAUDE_API", k);
    }
    if let Some(cli) = claude {
        c.env("LT_CLAUDE_CLI", cli);
    }
    c.env("LT_AI_JOB", "prep")
        .env("LT_AI_ROUTE", route(key))
        .env("LT_AI_AUTO", "0")
        .env("LT_AI_STATE", data.join("state").join("ai-state.json"))
        .env("LT_EVIDENCE_APPLY", "1"); // B16: the core adds project memory's keys (flag and uid) to the request
    c.stdout(Stdio::piped()).stderr(log);
    Ok(c)
}

/// The window's request as a file of the line's state folder (state/sheet/<name>.request.json).
pub fn write_request(data: &Path, name: &str, v: &Value) -> Result<PathBuf, String> {
    let dir = data.join("state").join("sheet");
    fs::create_dir_all(&dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    let safe: String = name.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-').collect();
    let p = dir.join(format!("{safe}.request.json"));
    fs::write(&p, serde_json::to_vec(v).map_err(|e| e.to_string())?).map_err(|e| format!("{}: {e}", p.display()))?;
    Ok(p)
}

/// Claude Code: on PATH (claude.exe, claude.cmd) or where its own installer puts it (%USERPROFILE%\.local\bin).
pub fn find_claude(path: Option<OsString>, home: Option<PathBuf>) -> Option<PathBuf> {
    crate::tips::find_claude_cli(path).or_else(|| {
        let p = home?.join(".local").join("bin").join("claude.exe");
        p.is_file().then_some(p)
    })
}

/// The projects the core keeps in <data>/projects.json: (slug, root) of each, and the current one's slug.
pub fn registry(data: &Path) -> (Vec<(String, PathBuf)>, Option<String>) {
    let v: Value = fs::read(data.join("projects.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    let list = v.get("projects").and_then(|x| x.as_array()).cloned().unwrap_or_default();
    let rows: Vec<(String, PathBuf)> = list
        .iter()
        .filter(|p| p.get("status").and_then(|s| s.as_str()) != Some("archived"))
        .filter_map(|p| {
            let slug = p.get("slug").and_then(|s| s.as_str())?.to_string();
            let root = p.get("root").and_then(|s| s.as_str()).filter(|r| !r.is_empty())?;
            Some((slug, PathBuf::from(root)))
        })
        .collect();
    let cur = v.get("lastUsed").and_then(|x| x.as_str()).and_then(|s| s.strip_prefix("project:")).map(str::to_string);
    (rows, cur)
}

/// The current project's folder, else the first project's, else None (the caller keeps Documents\<product>).
pub fn current_root(data: &Path) -> Option<PathBuf> {
    let (rows, cur) = registry(data);
    cur.and_then(|c| rows.iter().find(|(s, _)| *s == c).map(|(_, r)| r.clone())).or_else(|| rows.first().map(|(_, r)| r.clone()))
}

pub fn current_slug(data: &Path) -> Option<String> {
    let (rows, cur) = registry(data);
    cur.filter(|c| rows.iter().any(|(s, _)| s == c)).or_else(|| rows.first().map(|(s, _)| s.clone()))
}

fn inside(p: &Path, dir: &Path) -> bool {
    match (p.canonicalize(), dir.canonicalize()) {
        (Ok(p), Ok(d)) => p.starts_with(d),
        _ => false,
    }
}

/// A sheet or base the window hands back: under the live folder of one of the given project roots, with the
/// expected name (`prep-*.sheet.json` for a sheet, `prep-*` for a base), never with `..`.
pub fn valid_in(path: &str, roots: &[PathBuf], sheet: bool) -> bool {
    let p = PathBuf::from(path);
    let Some(name) = p.file_name().and_then(|n| n.to_str()) else { return false };
    if path.contains("..") || !name.starts_with("prep-") || (sheet && !name.ends_with(".sheet.json")) {
        return false;
    }
    let probe = if sheet { p.clone() } else { p.parent().map(Path::to_path_buf).unwrap_or_default() };
    roots.iter().any(|r| inside(&probe, &r.join("live")))
}

/// The window's prepare arguments made into the core's request: the project from the registry (never a path from
/// the window), the route and the CLI from this machine.
pub fn prepare_request(args: &Value, project: &(String, PathBuf), app_root: &Path, route: &str, has_key: bool, claude: Option<&Path>, others: &[PathBuf]) -> Value {
    let mut v = args.clone();
    let o = v.as_object_mut().expect("an object");
    o.insert("project".into(), serde_json::json!({"slug": project.0, "root": project.1, "name": project.1.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()}));
    o.insert("route".into(), route.into());
    o.insert("has_key".into(), has_key.into());
    o.insert("app_root".into(), app_root.display().to_string().into());
    o.insert("claude".into(), claude.map(|p| p.display().to_string()).unwrap_or_default().into());
    o.insert("other_roots".into(), others.iter().filter(|r| **r != project.1).map(|r| r.display().to_string()).collect::<Vec<_>>().into());
    o.remove("live");
    v
}

/// The core's progress line for the window (`{"progress": 0.4, "stage": "reading", ...}`), or None for the result.
pub fn progress_of(line: &str) -> Option<Value> {
    let v: Value = serde_json::from_str(line).ok()?;
    if v.get("prepared").is_some() {
        return None;
    }
    (v.get("stage").is_some() || v.get("progress").is_some()).then_some(v)
}

pub fn result_of(line: &str) -> Option<Value> {
    let v: Value = serde_json::from_str(line).ok()?;
    v.get("prepared")?.as_bool()?;
    Some(v)
}

/// `call_lock hold` for a meeting with a calendar event id: the child keeps the lock while its stdin is open.
pub fn lock_cmd(python: &Path, core: &Path, data: &Path, event_id: &str, holder: &str) -> Command {
    let mut c = core_cmd(python, core, data, "call_lock", &["hold".into(), "--support".into(), data.as_os_str().to_owned(), "--key".into(), event_id.into(), "--holder".into(), holder.into()]);
    c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
    c
}

/// The lock child's first line: Ok(()) when held, Err(holder name or None) when another app runs this meeting's call.
pub fn lock_answer(line: &str) -> Result<(), Option<String>> {
    let v: Value = serde_json::from_str(line).map_err(|_| None)?;
    if v.get("held").and_then(|x| x.as_bool()) == Some(true) {
        Ok(())
    } else {
        Err(v.get("holder").and_then(|x| x.as_str()).map(str::to_string))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-sheet-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    fn envs(c: &Command) -> Vec<(String, Option<String>)> {
        c.get_envs().map(|(k, v)| (k.to_string_lossy().into_owned(), v.map(|v| v.to_string_lossy().into_owned()))).collect()
    }

    #[test]
    fn the_key_goes_only_to_the_api_route_and_never_on_the_command_line() {
        let data = tmp("cmd");
        let req = data.join("r.json");
        let c = prepare_cmd(Path::new("py.exe"), Path::new("C:/core"), &data, &req, Some("k-test"), None).unwrap();
        let args: Vec<String> = c.get_args().map(|s| s.to_string_lossy().into_owned()).collect();
        assert_eq!(&args[..3], ["-m", "livetips_m0.sheetcall", "prepare"]);
        assert!(!args.iter().any(|a| a.contains("k-test")));
        let e = envs(&c);
        assert!(e.contains(&("ANTHROPIC_API_KEY".into(), Some("k-test".into()))) && e.contains(&("LT_AI_ROUTE".into(), Some("api".into()))));
        let code = prepare_cmd(Path::new("py.exe"), Path::new("C:/core"), &data, &req, None, Some(Path::new("C:/bin/claude.exe"))).unwrap();
        let e = envs(&code);
        assert!(e.contains(&("ANTHROPIC_API_KEY".into(), None)) && e.contains(&("CLAUDE_API".into(), None)));
        assert!(e.contains(&("LT_AI_ROUTE".into(), Some("code".into()))) && e.contains(&("LT_CLAUDE_CLI".into(), Some("C:/bin/claude.exe".into()))));
        let one = core_cmd(Path::new("py.exe"), Path::new("C:/core"), &data, "projects", &["list".into()]);
        assert!(envs(&one).contains(&("ANTHROPIC_API_KEY".into(), None)));
    }

    #[test]
    fn the_registry_names_the_current_project() {
        let data = tmp("reg");
        assert_eq!(current_root(&data), None);
        fs::write(data.join("projects.json"), json!({"projects": [
            {"name": "A", "slug": "a", "root": "C:/p/a"}, {"name": "B", "slug": "b", "root": "C:/p/b"},
            {"name": "Old", "slug": "old", "root": "C:/p/old", "status": "archived"}, {"name": "N", "slug": "n", "root": ""}],
            "lastUsed": "project:b"}).to_string()).unwrap();
        assert_eq!(current_root(&data), Some(PathBuf::from("C:/p/b")));
        assert_eq!(registry(&data).0.len(), 2);
        fs::write(data.join("projects.json"), json!({"projects": [{"name": "A", "slug": "a", "root": "C:/p/a"}], "lastUsed": "project:gone"}).to_string()).unwrap();
        assert_eq!((current_root(&data), current_slug(&data)), (Some(PathBuf::from("C:/p/a")), Some("a".into())));
    }

    #[test]
    fn only_sheets_inside_a_projects_live_folder_are_taken() {
        let root = tmp("valid");
        let work = root.join("live").join("2026-12-18-sync").join(".work");
        fs::create_dir_all(&work).unwrap();
        let sheet = work.join("prep-2026-12-18-0900-sync.sheet.json");
        fs::write(&sheet, "{}").unwrap();
        let roots = vec![root.clone()];
        assert!(valid_in(&sheet.display().to_string(), &roots, true));
        assert!(!valid_in(&work.join("x.sheet.json").display().to_string(), &roots, true));
        assert!(!valid_in(&format!("{}/../prep-a.sheet.json", work.display()), &roots, true));
        let elsewhere = tmp("valid-else");
        fs::write(elsewhere.join("prep-a.sheet.json"), "{}").unwrap();
        assert!(!valid_in(&elsewhere.join("prep-a.sheet.json").display().to_string(), &roots, true));
        assert!(valid_in(&root.join("live").join("2026-12-18-sync").join("prep-2026-12-18-0900-sync").display().to_string(), &roots, false));
    }

    #[test]
    fn the_request_takes_the_project_from_the_registry() {
        let args = json!({"title": "Sync", "project": {"root": "C:/evil"}, "live": {"transcript": "x"}});
        let p = ("acme".to_string(), PathBuf::from("C:/p/acme"));
        let r = prepare_request(&args, &p, Path::new("C:/data"), "code", false, None, &[PathBuf::from("C:/p/acme"), PathBuf::from("C:/p/other")]);
        assert_eq!(r["project"]["root"], json!("C:/p/acme"));
        assert_eq!((r["route"].as_str(), r["has_key"].as_bool()), (Some("code"), Some(false)));
        assert!(r.get("live").is_none(), "the live call's files come from the shell, not the window");
        assert_eq!(r["other_roots"], json!(["C:/p/other"]));
    }

    #[test]
    fn lines_and_lock_answers() {
        assert!(progress_of(r#"{"progress": 0.4, "stage": "reading"}"#).is_some());
        assert!(progress_of(r#"{"prepared": true}"#).is_none() && result_of(r#"{"prepared": false, "error": "x"}"#).is_some());
        assert!(progress_of("noise").is_none());
        assert_eq!(lock_answer(r#"{"held": true, "locked": true}"#), Ok(()));
        assert_eq!(lock_answer(r#"{"held": false, "holder": "Teams"}"#), Err(Some("Teams".into())));
        assert_eq!(lock_answer(r#"{"held": false, "holder": null}"#), Err(None));
        assert_eq!(lock_answer(""), Err(None));
    }

    #[test]
    fn claude_from_its_installer_folder() {
        let home = tmp("home");
        assert_eq!(find_claude(None, Some(home.clone())), None);
        fs::create_dir_all(home.join(".local").join("bin")).unwrap();
        fs::write(home.join(".local").join("bin").join("claude.exe"), "").unwrap();
        assert_eq!(find_claude(None, Some(home.clone())), Some(home.join(".local").join("bin").join("claude.exe")));
    }
}
