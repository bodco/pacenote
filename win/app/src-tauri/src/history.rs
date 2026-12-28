//! Home and history, slice 3 (W10): the call page, the search over the calls and the follow-up email draft. The shell
//! only runs the core's one-shots and passes their JSON on; the reading and the matching live in the core
//! (`livetips_m0.call_history`, `livetips_m0.followup`). The page names a call by its id from `pn_calls_list`, never a path.

use serde_json::Value;
use std::path::Path;
use std::process::Command;

/// A search shorter than this is not sent to the core (the core matches words of 3 letters or more).
pub const MIN_QUERY: usize = 3;
pub const MAX_QUERY: usize = 200;
/// Windows hands a mailto link to the mail app through the shell; past about 2000 characters it is cut or refused.
pub const MAX_MAILTO: usize = 1900;

/// W15: a core one-shot with no key in its environment (files in, JSON out).
pub fn module_cmd(python: &Path, core: &Path, data: &Path, module: &str) -> Command {
    let mut c = one_shot(python, core, data, module);
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY");
    c
}

fn one_shot(python: &Path, core: &Path, data: &Path, module: &str) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", module]).current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env("PYTHONDONTWRITEBYTECODE", "1");
    c
}

/// `python -m livetips_m0.call_history page --md <transcript>`: files in, JSON out, no key in its environment.
pub fn page_cmd(python: &Path, core: &Path, data: &Path, md: &Path) -> Command {
    let mut c = one_shot(python, core, data, "livetips_m0.call_history");
    c.args(["page", "--md"]).arg(md).env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY");
    c
}

/// `python -m livetips_m0.call_history search --root <project> --q <words>`: no key, nothing sent. `also` adds the
/// project's folder in the temporary workspace (G8, M2), where its calls wait for the upload.
pub fn search_cmd(python: &Path, core: &Path, data: &Path, project: &Path, q: &str, also: &[std::path::PathBuf]) -> Command {
    let mut c = one_shot(python, core, data, "livetips_m0.call_history");
    c.args(["search", "--root"]).arg(project).args(["--q", q, "--k", "20"]).env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY");
    for a in also {
        c.arg("--also").arg(a);
    }
    c
}

/// `python -m livetips_m0.followup --md <transcript>` on Sonnet (the Mac's default), the key in the child's
/// environment only; without a key it goes through Claude Code (route `code`, as the tips engine and the notes). Nothing is sent by email: the window shows the draft to edit, copy or open in the mail app.
#[allow(dead_code)]
pub fn followup_cmd(python: &Path, core: &Path, data: &Path, md: &Path, key: Option<&str>) -> Command {
    let mut c = one_shot(python, core, data, "livetips_m0.followup");
    c.arg("--md").arg(md).args(["--lang", "auto", "--model", "claude-sonnet-5-5"])
        .env_remove("ANTHROPIC_API_KEY")
        .env("LT_AI_JOB", "after")
        .env("LT_AI_AUTO", "0")
        .env("LT_AI_STAGE", "followup")
        .env("LT_AI_STATE", data.join("state").join("ai-state.json"));
    crate::tips::ai_env(&mut c, key);
    c
}

/// The search words as the core gets them: trimmed, one line, at most MAX_QUERY characters; None when too short.
pub fn query(q: &str) -> Option<String> {
    let q: String = q.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(MAX_QUERY).collect();
    (q.chars().count() >= MIN_QUERY).then_some(q)
}

/// The last JSON object a one-shot printed. `{"ok": false, "error"}` becomes the error; no JSON is an error too.
pub fn result(stdout: &str, stderr: &str) -> Result<Value, String> {
    let v: Value = stdout
        .lines()
        .rev()
        .find_map(|l| serde_json::from_str::<Value>(l.trim()).ok().filter(|v| v.is_object()))
        .ok_or_else(|| {
            let tail: String = stderr.lines().rev().take(3).collect::<Vec<_>>().join(" | ");
            if tail.is_empty() { "The engine gave no answer".to_string() } else { tail }
        })?;
    if v.get("ok").and_then(|x| x.as_bool()) == Some(false) {
        return Err(v.get("error").and_then(|x| x.as_str()).unwrap_or("The engine could not do it").to_string());
    }
    Ok(v)
}

fn encode(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for b in s.bytes() {
        if b.is_ascii_alphanumeric() || b"-_.~".contains(&b) {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

/// `mailto:?subject=...&body=...` for the mail app. A body too long for a link is left out (the window says to paste
/// it: it was copied first). Returns the link and whether the body is in it.
pub fn mailto(subject: &str, body: &str) -> (String, bool) {
    let head = format!("mailto:?subject={}", encode(subject));
    let full = format!("{head}&body={}", encode(&body.replace("\r\n", "\n").replace('\n', "\r\n")));
    if full.len() <= MAX_MAILTO {
        (full, true)
    } else {
        (head, false)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_last_json_line_is_the_answer_and_ok_false_is_an_error() {
        let v = result("noise\n{\"ok\":true,\"hits\":[]}\n", "").unwrap();
        assert_eq!(v["hits"], serde_json::json!([]));
        assert_eq!(result("{\"ok\":false,\"error\":\"transcript_missing\"}", "").unwrap_err(), "transcript_missing");
        assert_eq!(result("", "").unwrap_err(), "The engine gave no answer");
        assert!(result("", "Traceback\nModuleNotFoundError: x").unwrap_err().contains("ModuleNotFoundError"));
        assert!(result("[1,2]", "").is_err(), "an array is not an answer");
    }

    #[test]
    fn a_search_is_one_trimmed_line_of_three_letters_or_more() {
        assert_eq!(query("  budget \n march "), Some("budget march".into()));
        assert_eq!(query("ab"), None);
        assert_eq!(query("   "), None);
        assert_eq!(query(&"x".repeat(500)).unwrap().len(), MAX_QUERY);
        assert_eq!(query("бюджет"), Some("бюджет".into()));
    }

    #[test]
    fn the_mail_link_carries_subject_and_body_or_only_the_subject() {
        let (u, with_body) = mailto("Next steps & dates", "Hi Mike,\nthe plan.");
        assert!(with_body);
        assert_eq!(u, "mailto:?subject=Next%20steps%20%26%20dates&body=Hi%20Mike%2C%0D%0Athe%20plan.");
        let (u, with_body) = mailto("Long", &"word ".repeat(1000));
        assert!(!with_body);
        assert_eq!(u, "mailto:?subject=Long");
        let (u, _) = mailto("Привіт", "");
        assert!(u.starts_with("mailto:?subject=%D0%9F"));
    }

    #[test]
    fn the_one_shots_carry_no_key_except_the_follow_up() {
        let (py, core, data, md) = (Path::new("py.exe"), Path::new("C:\\core"), Path::new("C:\\data"), Path::new("C:\\p\\a.md"));
        let env = |c: &Command, k: &str| c.get_envs().find(|(n, _)| *n == k).map(|(_, v)| v.map(|v| v.to_owned()));
        let page = page_cmd(py, core, data, md);
        assert_eq!(env(&page, "CLAUDE_API"), Some(None), "removed, not passed");
        let args: Vec<_> = page.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(args, ["-m", "livetips_m0.call_history", "page", "--md", "C:\\p\\a.md"]);
        let s = search_cmd(py, core, data, Path::new("C:\\p"), "budget", &[]);
        let args: Vec<_> = s.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(args, ["-m", "livetips_m0.call_history", "search", "--root", "C:\\p", "--q", "budget", "--k", "20"]);
        let s = search_cmd(py, core, data, Path::new("C:\\p"), "budget", &[std::path::PathBuf::from("C:\\d\\workspace\\u1")]);
        let args: Vec<_> = s.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(&args[args.len() - 2..], ["--also", "C:\\d\\workspace\\u1"]);
        let f = followup_cmd(py, core, data, md, Some("k"));
        assert_eq!(env(&f, "CLAUDE_API"), Some(Some("k".into())));
        assert_eq!(env(&f, "LT_AI_ROUTE"), Some(Some("api".into())));
        assert_eq!(env(&f, "ANTHROPIC_API_KEY"), Some(None));
        let f = followup_cmd(py, core, data, md, None);
        assert_eq!(env(&f, "LT_AI_ROUTE"), Some(Some("code".into())), "no key: the follow-up goes through Claude Code");
        assert_eq!(env(&f, "CLAUDE_API"), Some(None));
    }
}
