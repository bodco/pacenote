//! The call's recording (W14, slice 7: A18-A20), CallRecorder.swift and CallEngine's consent on the Mac. The shell
//! runs `pnmedia.exe record` (win/media) for one part at a time: which file, quality and source come from the core
//! (`livetips_m0.recording plan`), each saved part is written to <stem>.recording.json by the core (`saved`). The
//! tips page gets the state as on the Mac (`LiveTips.setState({rec})`), and its Rec menu comes back here (`action`).
//! While the screen is recorded, Pacenote's own windows are left out of the picture (display affinity), as the Mac's
//! capture leaves out the app.

use serde::Serialize;
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::{Arc, Mutex};

/// What the tips page and the main window show of the recording (the Mac's rec state).
#[derive(Debug, Clone, Default, PartialEq, Serialize)]
pub struct RecView {
    /// off | choosing | starting | recording | paused
    pub state: String,
    /// audio | video
    pub kind: String,
    /// Seconds recorded in this call, every part counted, pauses left out.
    pub elapsed: u64,
    pub source: String,
    pub note: String,
}

impl RecView {
    pub fn off() -> Self {
        RecView { state: "off".into(), kind: "video".into(), ..Default::default() }
    }
    pub fn on(&self) -> bool {
        self.state == "recording" || self.state == "paused"
    }
    pub fn busy(&self) -> bool {
        self.state != "off"
    }
}

/// One line of pnmedia's stdout.
#[derive(Debug, PartialEq)]
pub enum Ev {
    Started { source: String, kind: String },
    Tick(u64),
    Source(String),
    Warning(String),
    Saved { file: String, seconds: f64 },
    Error(String),
}

pub fn event(line: &str) -> Option<Ev> {
    let v: Value = serde_json::from_str(line.trim()).ok()?;
    let s = |k: &str| v.get(k).and_then(|x| x.as_str()).unwrap_or("").to_string();
    Some(match v.get("event")?.as_str()? {
        "started" => Ev::Started { source: s("source"), kind: s("kind") },
        "tick" => Ev::Tick(v.get("seconds")?.as_u64()?),
        "source" => Ev::Source(s("source")),
        "warning" => Ev::Warning(s("warning")),
        "saved" => Ev::Saved { file: s("file"), seconds: v.get("seconds").and_then(|x| x.as_f64()).unwrap_or(0.0) },
        "error" => Ev::Error(s("error")),
        _ => return None,
    })
}

/// The name a source has on the Rec pill: the window's app and title as the picker showed them, or the screen.
pub fn source_label(src: &str, label: &str, uk: bool) -> String {
    if src.starts_with("window:") && !label.is_empty() {
        return label.to_string();
    }
    if uk { "Екран".into() } else { "Screen".into() }
}

/// What the tips page's Rec menu asks (Prompter.swift `rec`).
#[derive(Debug, PartialEq)]
pub enum Ask {
    Start(String),
    Pause,
    Resume,
    Stop,
    Source,
    Settings,
    Ignore,
}

pub fn ask(m: &Value) -> Ask {
    let kind = |m: &Value| if m.get("kind").and_then(|v| v.as_str()) == Some("audio") { "audio" } else { "video" }.to_string();
    match m.get("a").and_then(|v| v.as_str()).unwrap_or("") {
        "start" => Ask::Start(kind(m)),
        "pause" => Ask::Pause,
        "resume" => Ask::Resume,
        "stop" => Ask::Stop,
        "source" => Ask::Source,
        "settings" => Ask::Settings,
        // the standby card (arm, arm-pick) is the Mac's; on Windows the call listens from its start and the choice is
        // made in Start call
        _ => Ask::Ignore,
    }
}

pub fn page_js(v: &RecView) -> String {
    format!("window.LiveTips && LiveTips.setState({})", json!({"rec": v}))
}

pub fn pnmedia(data: &Path) -> PathBuf {
    data.join("bin").join("pnmedia.exe")
}

fn hidden(c: &mut Command) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
}

/// `python -m livetips_m0.recording <args>` from <core>/spikes/m0: files in, JSON out, no key.
pub fn core_cmd(python: &Path, core: &Path, data: &Path, args: &[String]) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.recording"]).args(args).current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").env("PYTHONDONTWRITEBYTECODE", "1");
    c
}

pub fn run_json(mut c: Command) -> Result<Value, String> {
    let child = c.spawn().map_err(|e| format!("cannot start: {e}"))?;
    let _ = crate::job::adopt(&child);
    let o = child.wait_with_output().map_err(|e| e.to_string())?;
    crate::history::result(&String::from_utf8_lossy(&o.stdout), &String::from_utf8_lossy(&o.stderr))
}

/// `pnmedia.exe list|thumb ...`: one JSON answer.
pub fn media_json(data: &Path, args: &[&str]) -> Result<Value, String> {
    let exe = pnmedia(data);
    if !exe.exists() {
        return Err("The recording helper is not installed yet: update the speech engine".into());
    }
    let mut c = Command::new(exe);
    c.args(args).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null());
    hidden(&mut c);
    run_json(c)
}

/// The screens and windows a recording can take, with the call's window marked (`best`, the core's ranking).
pub fn sources(python: &Path, core: &Path, data: &Path) -> Result<Value, String> {
    let pid = std::process::id().to_string();
    let mut list = media_json(data, &["list", "--exclude-pid", &pid])?;
    let tmp = data.join("state").join("rec-windows.json");
    std::fs::write(&tmp, list.to_string()).map_err(|e| e.to_string())?;
    let best = run_json(core_cmd(python, core, data, &["pick".into(), "--windows".into(), tmp.display().to_string()]))
        .ok()
        .and_then(|v| v.get("window").and_then(|w| w.get("hwnd")).cloned());
    let _ = std::fs::remove_file(&tmp);
    list["best"] = best.unwrap_or(Value::Null);
    Ok(list)
}

/// The settings (<data>/recording.json through the core), with the presets, sizes and consent texts.
pub fn settings(python: &Path, core: &Path, data: &Path, change: Option<&Value>) -> Result<Value, String> {
    let mut a = vec!["settings".to_string(), "--data".into(), data.display().to_string()];
    if let Some(c) = change {
        a.push("--set".into());
        a.push(c.to_string());
    }
    run_json(core_cmd(python, core, data, &a))
}

/// Everything a part needs from the call.
#[derive(Clone)]
pub struct Env {
    pub python: PathBuf,
    pub core: PathBuf,
    pub data: PathBuf,
    pub transcript: String,
    pub tips_file: String,
    pub title: String,
    pub project: String,
    pub mic_device: String,
    pub uk: bool,
}

#[derive(Default)]
pub struct Inner {
    pub view: RecView,
    stdin: Option<ChildStdin>,
    child: Option<Child>,
    done: u64,
    pub env: Option<Env>,
    /// The kind a choosing state waits for (the main window's picker).
    pub want: String,
    label: String,
    // consent (CallEngine.consent / recordingConsent)
    pub consent_asked: bool,
    consent_rec: bool,
    consent_waits: bool,
}

pub type Shared = Arc<Mutex<Inner>>;

/// What a change of the recording tells the rest of the shell (page push, window events, display affinity).
pub type Notify = Arc<dyn Fn(&RecView) + Send + Sync>;

pub fn new() -> Shared {
    Arc::new(Mutex::new(Inner { view: RecView::off(), ..Default::default() }))
}

fn set(sh: &Shared, notify: &Notify, f: impl FnOnce(&mut Inner)) {
    let v = {
        let Ok(mut g) = sh.lock() else { return };
        f(&mut g);
        g.view.clone()
    };
    notify(&v);
}

/// A new call: nothing recorded yet.
pub fn begin(sh: &Shared, env: Env, notify: &Notify) {
    set(sh, notify, |g| {
        *g = Inner { view: RecView::off(), env: Some(env), ..Default::default() };
    });
}

/// Starts a part of `kind` from `source` ("" takes Settings). A window choice to make first gives the state
/// `choosing` and Ok(false): the main window shows the picker, its answer comes to `start` again with the source.
pub fn start(sh: &Shared, kind: &str, source: &str, label: &str, notify: &Notify) -> Result<bool, String> {
    let env = {
        let g = sh.lock().map_err(|_| "busy")?;
        if g.view.on() || g.view.state == "starting" {
            return Ok(true);
        }
        g.env.clone().ok_or("No call is running")?
    };
    let muted = env.data.join("control").join("mic_muted").exists();
    let mut a = vec!["plan", "--data"].into_iter().map(String::from).collect::<Vec<_>>();
    a.extend([env.data.display().to_string(), "--transcript".into(), env.transcript.clone(), "--kind".into(), kind.into(),
              "--source".into(), source.into(), "--mic-device".into(), env.mic_device.clone()]);
    if muted {
        a.push("--mic-muted".into());
    }
    let mut plan = run_json(core_cmd(&env.python, &env.core, &env.data, &a))?;
    let mut label = label.to_string();
    if plan["needs_pick"].as_bool() == Some(true) {
        if plan["window_pick"].as_str() == Some("ask") {
            set(sh, notify, |g| {
                g.view.state = "choosing".into();
                g.view.kind = kind.into();
                g.want = kind.into();
            });
            return Ok(false);
        }
        // Settings > Window: the call's window by itself, else the screen
        let list = sources(&env.python, &env.core, &env.data).unwrap_or_default();
        let src = match list["best"].as_i64() {
            Some(h) => {
                label = list["windows"].as_array().and_then(|ws| ws.iter().find(|w| w["hwnd"].as_i64() == Some(h)))
                    .map(|w| format!("{} - {}", w["app"].as_str().unwrap_or(""), w["title"].as_str().unwrap_or("")))
                    .unwrap_or_default();
                format!("window:{h}")
            }
            None => "display:".into(),
        };
        let i = a.iter().position(|x| x == "--source").unwrap() + 1;
        a[i] = src;
        plan = run_json(core_cmd(&env.python, &env.core, &env.data, &a))?;
    }
    let args: Vec<String> = plan["args"].as_array().ok_or("no plan")?.iter().filter_map(|x| x.as_str().map(String::from)).collect();
    let file = plan["file"].as_str().unwrap_or("").to_string();
    let exe = pnmedia(&env.data);
    if !exe.exists() {
        return Err("The recording helper is not installed yet: update the speech engine".into());
    }
    let log = std::fs::OpenOptions::new().create(true).append(true).open(env.data.join("logs").join("recording.log"))
        .map_err(|e| format!("recording.log: {e}"))?;
    let mut c = Command::new(exe);
    c.args(&args).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(log);
    hidden(&mut c);
    let mut child = c.spawn().map_err(|e| format!("cannot start the recording: {e}"))?;
    let _ = crate::job::adopt(&child);
    let out = child.stdout.take().ok_or("no output")?;
    let stdin = child.stdin.take();
    let src = args.iter().position(|x| x == "--source").and_then(|i| args.get(i + 1)).cloned().unwrap_or_default();
    let started = iso_utc();
    set(sh, notify, |g| {
        g.view.state = "starting".into();
        g.view.kind = kind.into();
        g.view.note.clear();
        g.view.source = if kind == "video" { source_label(&src, &label, env.uk) } else { String::new() };
        g.stdin = stdin;
        g.child = Some(child);
        g.label = label.clone();
    });
    let (sh2, n2) = (sh.clone(), notify.clone());
    std::thread::spawn(move || {
        let mut saved = false;
        for line in BufReader::new(out).lines() {
            let Ok(l) = line else { break };
            match event(&l) {
                Some(Ev::Started { .. }) => {
                    set(&sh2, &n2, |g| g.view.state = "recording".into());
                    consent_recording(&sh2);
                }
                Some(Ev::Tick(s)) => set(&sh2, &n2, |g| {
                    if g.view.on() {
                        g.view.elapsed = g.done + s;
                    }
                }),
                Some(Ev::Source(s)) => set(&sh2, &n2, |g| g.view.source = source_label("window:", &s, env.uk)),
                Some(Ev::Warning(w)) if w == "source_closed" => set(&sh2, &n2, |g| {
                    g.view.note = if env.uk { "Вікно закрито: запис іде далі без картинки".into() } else { "The window closed: the recording goes on without a picture".into() }
                }),
                Some(Ev::Saved { file: f, seconds }) => {
                    saved = true;
                    let a: Vec<String> = vec!["saved".into(), "--transcript".into(), env.transcript.clone(), "--file".into(), f, "--kind".into(),
                        kind_of(&file).into(), "--seconds".into(), format!("{seconds:.2}"), "--source".into(), src.clone(),
                        "--started".into(), started.clone(), "--title".into(), env.title.clone(), "--project".into(), env.project.clone()];
                    if let Err(e) = run_json(core_cmd(&env.python, &env.core, &env.data, &a)) {
                        crate::tips::log_window(&env.data, &format!("recording not listed: {e}"));
                    }
                    set(&sh2, &n2, |g| g.done += seconds.round() as u64);
                }
                Some(Ev::Error(e)) => {
                    crate::tips::log_window(&env.data, &format!("recording stopped: {e}"));
                    set(&sh2, &n2, |g| g.view.note = if env.uk { "Запис зупинився, деталі в журналі".into() } else { "The recording stopped, see the log".into() });
                }
                _ => {}
            }
        }
        let was_waiting = {
            let Ok(mut g) = sh2.lock() else { return };
            if let Some(mut c) = g.child.take() {
                let _ = c.wait();
            }
            g.stdin = None;
            let w = g.consent_waits && !saved;
            g.view.state = "off".into();
            w
        };
        n2(&sh2.lock().map(|g| g.view.clone()).unwrap_or_else(|_| RecView::off()));
        if was_waiting {
            consent_now(&sh2, false);
        }
    });
    Ok(true)
}

/// Now in UTC as the core writes it (recording.iso): 2026-12-18T12:00:00Z.
pub fn iso_utc() -> String {
    let t = unsafe {
        let mut st = std::mem::zeroed::<windows_sys::Win32::Foundation::SYSTEMTIME>();
        windows_sys::Win32::System::SystemInformation::GetSystemTime(&mut st);
        st
    };
    format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond)
}

fn kind_of(file: &str) -> &'static str {
    if file.ends_with(".m4a") { "audio" } else { "video" }
}

/// A line to the running part (pause, resume, stop, mic on/off, source ...).
pub fn send(sh: &Shared, line: &str, notify: &Notify) -> Result<(), String> {
    let mut g = sh.lock().map_err(|_| "busy")?;
    let Some(w) = g.stdin.as_mut() else { return Ok(()) };
    writeln!(w, "{line}").and_then(|_| w.flush()).map_err(|e| e.to_string())?;
    match line {
        "pause" if g.view.state == "recording" => g.view.state = "paused".into(),
        "resume" if g.view.state == "paused" => g.view.state = "recording".into(),
        _ => {}
    }
    let v = g.view.clone();
    drop(g);
    notify(&v);
    Ok(())
}

/// The choice in the picker was cancelled: nothing records, the consent that waited goes out without "records".
pub fn cancel(sh: &Shared, notify: &Notify) {
    let waits = {
        let Ok(mut g) = sh.lock() else { return };
        if g.view.state != "choosing" {
            return;
        }
        g.view.state = "off".into();
        g.consent_waits
    };
    notify(&sh.lock().map(|g| g.view.clone()).unwrap_or_else(|_| RecView::off()));
    if waits {
        consent_now(sh, false);
    }
}

/// Stops the part and waits for its file (the end of the call). The helper finishes the MP4 within a few seconds.
pub fn stop_and_wait(sh: &Shared, notify: &Notify) {
    let _ = send(sh, "stop", notify);
    let t = std::time::Instant::now();
    while t.elapsed() < std::time::Duration::from_secs(20) {
        if sh.lock().map(|g| g.child.is_none()).unwrap_or(true) {
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(100));
    }
    if let Ok(mut g) = sh.lock() {
        if let Some(c) = g.child.as_mut() {
            let _ = c.kill();
        }
        g.env = None;
    }
}

// ---------- playback in Pacenote's own window (A20a: never handed to another app) ----------

/// The byte range a media element asks for ("bytes=a-b", "bytes=a-", "bytes=-n"), inclusive, at most `cap` bytes.
pub fn range(h: Option<&str>, len: u64, cap: u64) -> Option<(u64, u64)> {
    if len == 0 {
        return None;
    }
    let Some(spec) = h.and_then(|h| h.trim().strip_prefix("bytes=")).and_then(|s| s.split(',').next()) else {
        return Some((0, (cap.min(len)) - 1));
    };
    let (a, b) = spec.trim().split_once('-')?;
    let (start, end) = match (a.trim().parse::<u64>().ok(), b.trim().parse::<u64>().ok()) {
        (Some(a), Some(b)) => (a, b.min(len - 1)),
        (Some(a), None) => (a, len - 1),
        (None, Some(n)) => (len.saturating_sub(n), len - 1),
        (None, None) => return None,
    };
    if start > end || start >= len {
        return None;
    }
    Some((start, end.min(start + cap - 1)))
}

pub fn mime(name: &str) -> &'static str {
    if name.to_ascii_lowercase().ends_with(".m4a") { "audio/mp4" } else { "video/mp4" }
}

/// One answer of the `pnrec` scheme: (status, content type, content range, body).
pub fn serve(path: &Path, range_header: Option<&str>) -> (u16, &'static str, Option<String>, Vec<u8>) {
    use std::io::{Read, Seek, SeekFrom};
    let Ok(mut f) = std::fs::File::open(path) else { return (404, "text/plain", None, b"not found".to_vec()) };
    let len = f.metadata().map(|m| m.len()).unwrap_or(0);
    let ty = mime(&path.to_string_lossy());
    let Some((a, b)) = range(range_header, len, 4 << 20) else {
        return (416, ty, Some(format!("bytes */{len}")), vec![]);
    };
    let mut body = vec![0u8; (b - a + 1) as usize];
    if f.seek(SeekFrom::Start(a)).is_err() || f.read_exact(&mut body).is_err() {
        return (500, "text/plain", None, b"read".to_vec());
    }
    (206, ty, Some(format!("bytes {a}-{b}/{len}")), body)
}

// ---------- consent (CallEngine.consent, recordingConsent, sayConsent) ----------

/// Listening started: the message goes out now, or waits while the recording is being chosen or started.
pub fn consent(sh: &Shared) {
    let (now, recorded) = {
        let Ok(mut g) = sh.lock() else { return };
        if g.consent_asked {
            return;
        }
        g.consent_asked = true;
        match g.view.state.as_str() {
            "choosing" | "starting" => {
                g.consent_waits = true;
                (false, false)
            }
            _ => (true, g.view.on()),
        }
    };
    if now {
        consent_now(sh, recorded);
    }
}

fn consent_recording(sh: &Shared) {
    let go = {
        let Ok(mut g) = sh.lock() else { return };
        let go = g.consent_asked && !g.consent_rec;
        g.consent_waits = false;
        go
    };
    if go {
        consent_now(sh, true);
    }
}

/// What the consent settings say to do: ("said" | "posted" | "none" lines, the text).
pub fn consent_plan(settings: &Value, uk: bool, recorded: bool) -> (bool, bool, String) {
    let s = &settings["settings"];
    let text = settings["consent"][if uk { "uk" } else { "en" }][if recorded { "recorded" } else { "plain" }].as_str().unwrap_or("").trim().to_string();
    let say = s["consentSay"].as_bool() == Some(true) && !text.is_empty();
    let chat = s["consentChat"].as_bool() == Some(true) && !text.is_empty();
    (say, chat, text)
}

fn consent_now(sh: &Shared, recorded: bool) {
    let Some(env) = sh.lock().ok().and_then(|mut g| {
        if recorded {
            g.consent_rec = true;
        }
        g.env.clone()
    }) else { return };
    std::thread::spawn(move || {
        let st = settings(&env.python, &env.core, &env.data, None).unwrap_or_default();
        let (say, chat, text) = consent_plan(&st, env.uk, recorded);
        let line = |mode: &str| {
            let mut a = vec!["consent".to_string(), "--tips".into(), env.tips_file.clone(), "--mode".into(), mode.into()];
            if recorded {
                a.push("--recorded".into());
            }
            let _ = run_json(core_cmd(&env.python, &env.core, &env.data, &a));
        };
        if !say && !chat {
            line("none");
            return;
        }
        if chat && powershell("Set-Clipboard -Value $env:PN_TEXT", &text) {
            line("posted"); // copied counts as posted, as on the Mac
        }
        if say && powershell("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.Speak($env:PN_TEXT)", &text) {
            line("said");
        }
    });
}

/// A short PowerShell line with the text in the child's environment only (never in the command line).
fn powershell(script: &str, text: &str) -> bool {
    let mut c = Command::new("powershell");
    c.args(["-NoProfile", "-NonInteractive", "-Command", script]).env("PN_TEXT", text).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    hidden(&mut c);
    c.status().map(|s| s.success()).unwrap_or(false)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn helper_events_parse() {
        assert_eq!(event(r#"{"event":"tick","seconds":12}"#), Some(Ev::Tick(12)));
        assert_eq!(
            event(r#"{"event":"saved","file":"C:\\x.mp4","seconds":61.5,"codec":"h264"}"#),
            Some(Ev::Saved { file: "C:\\x.mp4".into(), seconds: 61.5 })
        );
        assert_eq!(event(r#"{"ok":false,"event":"error","error":"no screen"}"#), Some(Ev::Error("no screen".into())));
        assert!(matches!(event(r#"{"event":"started","kind":"video","source":"display:"}"#), Some(Ev::Started { .. })));
        assert_eq!(event("[pnmedia] log line"), None);
        assert_eq!(event(r#"{"event":"dance"}"#), None);
    }

    #[test]
    fn the_rec_menu_maps_like_the_mac() {
        assert_eq!(ask(&json!({"a": "start", "kind": "audio"})), Ask::Start("audio".into()));
        assert_eq!(ask(&json!({"a": "start"})), Ask::Start("video".into()));
        assert_eq!(ask(&json!({"a": "pause"})), Ask::Pause);
        assert_eq!(ask(&json!({"a": "source"})), Ask::Source);
        assert_eq!(ask(&json!({"a": "arm", "kind": "video"})), Ask::Ignore);
    }

    #[test]
    fn the_page_gets_the_mac_shape() {
        let v = RecView { state: "recording".into(), kind: "video".into(), elapsed: 75, source: "Zoom - Weekly sync".into(), note: String::new() };
        let js = page_js(&v);
        assert!(js.starts_with("window.LiveTips && LiveTips.setState({\"rec\":{"));
        assert!(js.contains("\"elapsed\":75") && js.contains("\"state\":\"recording\""));
        assert!(v.on() && v.busy() && !RecView::off().busy());
        assert_eq!(source_label("display:", "", false), "Screen");
        assert_eq!(source_label("window:42", "Zoom - Weekly sync", true), "Zoom - Weekly sync");
    }

    #[test]
    fn ranges_for_the_player() {
        assert_eq!(range(None, 100, 1000), Some((0, 99)));
        assert_eq!(range(Some("bytes=0-"), 10_000, 4096), Some((0, 4095)));
        assert_eq!(range(Some("bytes=10-19"), 100, 1000), Some((10, 19)));
        assert_eq!(range(Some("bytes=-10"), 100, 1000), Some((90, 99)));
        assert_eq!(range(Some("bytes=200-"), 100, 1000), None);
        assert_eq!(range(Some("bytes=50-10"), 100, 1000), None);
        assert_eq!(range(Some("bytes=0-"), 0, 1000), None);
        let d = std::env::temp_dir().join(format!("pn-rec-serve-{}.m4a", std::process::id()));
        std::fs::write(&d, b"0123456789").unwrap();
        let (st, ty, cr, body) = serve(&d, Some("bytes=2-4"));
        assert_eq!((st, ty, cr.as_deref(), body.as_slice()), (206, "audio/mp4", Some("bytes 2-4/10"), b"234".as_slice()));
        assert_eq!(serve(&d, Some("bytes=20-")).0, 416);
        assert_eq!(serve(Path::new("C:/no/such.mp4"), None).0, 404);
        let _ = std::fs::remove_file(&d);
    }

    #[test]
    fn consent_follows_the_settings() {
        let st = json!({"settings": {"consentSay": false, "consentChat": true},
                        "consent": {"en": {"plain": "Hi all", "recorded": "Hi all, recorded"}, "uk": {"plain": "Привіт", "recorded": "Привіт, запис"}}});
        assert_eq!(consent_plan(&st, false, true), (false, true, "Hi all, recorded".into()));
        assert_eq!(consent_plan(&st, true, false), (false, true, "Привіт".into()));
        assert_eq!(consent_plan(&json!({}), false, false), (false, false, String::new()));
    }

    #[test]
    fn a_state_change_reaches_the_notify() {
        let sh = new();
        let seen = Arc::new(Mutex::new(vec![]));
        let s2 = seen.clone();
        let n: Notify = Arc::new(move |v: &RecView| s2.lock().unwrap().push(v.state.clone()));
        assert!(start(&sh, "video", "", "", &n).is_err(), "no call yet");
        set(&sh, &n, |g| g.view.state = "choosing".into());
        cancel(&sh, &n);
        assert_eq!(*seen.lock().unwrap(), ["choosing", "off"]);
        assert!(send(&sh, "pause", &n).is_ok(), "nothing running: nothing to do");
        let i = iso_utc();
        assert!(i.len() == 20 && i.ends_with('Z') && &i[10..11] == "T");
    }
}
