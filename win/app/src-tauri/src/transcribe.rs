//! W15 (parity A17): Transcribe a recording, the Mac's TranscribeWindow. The shell only picks the file (the Windows
//! Open dialog), runs the core's `livetips_m0.transcribe_file` (decode with PyAV, then the recorder's `--from-file`)
//! and passes its progress lines to the window as `pn://transcribe`. One job at a time, never during a call. A link goes
//! the same way: the core downloads it with the optional Link downloader (setup.rs `*_linkdl`).

use serde_json::{json, Value};
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};

/// The running job, for Stop: the core's process and, as a job object, everything it started.
#[derive(Default)]
pub struct Job(pub Arc<Mutex<Option<(Child, Option<crate::job::Tree>)>>>);

/// What is transcribed: a file, or a link with the Link downloader and its pin.
pub enum Source<'a> {
    File(&'a Path),
    Link { url: &'a str, exe: &'a Path, pin: &'a Path },
}

/// A link the window may send: http(s), one line, no spaces, no longer than a browser takes.
pub fn link_ok(url: &str) -> bool {
    let u = url.to_ascii_lowercase();
    (u.starts_with("https://") || u.starts_with("http://")) && url.len() <= 2048 && !url.chars().any(|c| c.is_whitespace() || c.is_control())
}

/// The audio and video kinds the Open dialog offers (transcribe_file.EXTENSIONS).
pub const KINDS: &str = "*.m4a;*.mp3;*.wav;*.aac;*.flac;*.ogg;*.opus;*.wma;*.mp4;*.mov;*.mkv;*.webm;*.avi;*.wmv";

/// Up to 5 known two-letter languages, as `uk+en`; None when none is left.
pub fn langs_arg(langs: &[String]) -> Option<String> {
    let mut out: Vec<&str> = vec![];
    for l in langs {
        let l = l.trim();
        if (2..=3).contains(&l.len()) && l.chars().all(|c| c.is_ascii_lowercase()) && !out.contains(&l) {
            out.push(l);
        }
    }
    out.truncate(5);
    (!out.is_empty()).then(|| out.join("+"))
}

/// `python -m livetips_m0.transcribe_file run ...` (no AI key: nothing leaves the PC).
pub fn command(python: &Path, core: &Path, data: &Path, project: &Path, input: &Source, title: &str, langs: &str, speakers: u32, ui: &str) -> Command {
    let mut c = crate::history::module_cmd(python, core, data, "livetips_m0.transcribe_file");
    c.arg("run");
    match input {
        Source::File(f) => c.arg("--input").arg(f),
        Source::Link { url, exe, pin } => c.arg("--link").arg(url).arg("--linkdl").arg(exe).arg("--linkdl-pin").arg(pin),
    };
    c.arg("--project-dir").arg(project);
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
    let tree = crate::job::Tree::of(&child).ok();
    let out = child.stdout.take();
    if let Ok(mut g) = job.0.lock() {
        *g = Some((child, tree));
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
        match g.take() {
            Some((mut ch, _tree)) => {
                let _ = ch.wait();
            }
            None => last = json!({"stage": "stopped"}),
        }
    }
    last
}

/// Stop: ends the running job with everything it started (the recorder, the link's download). Its folder in the cache
/// is removed by `clean` after the run.
pub fn stop(job: &Job) -> bool {
    match job.0.lock() {
        Ok(mut g) => match g.take() {
            Some((mut ch, tree)) => {
                let _ = ch.kill();
                drop(tree);
                let _ = ch.wait();
                true
            }
            None => false,
        },
        Err(_) => false,
    }
}

/// What a job leaves in the cache when it was stopped: a download or a WAV in progress. Files of a process that has
/// just ended may be held for a moment.
pub fn clean(data: &Path) {
    let d = data.join("cache").join("transcribe");
    for _ in 0..10 {
        if !d.exists() || std::fs::remove_dir_all(&d).is_ok() {
            return;
        }
        std::thread::sleep(std::time::Duration::from_millis(200));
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
        assert_eq!(l(&["uk", "en", "uk", "EN", "x; rm", "de", "yue"]), Some("uk+en+de+yue".into()));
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

    #[test]
    fn a_link_is_one_http_address_and_goes_to_the_core_with_the_downloader_and_its_pin() {
        assert!(link_ok("https://youtu.be/abc") && link_ok("HTTP://example.com/a.mp3?x=1&y=2"));
        for bad in ["", "abc", "file:///C:/a.mp3", "--exec calc", "https://a b", "https://a\n--exec", "javascript:alert(1)"] {
            assert!(!link_ok(bad), "{bad}");
        }
        assert!(!link_ok(&format!("https://{}", "a".repeat(2050))));
        let s = Source::Link { url: "https://youtu.be/abc", exe: Path::new("yt-dlp.exe"), pin: Path::new("ytdlp.json") };
        let c = command(Path::new("py"), Path::new("core"), Path::new("data"), Path::new("proj"), &s, "", "en", 0, "en");
        let a: Vec<String> = c.get_args().map(|x| x.to_string_lossy().into_owned()).collect();
        let i = a.iter().position(|x| x == "--link").unwrap();
        assert_eq!(&a[i..i + 6], ["--link", "https://youtu.be/abc", "--linkdl", "yt-dlp.exe", "--linkdl-pin", "ytdlp.json"]);
        assert!(!a.contains(&"--input".to_string()));
    }

    /// Stop ends what the core started too: a grandchild (here ping under cmd under cmd) does not outlive the job.
    #[cfg(windows)]
    #[test]
    fn stop_ends_the_whole_tree_and_the_run_says_stopped() {
        let job = Job(Arc::new(Mutex::new(None)));
        let slot = Job(job.0.clone());
        let mark = format!("127.0.{}.{}", std::process::id() % 250 + 1, (std::process::id() / 250) % 250 + 1);
        let m = mark.clone();
        let h = std::thread::spawn(move || {
            let mut c = Command::new("cmd");
            c.args(["/C", "cmd", "/C", "ping", "-n", "60", &m]).stdout(Stdio::piped());
            run(&slot, c, |_| {})
        });
        let alive = || {
            let q = format!("@(Get-CimInstance Win32_Process -Filter \"Name='PING.EXE'\" | Where-Object {{ $_.CommandLine -like '*{mark}*' }}).Count -gt 0");
            let o = Command::new("powershell").args(["-NoProfile", "-Command", &q]).output().unwrap();
            String::from_utf8_lossy(&o.stdout).contains("True")
        };
        let t = std::time::Instant::now();
        while !alive() {
            assert!(t.elapsed().as_secs() < 20, "ping did not start");
        }
        assert!(stop(&job));
        assert_eq!(h.join().unwrap()["stage"], "stopped");
        assert!(!alive(), "the grandchild still runs");
    }

    /// The real thing, by hand: installs the pinned downloader from GitHub into PN_LINK_DATA (a folder with the
    /// recorder in `src` and the speech model in `models`), transcribes PN_LINK_URL with PN_LINK_PYTHON, then stops a
    /// second run in its download. `cargo test real_link -- --ignored --nocapture`.
    #[test]
    #[ignore]
    fn real_link() {
        let var = |k: &str| PathBuf::from(std::env::var(k).unwrap_or_else(|_| panic!("set {k}")));
        let (python, data, url) = (var("PN_LINK_PYTHON"), var("PN_LINK_DATA"), std::env::var("PN_LINK_URL").unwrap());
        let repo = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..").canonicalize().unwrap();
        let repo = PathBuf::from(repo.display().to_string().trim_start_matches(r"\\?\"));
        let pin_file = repo.join("win/component").join(crate::setup::LINKDL_PIN);
        let pin = crate::setup::read_linkdl_pin(&repo.join("win/component")).unwrap();
        let t = std::time::Instant::now();
        crate::setup::install_linkdl(&data, &pin, &mut |_| {}).unwrap();
        println!("install {:?}, {}", t.elapsed(), crate::setup::linkdl_state(&data, &pin));
        let exe = crate::setup::linkdl_exe(&data, &pin);
        let src = Source::Link { url: &url, exe: &exe, pin: &pin_file };
        let make = || command(&python, &repo, &data, &data.join("project"), &src, "", "en", 0, "en");
        let job = Job(Arc::new(Mutex::new(None)));
        let last = run(&job, make(), |v| println!("{:?} {v}", t.elapsed()));
        clean(&data);
        println!("{:?} {last}", t.elapsed());
        assert_eq!(last["stage"], "done", "{last}");
        println!("{}", std::fs::read_to_string(last["md"].as_str().unwrap()).unwrap());
        assert!(!data.join("cache").join("transcribe").exists());

        let slot = Job(job.0.clone());
        let c = make();
        let h = std::thread::spawn(move || run(&slot, c, |_| {}));
        let ours = || {
            let o = Command::new("powershell").args(["-NoProfile", "-Command", &format!("(Get-CimInstance Win32_Process | Where-Object {{ $_.ExecutablePath -eq '{}' }} | Measure-Object).Count", exe.display().to_string().replace('/', "\\"))]).output().unwrap();
            String::from_utf8_lossy(&o.stdout).trim().parse::<u32>().unwrap()
        };
        let t = std::time::Instant::now();
        while ours() == 0 {
            assert!(t.elapsed().as_secs() < 60, "the downloader did not start");
        }
        assert!(stop(&job));
        assert_eq!(h.join().unwrap()["stage"], "stopped");
        clean(&data);
        println!("stopped; downloader processes left: {}, cache there: {}", ours(), data.join("cache").join("transcribe").exists());
        assert!(ours() == 0 && !data.join("cache").join("transcribe").exists());
    }
}
