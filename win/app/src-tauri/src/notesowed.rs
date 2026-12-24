//! Owed notes (QA live on 0.36.1 e9f7b76d): the shell's side of the core's `livetips_m0.notes_owed`. The call loop marks
//! a call as soon as its transcript is known (only when notes are expected: a Claude key or Claude Code), the notes
//! step clears the mark once the notes are there, and the start writes the owed notes once, oldest first, one at a
//! time and never during a call (`plan` decides). The rules and the mark's file live in the core only.

use serde_json::Value;
use std::path::{Path, PathBuf};

/// The core's answer for one op (`mark`, `clear`, `tried`, `status`, `due`); an error when the core could not run.
pub fn run(python: &Path, core: &Path, data: &Path, op: &str, file: Option<&Path>, extra: &[(&str, &str)]) -> Result<Value, String> {
    let mut c = crate::history::module_cmd(python, core, data, "livetips_m0.notes_owed");
    c.arg(op).arg("--data").arg(data);
    if let Some(f) = file {
        c.arg("--file").arg(f);
    }
    for (k, v) in extra {
        c.arg(format!("--{k}")).arg(v);
    }
    let child = c.stdout(std::process::Stdio::piped()).stderr(std::process::Stdio::piped()).spawn().map_err(|e| e.to_string())?;
    let _ = crate::job::adopt(&child);
    let o = child.wait_with_output().map_err(|e| e.to_string())?;
    crate::history::result(&String::from_utf8_lossy(&o.stdout), &String::from_utf8_lossy(&o.stderr))
}

/// What a start does with the core's `due` answer: the files to write now, in order, and how long to wait before one
/// more look (a call whose Continue offer is open; at most 61 minutes, `None` when nothing waits). Nothing while a call
/// runs: the after-call step of that call writes its own notes, and the next start looks again.
pub fn plan(due: &Value, call_running: bool, now_s: f64) -> (Vec<PathBuf>, Option<std::time::Duration>) {
    if call_running {
        return (vec![], None);
    }
    let write = due["write"].as_array().map(|a| a.iter().filter_map(|f| f.as_str()).map(PathBuf::from).collect()).unwrap_or_default();
    let wait = due["wait_until"].as_f64().map(|t| std::time::Duration::from_secs_f64((t - now_s).clamp(0.0, 61.0 * 60.0) + 5.0));
    (write, wait)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn a_start_writes_the_owed_calls_in_order_and_nothing_during_a_call() {
        let due = json!({ "ok": true, "write": ["C:\\p\\a.app.md", "C:\\p\\b.app.md"], "stopped": ["C:\\p\\c.app.md"], "wait_until": null });
        let (w, wait) = plan(&due, false, 0.0);
        assert_eq!(w, vec![PathBuf::from("C:\\p\\a.app.md"), PathBuf::from("C:\\p\\b.app.md")]);   // never a stopped one
        assert!(wait.is_none());
        assert_eq!(plan(&due, true, 0.0), (vec![], None));                                           // a call runs
    }

    #[test]
    fn a_call_that_may_still_be_continued_is_looked_at_again_after_its_offer() {
        let due = json!({ "ok": true, "write": [], "wait_until": 1000.0 });
        assert_eq!(plan(&due, false, 400.0).1, Some(std::time::Duration::from_secs(605)));
        assert_eq!(plan(&due, false, 0.0).1, Some(std::time::Duration::from_secs(1000 + 5)));
        assert_eq!(plan(&json!({ "wait_until": 99999.0 }), false, 0.0).1, Some(std::time::Duration::from_secs(61 * 60 + 5)));
        assert!(plan(&json!({ "ok": false, "error": "x" }), false, 0.0).0.is_empty());
    }
}
