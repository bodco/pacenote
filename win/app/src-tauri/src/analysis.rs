//! C13 (PB-15 A7, A9): the call analysis job of a call, through the core's `livetips_m0.call_analysis_run`. A click on
//! the call page (`view`, `run`, `delete`) or the run after every call (`auto`, CallAnalysisService.afterCall): the
//! core checks the person's switch (`analysisAuto` in settings.json, else the default of the last `/v1/me` of the
//! person signed in now, `state/me-analysis.json`), skips a call that has a run, and keeps one run of a call at a time.
//! The AI is the person's own: the Claude key or Claude Code (`aijobs`).

use serde_json::Value;
use std::path::Path;
use std::process::Command;

pub const OPS: &[&str] = &["view", "run", "delete", "auto"];
/// The core module of the job.
pub const MODULE: &str = "livetips_m0.call_analysis_run";

/// The id of the person signed in now, from the saved session (never sent anywhere: it only picks the cache of
/// `/v1/me` that belongs to them). Empty when signed out.
pub fn session_user(saved: Option<&str>) -> String {
    saved
        .and_then(|s| serde_json::from_str::<Value>(s).ok())
        .and_then(|v| v.get("user_id").and_then(|u| u.as_str()).map(|u| u.to_lowercase()))
        .filter(|u| u.chars().all(|c| c.is_ascii_alphanumeric() || c == '-') && u.len() <= 64)
        .unwrap_or_default()
}

/// The preset a page may ask for: a rules key, at most 40 characters.
pub fn preset(p: Option<String>) -> String {
    p.unwrap_or_default().chars().filter(|c| c.is_ascii_alphanumeric() || *c == '_').take(40).collect()
}

/// The job's arguments after `-m livetips_m0.call_analysis_run`.
pub fn args(op: &str, md: &Path, state: &Path, preset: &str, user: &str) -> Vec<String> {
    let mut a = vec![op.to_string(), "--md".into(), md.display().to_string(), "--state".into(), state.display().to_string()];
    if !preset.is_empty() && op == "run" {
        a.push("--preset".into());
        a.push(preset.into());
    }
    if !user.is_empty() && (op == "auto" || op == "view") {
        a.push("--user".into());
        a.push(user.into());
    }
    a
}

/// `run` and `auto` ask the AI; `view` and `delete` never do.
pub fn asks(op: &str) -> bool {
    op == "run" || op == "auto"
}

/// The run after a call: nothing without an AI to ask (no key and no Claude Code), never during a call (the shell
/// calls it after the notes). Its outcome goes to the log only.
pub fn after_call(python: &Path, core: &Path, data: &Path, md: &Path, credential_target: &str) -> Option<Value> {
    let key = crate::aijobs::key_or_code(credential_target).ok()?;
    #[cfg(windows)]
    let saved = crate::secret::get(&crate::account::session_target(credential_target)).ok().flatten();
    #[cfg(not(windows))]
    let saved: Option<String> = None;
    let user = session_user(saved.as_deref());
    let mut c: Command = crate::aijobs::command(python, core, data, MODULE, key.as_deref(), "after", "call_analysis");
    c.args(args("auto", md, &data.join("state"), "", &user));
    let out = c.output().ok()?;
    let line = String::from_utf8_lossy(&out.stdout).lines().rev().find(|l| l.starts_with('{'))?.to_string();
    serde_json::from_str(&line).ok()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_session_gives_only_a_plain_user_id() {
        assert_eq!(session_user(Some(r#"{"refresh_token":"r","user_id":"U-1"}"#)), "u-1");
        assert_eq!(session_user(Some(r#"{"refresh_token":"r"}"#)), "");
        assert_eq!(session_user(Some(r#"{"user_id":"../x"}"#)), "");
        assert_eq!(session_user(Some("not json")), "");
        assert_eq!(session_user(None), "");
    }

    #[test]
    fn the_job_gets_its_preset_only_on_a_run_and_the_user_only_where_it_reads_the_switch() {
        let md = Path::new("C:/calls/a.md");
        let st = Path::new("C:/data/state");
        let a = args("run", md, st, "support", "u1");
        assert!(a.contains(&"--preset".to_string()) && !a.contains(&"--user".to_string()));
        let a = args("auto", md, st, "support", "u1");
        assert!(!a.contains(&"--preset".to_string()) && a.ends_with(&["--user".to_string(), "u1".to_string()]));
        assert!(!args("delete", md, st, "x", "u1").contains(&"--user".to_string()));
        assert_eq!(preset(Some("sales; rm".into())), "salesrm");
        assert!(asks("auto") && asks("run") && !asks("view") && !asks("delete"));
        assert!(OPS.contains(&"delete") && !OPS.contains(&"remove"));
    }
}
