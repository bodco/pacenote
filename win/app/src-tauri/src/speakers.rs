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
