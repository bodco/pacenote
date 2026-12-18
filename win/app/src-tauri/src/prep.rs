//! A call's preparation before the call (W8, parity D3/D6), the Windows counterpart of PrepRunner on the Mac when it
//! has the Claude API key and no Claude Code: the core's `python -m livetips_m0.prepcall prepare` builds the Mac's
//! packed request and runs `livetips_m0.apiprep`; the brief, cards and facts land in the call's own folder
//! (<project>/live/<date>-<slug>/prep-<date-time>-<slug>.*). At the call's start `prepcall adopt` copies the chosen
//! preparation next to the transcript, where the recorder and the tips engine read it (CallEngine.adoptPrep).

use serde::Serialize;
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

#[derive(Debug, Clone, Default, serde::Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PrepArgs {
    pub title: String,
    pub me_lang: String,
    #[serde(default)]
    pub other_langs: Vec<String>,
    /// What the PM knows about the call (goal, people, links), as the Mac's Start call context field.
    #[serde(default)]
    pub context: String,
}

/// What the window shows after a preparation: the brief's text and the base the call adopts.
#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct Prepared {
    pub title: String,
    pub base: String,
    pub brief: String,
    pub cost_usd: Option<f64>,
}

/// One progress line of the core (`{"stage": "model", "pass_": "brief", "step": 1, "steps": 4}`), for the window.
#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct Step {
    pub stage: String,
    pub pass: Option<String>,
    pub step: Option<u64>,
    pub steps: Option<u64>,
}

pub fn step_of(line: &str) -> Option<Step> {
    let v: Value = serde_json::from_str(line).ok()?;
    let stage = v.get("stage")?.as_str()?.to_string();
    Some(Step {
        stage,
        pass: v.get("pass_").and_then(|x| x.as_str()).map(str::to_string),
        step: v.get("step").and_then(|x| x.as_u64()),
        steps: v.get("steps").and_then(|x| x.as_u64()),
    })
}

/// The core's last line: `{"prepared": true, "base": ..., "brief": <path>}` or `{"prepared": false, "error": ...}`.
pub fn result_of(line: &str) -> Option<Value> {
    let v: Value = serde_json::from_str(line).ok()?;
    v.get("prepared")?.as_bool()?;
    Some(v)
}

fn langs(a: &PrepArgs) -> String {
    let mut out: Vec<String> = vec![];
    for l in std::iter::once(&a.me_lang).chain(a.other_langs.iter()) {
        let l = l.trim().to_ascii_lowercase();
        if (2..=3).contains(&l.len()) && l.chars().all(|c| c.is_ascii_lowercase()) && !out.contains(&l) {
            out.push(l);
        }
    }
    if out.is_empty() {
        out.push("en".into());
    }
    out.join(",")
}

/// `python -m livetips_m0.prepcall prepare ...` from <core>/spikes/m0, the key in the child's environment only
/// (CLAUDE_API, as the tips engine gets it), the context in a file of the line's state folder, errors to logs/prep.log.
pub fn command(python: &Path, core: &Path, data: &Path, project: &Path, a: &PrepArgs, key: &str) -> Result<Command, String> {
    let title = a.title.trim();
    if title.is_empty() {
        return Err("Give the call a title".into());
    }
    let state = data.join("state");
    fs::create_dir_all(&state).map_err(|e| format!("{}: {e}", state.display()))?;
    fs::create_dir_all(data.join("logs")).map_err(|e| e.to_string())?;
    let ctx = state.join("prep-context.txt");
    fs::write(&ctx, a.context.as_bytes()).map_err(|e| format!("{}: {e}", ctx.display()))?;
    let log = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(data.join("logs").join("prep.log"))
        .map_err(|e| format!("prep.log: {e}"))?;
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.prepcall", "prepare", "--project"]).arg(project).arg("--title").arg(title)
        .arg("--langs").arg(langs(a)).arg("--skill").arg(core.join("skill")).arg("--state").arg(&state)
        .arg("--context-file").arg(&ctx)
        .current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env("CLAUDE_API", key)
        .env_remove("ANTHROPIC_API_KEY")
        .env_remove("ANTHROPIC_CUSTOM_HEADERS")
        .env("LT_AI_JOB", "prep")
        .env("LT_AI_ROUTE", "api")
        .env("LT_AI_AUTO", "0")
        .env("LT_AI_STATE", state.join("ai-state.json"))
        .env("PYTHONDONTWRITEBYTECODE", "1");
    c.stdout(Stdio::piped()).stderr(log);
    Ok(c)
}

/// `python -m livetips_m0.prepcall adopt --base <base> --transcript <md>`: the core copies the files, never over the call's own.
pub fn adopt_command(python: &Path, core: &Path, data: &Path, base: &str, md: &Path) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.prepcall", "adopt", "--base", base, "--transcript"]).arg(md)
        .current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").env("PYTHONDONTWRITEBYTECODE", "1");
    c.stdout(Stdio::null()).stderr(Stdio::null());
    c
}

fn inside(p: &Path, dir: &Path) -> bool {
    match (p.canonicalize(), dir.canonicalize()) {
        (Ok(p), Ok(d)) => p.starts_with(d),
        _ => false,
    }
}

/// A base the window may hand back to the shell: a prep-* name under the project's live folder.
pub fn valid_base(base: &str, project: &Path) -> bool {
    let b = PathBuf::from(base);
    let named = b.file_name().and_then(|n| n.to_str()).is_some_and(|n| n.starts_with("prep-") && !n.contains(".."));
    named && b.parent().is_some_and(|d| inside(d, &project.join("live")))
}

/// The brief's text from the core's result, only from a .brief.md under the project's live folder.
pub fn read_brief(path: &str, project: &Path) -> Result<String, String> {
    let p = PathBuf::from(path);
    if !path.ends_with(".brief.md") || !inside(&p, &project.join("live")) {
        return Err("The preparation's brief is not in the calls folder".into());
    }
    fs::read_to_string(&p).map_err(|e| format!("{}: {e}", p.display()))
}

/// The window's answer from the core's last line.
pub fn prepared(title: &str, res: &Value, project: &Path) -> Result<Prepared, String> {
    if res.get("prepared").and_then(|v| v.as_bool()) != Some(true) {
        return Err(res.get("error").and_then(|v| v.as_str()).unwrap_or("The preparation failed").to_string());
    }
    let base = res.get("base").and_then(|v| v.as_str()).unwrap_or("").to_string();
    if !valid_base(&base, project) {
        return Err("The preparation is not in the calls folder".into());
    }
    let brief = read_brief(res.get("brief").and_then(|v| v.as_str()).unwrap_or(""), project)?;
    Ok(Prepared { title: title.trim().to_string(), base, brief, cost_usd: res.get("cost_usd").and_then(|v| v.as_f64()) })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-prep-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn progress_and_result_lines_are_read() {
        let s = step_of(r#"{"stage": "model", "pass_": "brief", "step": 1, "steps": 4}"#).unwrap();
        assert_eq!((s.stage.as_str(), s.pass.as_deref(), s.step, s.steps), ("model", Some("brief"), Some(1), Some(4)));
        assert_eq!(step_of(r#"{"stage": "pack"}"#).unwrap().pass, None);
        assert!(step_of("not json").is_none() && step_of(r#"{"ok": true}"#).is_none());
        assert!(result_of(r#"{"prepared": false, "error": "x"}"#).is_some());
        assert!(result_of(r#"{"stage": "pack"}"#).is_none());
    }

    #[test]
    fn the_command_names_the_core_module_and_keeps_the_key_in_the_environment() {
        let data = tmp("cmd");
        let a = PrepArgs { title: " Weekly sync ".into(), me_lang: "UK".into(), other_langs: vec!["en".into(), "uk".into(), "x y".into()], context: "Mike".into() };
        let c = command(Path::new("py.exe"), Path::new("C:/core"), &data, Path::new("C:/calls"), &a, "k-test").unwrap();
        let args: Vec<String> = c.get_args().map(|s| s.to_string_lossy().into_owned()).collect();
        assert_eq!(&args[..3], ["-m", "livetips_m0.prepcall", "prepare"]);
        let at = |k: &str| args[args.iter().position(|x| x == k).unwrap() + 1].clone();
        assert_eq!(at("--title"), "Weekly sync");
        assert_eq!(at("--langs"), "uk,en");
        assert!(at("--skill").ends_with("skill"));
        assert!(!args.iter().any(|x| x.contains("k-test")), "the key is never an argument");
        let env: Vec<(String, Option<String>)> = c.get_envs().map(|(k, v)| (k.to_string_lossy().into_owned(), v.map(|v| v.to_string_lossy().into_owned()))).collect();
        assert!(env.contains(&("CLAUDE_API".into(), Some("k-test".into()))));
        assert!(env.contains(&("ANTHROPIC_API_KEY".into(), None)));
        assert_eq!(fs::read_to_string(data.join("state").join("prep-context.txt")).unwrap(), "Mike");
        let blank = PrepArgs { title: "  ".into(), me_lang: "en".into(), ..Default::default() };
        assert!(command(Path::new("py.exe"), Path::new("C:/core"), &data, Path::new("C:/calls"), &blank, "k").is_err());
    }

    #[test]
    fn only_a_prep_in_the_projects_live_folder_is_taken() {
        let project = tmp("base");
        let folder = project.join("live").join("2026-12-18-sync");
        fs::create_dir_all(folder.join(".work")).unwrap();
        let base = folder.join("prep-2026-12-18-0905-sync");
        fs::write(folder.join(".work").join("prep-2026-12-18-0905-sync.brief.md"), "# Live Brief: Sync").unwrap();
        let brief = folder.join(".work").join("prep-2026-12-18-0905-sync.brief.md");
        assert!(valid_base(&base.display().to_string(), &project));
        assert!(!valid_base(&folder.join("2026-12-18-0905-sync").display().to_string(), &project));
        let elsewhere = tmp("elsewhere");
        assert!(!valid_base(&elsewhere.join("prep-x").display().to_string(), &project));
        let res = json!({"prepared": true, "base": base.display().to_string(), "brief": brief.display().to_string(), "cost_usd": 0.12});
        let p = prepared(" Sync ", &res, &project).unwrap();
        assert_eq!((p.title.as_str(), p.brief.as_str(), p.cost_usd), ("Sync", "# Live Brief: Sync", Some(0.12)));
        let outside = elsewhere.join("x.brief.md");
        fs::write(&outside, "secret").unwrap();
        assert!(read_brief(&outside.display().to_string(), &project).is_err());
        assert!(read_brief(&folder.join("x.txt").display().to_string(), &project).is_err());
        assert_eq!(prepared("Sync", &json!({"prepared": false, "error": "No API key"}), &project).unwrap_err(), "No API key");
    }
}
