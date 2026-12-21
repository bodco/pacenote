//! W12 (parity A13, A14): speaker names by voice on Windows. The core does the work: the recorder embeds the other
//! side's speech with sherpa-onnx (wespeaker ResNet34, `<data>/models`), splits it into S1, S2, ..., suggests names
//! from the local voice library (`<data>/voices/voices.json`) and writes `<stem>.speakers.json` on every change. The
//! names the person gives in the tips window go back to the recorder as `speaker_<id>` settings (lib.rs), which also
//! teach the library. This file only carries that JSON to the tips page, as Prompter.swift does on the Mac.

use std::path::{Path, PathBuf};
use std::time::SystemTime;

/// `<stem>.speakers.json` next to the transcript or in its call folder's work folder (call_layout.sidecar_of).
pub fn candidates(md: &Path) -> Vec<PathBuf> {
    let Some(name) = md.file_name().map(|n| n.to_string_lossy().into_owned()) else { return vec![] };
    let stem = name.strip_suffix(".md").unwrap_or(&name).to_string();
    let want = format!("{stem}.speakers.json");
    let Some(dir) = md.parent() else { return vec![] };
    vec![dir.join(&want), dir.join(".work").join(&want)]
}

/// W15 (A14): the call page's speaker steps, as the core's `livetips_m0.call_speakers plan` takes them
/// (`--rename S2=Mike`, `--line 00:12:04=Emily`, `--merge S3=S1`, `--remember S2=on`, `--side S2=team`).
pub const STEPS: [&str; 5] = ["rename", "line", "merge", "remember", "side"];

/// One step from the page (`{"rename": "S2=Mike"}`) as plan flags; anything else is refused before the core.
pub fn step_args(step: &serde_json::Value) -> Result<Vec<String>, String> {
    let o = step.as_object().ok_or("Unknown step")?;
    let mut out = vec![];
    for (k, v) in o {
        let v = v.as_str().ok_or("Unknown step")?;
        if !STEPS.contains(&k.as_str()) || !v.contains('=') || v.len() > 200 || v.contains('\n') {
            return Err("Unknown step".into());
        }
        out.push(format!("--{k}"));
        out.push(v.to_string());
    }
    if out.is_empty() {
        return Err("Unknown step".into());
    }
    Ok(out)
}

/// `python <data>/src/fromfile.py edit --md <md> <args>` (the recorder's speakers edit, the Mac's Edit.args), run in
/// the line's folder (the recorder's ROOT, for the voices library).
pub fn edit_cmd(python: &Path, data: &Path, md: &Path, args: &[String]) -> Result<std::process::Command, String> {
    let script = data.join("src").join("fromfile.py");
    if !script.exists() {
        return Err("The speech engine is not installed".into());
    }
    let mut c = std::process::Command::new(python);
    c.arg(&script).arg("edit").arg("--md").arg(md).args(args).current_dir(data);
    c.env("PYTHONIOENCODING", "utf-8");
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000);
    }
    c.stdout(std::process::Stdio::piped()).stderr(std::process::Stdio::piped());
    Ok(c)
}

/// Watches one call's speakers file; `changed` gives the page's call when the file is new or changed and is a JSON
/// object (a file caught half written is skipped and read again on the next status).
#[derive(Default)]
pub struct Watch {
    md: PathBuf,
    seen: Option<(PathBuf, SystemTime, u64)>,
}

impl Watch {
    pub fn new(md: impl Into<PathBuf>) -> Self {
        Watch { md: md.into(), seen: None }
    }

    pub fn changed(&mut self) -> Option<String> {
        let p = candidates(&self.md).into_iter().find(|p| p.is_file())?;
        let meta = std::fs::metadata(&p).ok()?;
        let key = (p.clone(), meta.modified().ok()?, meta.len());
        if self.seen.as_ref() == Some(&key) {
            return None;
        }
        let text = std::fs::read_to_string(&p).ok()?;
        let v: serde_json::Value = serde_json::from_str(&text).ok()?;
        if !v.is_object() {
            return None;
        }
        self.seen = Some(key);
        Some(format!("window.setSpeakers && window.setSpeakers({v})"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-speakers-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn a_page_step_becomes_plan_flags_and_anything_else_is_refused() {
        use serde_json::json;
        assert_eq!(step_args(&json!({"rename": "S2=Mike"})).unwrap(), vec!["--rename", "S2=Mike"]);
        assert_eq!(step_args(&json!({"line": "00:12:04=Emily Stone"})).unwrap(), vec!["--line", "00:12:04=Emily Stone"]);
        for bad in [json!({}), json!({"name": "S2=Mike"}), json!({"rename": "Mike"}), json!({"rename": 2}), json!("S2=Mike"),
                    json!({"rename": "S2=Mike\n--merge"})] {
            assert!(step_args(&bad).is_err(), "{bad}");
        }
        let d = tmp("edit");
        assert!(edit_cmd(Path::new("python"), &d, &d.join("a.md"), &[]).is_err());
        fs::create_dir_all(d.join("src")).unwrap();
        fs::write(d.join("src").join("fromfile.py"), "").unwrap();
        let c = edit_cmd(Path::new("python"), &d, &d.join("a.md"), &["--name".into(), "S2=Mike".into()]).unwrap();
        let args: Vec<String> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(&args[1..], ["edit", "--md", &d.join("a.md").to_string_lossy(), "--name", "S2=Mike"]);
        assert_eq!(c.get_current_dir(), Some(d.as_path()));
    }

    #[test]
    fn the_speakers_go_to_the_page_once_per_change_from_either_place() {
        let d = tmp("watch");
        let md = d.join("2026-12-18 Weekly with Emily.app.md");
        let mut w = Watch::new(&md);
        assert_eq!(w.changed(), None, "no file yet");
        fs::create_dir_all(d.join(".work")).unwrap();
        let sp = d.join(".work").join("2026-12-18 Weekly with Emily.app.speakers.json");
        fs::write(&sp, "{\"clusters\": {\"S1\": {\"name\": \"Emily\"").unwrap();
        assert_eq!(w.changed(), None, "half written");
        fs::write(&sp, r#"{"clusters":{"S1":{"name":"Emily","seconds":40,"side":"client"}}}"#).unwrap();
        let js = w.changed().unwrap();
        assert!(js.starts_with("window.setSpeakers && window.setSpeakers({"));
        assert!(js.contains("\"Emily\""));
        assert_eq!(w.changed(), None, "unchanged");
        fs::write(&sp, r#"{"clusters":{"S1":{"name":"Emily","seconds":41,"side":"client"},"S2":{"name":"Mike"}}}"#).unwrap();
        assert!(w.changed().unwrap().contains("Mike"));
        assert_eq!(candidates(&md)[0], d.join("2026-12-18 Weekly with Emily.app.speakers.json"));
    }
}
