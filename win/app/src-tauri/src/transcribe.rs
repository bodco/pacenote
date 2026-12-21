//! W15 (parity A17): Transcribe a recording, the Mac's TranscribeWindow. The shell only picks the file (the Windows
//! Open dialog), runs the core's `livetips_m0.transcribe_file` (decode with PyAV, then the recorder's `--from-file`)
//! and passes its progress lines to the window as `pn://transcribe`. One job at a time, never during a call.

use serde_json::{json, Value};
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};

/// The running job, for Stop.
#[derive(Default)]
pub struct Job(pub Arc<Mutex<Option<Child>>>);

/// The audio and video kinds the Open dialog offers (transcribe_file.EXTENSIONS).
pub const KINDS: &str = "*.m4a;*.mp3;*.wav;*.aac;*.flac;*.ogg;*.opus;*.wma;*.mp4;*.mov;*.mkv;*.webm;*.avi;*.wmv";

/// Up to 5 known two-letter languages, as `uk+en`; None when none is left.
pub fn langs_arg(langs: &[String]) -> Option<String> {
    let mut out: Vec<&str> = vec![];
    for l in langs {
        let l = l.trim();
        if l.len() == 2 && l.chars().all(|c| c.is_ascii_lowercase()) && !out.contains(&l) {
            out.push(l);
        }
    }
    out.truncate(5);
    (!out.is_empty()).then(|| out.join("+"))
}

/// `python -m livetips_m0.transcribe_file run ...` (no AI key: nothing leaves the PC).
pub fn command(python: &Path, core: &Path, data: &Path, project: &Path, input: &Path, title: &str, langs: &str, speakers: u32, ui: &str) -> Command {
    let mut c = crate::history::module_cmd(python, core, data, "livetips_m0.transcribe_file");
    c.arg("run").arg("--input").arg(input).arg("--project-dir").arg(project);
    c.arg("--recorder").arg(data.join("src").join("transcriber.py"));
    c.arg("--work").arg(data.join("cache").join("transcribe"));
    c.args(["--langs", langs, "--ui-lang", if ui == "uk" { "uk" } else { "en" }]);
    if !title.trim().is_empty() {
        c.args(["--title", &title.trim().chars().take(200).collect::<String>()]);
    }
    if speakers > 0 {
        c.args(["--speakers", &speakers.min(20).to_string()]);
    }
    c.stdout(Stdio::piped()).stderr(Stdio::null());
    c
}

/// A progress line of the core, or None for anything that is not a JSON object with a stage.
pub fn line(s: &str) -> Option<Value> {
    let v: Value = serde_json::from_str(s.trim()).ok()?;
    v.get("stage").and_then(|x| x.as_str())?;
    Some(v)
}

/// Runs the job to its end, calling `each` with every progress line; the last line is the result (done or error).
pub fn run(job: &Job, mut c: Command, mut each: impl FnMut(Value)) -> Value {
    let mut child = match c.spawn() {
        Ok(ch) => ch,
        Err(e) => return json!({"stage": "error", "error": format!("cannot start the engine: {e}")}),
    };
    let _ = crate::job::adopt(&child);
    let out = child.stdout.take();
    if let Ok(mut g) = job.0.lock() {
        *g = Some(child);
    }
    let mut last = json!({"stage": "error", "error": "The transcription stopped."});
    if let Some(o) = out {
        for l in BufReader::new(o).lines().map_while(Result::ok) {
            if let Some(v) = line(&l) {
                if matches!(v["stage"].as_str(), Some("done" | "error")) {
                    last = v;
                } else {
                    each(v);
                }
            }
        }
    }
    if let Ok(mut g) = job.0.lock() {
        if let Some(mut ch) = g.take() {
            let _ = ch.wait();
        }
    }
    last
}

/// Stop: ends the running job (its partial WAV is removed by the core's next run or stays in the cache folder).
pub fn stop(job: &Job) -> bool {
    match job.0.lock() {
        Ok(mut g) => match g.as_mut() {
            Some(ch) => ch.kill().is_ok(),
            None => false,
        },
        Err(_) => false,
    }
}

/// The Windows Open dialog for a recording over `owner`.
#[cfg(windows)]
pub fn open_dialog(owner: Option<&tauri::WebviewWindow>, title: &str) -> Option<PathBuf> {
    use windows_sys::Win32::UI::Controls::Dialogs::{GetOpenFileNameW, OFN_FILEMUSTEXIST, OFN_NOCHANGEDIR, OFN_PATHMUSTEXIST, OPENFILENAMEW};
    let mut file = vec![0u16; 2048];
    let filter: Vec<u16> = format!("{title} ({KINDS})\0{KINDS}\0All files (*.*)\0*.*\0\0").encode_utf16().collect();
    let mut ofn: OPENFILENAMEW = unsafe { std::mem::zeroed() };
    ofn.lStructSize = std::mem::size_of::<OPENFILENAMEW>() as u32;
    if let Some(h) = owner.and_then(|w| w.hwnd().ok()) {
        ofn.hwndOwner = h.0 as _;
    }
    ofn.lpstrFilter = filter.as_ptr();
    ofn.lpstrFile = file.as_mut_ptr();
    ofn.nMaxFile = file.len() as u32;
    ofn.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR;
    if unsafe { GetOpenFileNameW(&mut ofn) } == 0 {
        return None;
    }
    let len = file.iter().position(|&c| c == 0).unwrap_or(file.len());
    Some(PathBuf::from(String::from_utf16_lossy(&file[..len])))
}

#[cfg(not(windows))]
pub fn open_dialog(_owner: Option<&tauri::WebviewWindow>, _title: &str) -> Option<PathBuf> {
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn languages_are_known_codes_only_and_lines_need_a_stage() {
        let l = |v: &[&str]| langs_arg(&v.iter().map(|s| s.to_string()).collect::<Vec<_>>());
        assert_eq!(l(&["uk", "en", "uk", "EN", "x; rm", "de"]), Some("uk+en+de".into()));
        assert_eq!(l(&["a", "bb", "cc", "dd", "ee", "ff", "gg"]), Some("bb+cc+dd+ee+ff".into()));
        assert_eq!(l(&[]), None);
        assert_eq!(line(r#"{"stage":"transcribe","done_s":1}"#).unwrap()["done_s"], 1);
        assert!(line("a log line").is_none() && line(r#"{"x":1}"#).is_none());
    }

    #[test]
    fn the_job_passes_progress_and_returns_the_last_line() {
        let job = Job::default();
        let f = std::env::temp_dir().join(format!("pn-transcribe-{}.txt", std::process::id()));
        std::fs::write(&f, "{\"stage\":\"prepare\"}\r\nnoise\r\n{\"stage\":\"done\",\"id\":\"a.md\"}\r\n").unwrap();
        let mut c = Command::new("cmd");
        c.arg("/C").arg("type").arg(&f).stdout(Stdio::piped());
        let mut seen = vec![];
        let last = run(&job, c, |v| seen.push(v));
        assert_eq!(seen.len(), 1);
        assert_eq!(last["id"], "a.md");
        assert!(!stop(&job), "nothing runs after the end");
        let _ = std::fs::remove_file(&f);
    }
}
