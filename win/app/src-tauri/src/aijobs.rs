//! W15: the core's one-shots that ask the AI outside a call (Ask about Pacenote, revise a follow-up, rewrite notes,
//! the quality judge, the call analysis, ask the calls in plain words). One way to build them: the line's Claude key in
//! the child's environment only, or Claude Code on the person's account without a key (route "code", as tips.rs does
//! for the call), the job and stage names the core's AI chain logs, never a key in an argument.

use std::path::Path;
use std::process::Command;

pub fn command(python: &Path, core: &Path, data: &Path, module: &str, key: Option<&str>, job: &str, stage: &str) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", module]).current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env("PYTHONDONTWRITEBYTECODE", "1")
        .env_remove("ANTHROPIC_API_KEY")
        .env("LT_AI_JOB", job)
        .env("LT_AI_AUTO", "0")
        .env("LT_AI_STAGE", stage)
        .env("LT_AI_STATE", data.join("state").join("ai-state.json"));
    crate::tips::ai_env(&mut c, key);
    c
}

/// The line's key, or None when Claude Code can stand in; an error when there is neither (nothing would answer).
pub fn key_or_code(identifier: &str) -> Result<Option<String>, String> {
    match crate::secret::get(&crate::secret::target(identifier))? {
        Some(k) => Ok(Some(k)),
        None if crate::tips::find_claude_cli(std::env::var_os("PATH")).is_some() => Ok(None),
        None => Err("No Claude key is saved and Claude Code is not installed".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn envs(c: &Command) -> std::collections::HashMap<String, Option<String>> {
        c.get_envs().map(|(k, v)| (k.to_string_lossy().into_owned(), v.map(|v| v.to_string_lossy().into_owned()))).collect()
    }

    #[test]
    fn a_key_goes_in_the_environment_only_and_no_key_means_claude_code() {
        let c = command(Path::new("py"), Path::new("C:\\core"), Path::new("C:\\d"), "livetips_m0.docs_ask", Some("sk-test"), "prep", "ask_about");
        let e = envs(&c);
        assert_eq!(e["CLAUDE_API"].as_deref(), Some("sk-test"));
        assert_eq!(e["LT_AI_ROUTE"].as_deref(), Some("api"));
        assert_eq!(e["LT_AI_JOB"].as_deref(), Some("prep"));
        assert!(!c.get_args().any(|a| a.to_string_lossy().contains("sk-test")));
        let c = command(Path::new("py"), Path::new("C:\\core"), Path::new("C:\\d"), "livetips_m0.docs_ask", None, "prep", "ask_about");
        let e = envs(&c);
        assert_eq!(e["LT_AI_ROUTE"].as_deref(), Some("code"));
        assert_eq!(e["CLAUDE_API"], None);
    }
}
