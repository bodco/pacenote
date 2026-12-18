//! W15: the tips window's actions past slice 1 (Prompter.swift `handleAction` on the Mac).
//!
//! - Ratings, card and On me edits, agenda states, Mark done, speaker names, hide and pin: the core's one-shot
//!   `livetips_m0.window_actions` writes the same files the Mac writes (inbox settings, `<stem>.edits.jsonl`,
//!   `edits.jsonl` for learning, `<stem>.cards.json`, `<stem>.actions.jsonl`, the commitments register).
//! - Questions in their own thread (`thread`) go to the inbox as ThreadInbox.line does; the engine's
//!   `<stem>.app.threads.jsonl` is pushed to the window (`addThreadEvents`).
//! - A source of an answer opens only when it is a web page or a file inside the call's project folder
//!   (ThreadSource.resolve).

use serde_json::{json, Value};
use std::io::Write;
use std::path::{Component, Path, PathBuf};
use std::process::{Command, Stdio};

/// The page's actions the core answers (window_actions.ACTIONS).
pub const CORE: &[&str] = &[
    "said", "rate", "edit", "onme-toggle", "onme-fix", "agenda-undo", "agenda", "commitment-done", "onme-mine", "name-speaker", "hide", "pin",
    "correct-context",
];

pub fn is_core(action: &str, item: &str) -> bool {
    CORE.contains(&action) || (action == "menu" && item == "clear-speakers")
}

/// What the one-shot gets on stdin: the message, the call's files and names, and the setup for learning records.
pub fn request(msg: &Value, status: &Value, start: &Value, version: &str, route: &str) -> Value {
    let s = |v: &Value, k: &str| v.get(k).and_then(|x| x.as_str()).unwrap_or("").to_string();
    let project = Path::new(&s(start, "project_dir")).file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let title = start.get("title").and_then(|x| x.as_str()).filter(|t| !t.trim().is_empty()).unwrap_or("Call");
    json!({
        "msg": msg,
        "call": {"file": s(status, "file"), "inbox": s(status, "inbox_file"), "title": title, "project": project,
                 "call_type": s(start, "call_kind")},
        "context": {"app_version": version, "route": {"tips": route, "after": route}, "platform": "windows"},
    })
}

pub fn command(python: &Path, core: &Path, data: &Path) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.window_actions"]).current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env("PYTHONDONTWRITEBYTECODE", "1").env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").stdin(Stdio::piped());
    c
}

/// Runs the one-shot with the request on stdin and gives its JSON answer.
pub fn run(mut c: Command, req: &Value) -> Result<Value, String> {
    let mut child = c.spawn().map_err(|e| format!("window_actions: {e}"))?;
    let _ = crate::job::adopt(&child);
    if let Some(mut i) = child.stdin.take() {
        i.write_all(req.to_string().as_bytes()).map_err(|e| e.to_string())?;
    }
    let o = child.wait_with_output().map_err(|e| e.to_string())?;
    crate::history::result(&String::from_utf8_lossy(&o.stdout), &String::from_utf8_lossy(&o.stderr))
}

/// Runs a core one-shot with `text` on its stdin (the export's edited Markdown) and gives its JSON answer.
pub fn run_text(mut c: Command, text: &str) -> Result<Value, String> {
    c.stdin(Stdio::piped());
    let mut child = c.spawn().map_err(|e| format!("cannot start the engine: {e}"))?;
    let _ = crate::job::adopt(&child);
    if let Some(mut i) = child.stdin.take() {
        i.write_all(text.as_bytes()).map_err(|e| e.to_string())?;
    }
    let o = child.wait_with_output().map_err(|e| e.to_string())?;
    crate::history::result(&String::from_utf8_lossy(&o.stdout), &String::from_utf8_lossy(&o.stderr))
}

/// ThreadInbox.line: {"t","kind":"thread","id","text","parent"}; None without an id or a text.
pub fn thread_line(t: &str, m: &Value) -> Option<String> {
    let id = m.get("id").and_then(|v| v.as_str()).map(str::trim).filter(|s| !s.is_empty() && s.len() <= 80)?;
    let text: String = m.get("text").and_then(|v| v.as_str()).map(str::trim).filter(|s| !s.is_empty())?.chars().take(2000).collect();
    let mut d = json!({"t": t, "kind": "thread", "id": id, "text": text});
    if let Some(p) = m.get("parent").and_then(|v| v.as_str()).map(str::trim).filter(|s| !s.is_empty()) {
        d["parent"] = json!(p);
    }
    Some(d.to_string())
}

/// The engine's thread events next to the tips file (ThreadInbox.threadsFile): `X.tips.jsonl` -> `X.threads.jsonl`.
pub fn threads_file(tips: &str) -> Option<PathBuf> {
    tips.strip_suffix(".tips.jsonl").map(|s| PathBuf::from(format!("{s}.threads.jsonl")))
}

#[derive(Debug, PartialEq)]
pub enum Source {
    File(PathBuf),
    Web(String),
}

/// ThreadSource.resolve: a web page, or an existing file inside one of the roots; a scheme, a path that leaves the
/// roots or a missing file is None.
pub fn resolve_source(r: &str, roots: &[PathBuf], exists: impl Fn(&Path) -> bool) -> Option<Source> {
    let r = r.trim();
    if r.is_empty() {
        return None;
    }
    let low = r.to_lowercase();
    if low.starts_with("https://") || low.starts_with("http://") {
        return (!r.contains(char::is_whitespace)).then(|| Source::Web(r.to_string()));
    }
    let scheme = r.find(':').map(|i| i > 1 && r[..i].chars().all(|c| c.is_ascii_alphanumeric() || "+.-".contains(c))).unwrap_or(false);
    if scheme {
        return None; // javascript:, file:, ms-settings: ... (a drive letter "C:" has one letter and is a path)
    }
    let clean: Vec<PathBuf> = roots.iter().map(|p| normal(p)).filter(|p| !p.as_os_str().is_empty()).collect();
    let inside = |p: &Path| clean.iter().any(|root| p.starts_with(root));
    let p = Path::new(r);
    if p.is_absolute() {
        let n = normal(p);
        return (inside(&n) && exists(&n)).then_some(Source::File(n));
    }
    for root in &clean {
        let n = normal(&root.join(p));
        if inside(&n) && exists(&n) {
            return Some(Source::File(n));
        }
    }
    None
}

/// `a\b\..\c` -> `a\c` without touching the disk (a missing file is checked by `exists`).
fn normal(p: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for c in p.components() {
        match c {
            Component::ParentDir => {
                out.pop();
            }
            Component::CurDir => {}
            other => out.push(other.as_os_str()),
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_core_takes_the_learning_actions_and_the_shell_keeps_the_rest() {
        for a in ["rate", "said", "edit", "agenda", "hide", "pin", "name-speaker", "commitment-done", "correct-context"] {
            assert!(is_core(a, ""), "{a}");
        }
        assert!(is_core("menu", "clear-speakers"));
        for a in ["help", "ask", "thread", "mute", "setting", "ready"] {
            assert!(!is_core(a, ""), "{a}");
        }
        assert!(!is_core("menu", "end-call"));
    }

    #[test]
    fn the_request_names_the_call_by_its_files_and_title() {
        let st = json!({"file": "C:\\p\\live\\x\\a.app.md", "inbox_file": "C:\\d\\inbox.jsonl"});
        let start = json!({"title": "Weekly with Emily", "project_dir": "C:\\Users\\Mike\\Documents\\Pacenote", "call_kind": "client"});
        let r = request(&json!({"action": "said", "key": "k"}), &st, &start, "0.2.0", "api");
        assert_eq!(r["call"]["project"], "Pacenote");
        assert_eq!(r["call"]["title"], "Weekly with Emily");
        assert_eq!(r["call"]["inbox"], "C:\\d\\inbox.jsonl");
        assert_eq!(r["call"]["call_type"], "client");
        assert_eq!(r["context"]["app_version"], "0.2.0");
        let r = request(&json!({}), &st, &json!({"title": " "}), "0", "code");
        assert_eq!(r["call"]["title"], "Call");
    }

    #[test]
    fn a_thread_line_needs_an_id_and_a_text() {
        let l = thread_line("10:00:00", &json!({"id": "q1", "text": " When is the launch? ", "parent": "q0"})).unwrap();
        let v: Value = serde_json::from_str(&l).unwrap();
        assert_eq!(v, json!({"t": "10:00:00", "kind": "thread", "id": "q1", "text": "When is the launch?", "parent": "q0"}));
        assert!(thread_line("t", &json!({"id": "q1", "text": "  "})).is_none());
        assert!(thread_line("t", &json!({"text": "x"})).is_none());
        let v: Value = serde_json::from_str(&thread_line("t", &json!({"id": "q", "text": "x", "parent": ""})).unwrap()).unwrap();
        assert!(v.get("parent").is_none());
    }

    #[test]
    fn threads_sit_next_to_the_tips_file() {
        assert_eq!(threads_file("C:\\p\\a.app.tips.jsonl"), Some(PathBuf::from("C:\\p\\a.app.threads.jsonl")));
        assert_eq!(threads_file("C:\\p\\a.md"), None);
    }

    #[test]
    fn a_source_opens_only_inside_the_project_or_on_the_web() {
        let roots = vec![PathBuf::from("C:\\Users\\Mike\\Documents\\Pacenote")];
        let yes = |_: &Path| true;
        assert_eq!(resolve_source("https://example.com/a", &roots, yes), Some(Source::Web("https://example.com/a".into())));
        assert_eq!(resolve_source("javascript:alert(1)", &roots, yes), None);
        assert_eq!(resolve_source("file:///C:/x", &roots, yes), None);
        assert_eq!(resolve_source("ms-settings:privacy", &roots, yes), None);
        assert_eq!(
            resolve_source("notes\\plan.md", &roots, yes),
            Some(Source::File(PathBuf::from("C:\\Users\\Mike\\Documents\\Pacenote\\notes\\plan.md")))
        );
        assert_eq!(resolve_source("..\\..\\secret.txt", &roots, yes), None);
        assert_eq!(resolve_source("C:\\Windows\\win.ini", &roots, yes), None);
        assert_eq!(
            resolve_source("C:\\Users\\Mike\\Documents\\Pacenote\\a.md", &roots, yes),
            Some(Source::File(PathBuf::from("C:\\Users\\Mike\\Documents\\Pacenote\\a.md")))
        );
        assert_eq!(resolve_source("notes\\plan.md", &roots, |_: &Path| false), None);
        assert_eq!(resolve_source("", &roots, yes), None);
    }
}
