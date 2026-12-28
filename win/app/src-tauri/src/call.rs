//! One call (W4 step 5), the Windows counterpart of CallEngine.start/stop on the Mac: the shell writes
//! control/start.json and runs `transcriber.py --from-control` from the line's folder, reads state/status.json for the
//! window, and ends the call with control/stop (the recorder's protocol). A recorder that does not finish in time is
//! killed; its Job Object ends every child (audiocap.exe) with it.

use serde::Serialize;
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

/// How long the recorder may take after control/stop (it drains the speech queue and writes the transcript's end).
pub const STOP_GRACE: Duration = Duration::from_secs(180);

#[derive(Debug, Clone, Default, serde::Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct StartArgs {
    pub title: String,
    /// The call's main language, the person's own ("en", "yue"); the call's languages are this plus `other_langs`.
    pub me_lang: String,
    #[serde(default)]
    pub other_langs: Vec<String>,
    #[serde(default)]
    pub mic_device: Option<String>,
    /// The window language, for the service lines of the transcript.
    #[serde(default)]
    pub ui_lang: Option<String>,
    /// W8: the preparation made in Start call (the sheet's base, checked by prep::valid_base); the shell adopts it, it is not part of start.json.
    #[serde(default)]
    pub prep_base: Option<String>,
    /// W13 (D2): the calendar event of the meeting; one call per event across host apps (the core's call_lock)
    #[serde(default)]
    pub event_id: Option<String>,
    /// W13 (B25): the event's end (ms since 1970), for the time coach's minutes left
    #[serde(default)]
    pub event_end_ms: Option<i64>,
    /// C9: the event's start (ms since 1970) and its meeting link, for the Google Meet record after the call
    #[serde(default)]
    pub event_start_ms: Option<i64>,
    #[serde(default)]
    pub meet_link: Option<String>,
    /// PB-388: the event's calendar uid (iCalUID, else its id), the source of the key the phone calendar upload makes
    #[serde(default)]
    pub event_uid: Option<String>,
    /// W15 (A16, PB-130): continue the last ended call (its stored request plus `resume_file`, from the core).
    #[serde(default)]
    pub continue_call: bool,
    /// W14: the meeting type (auto, presentation, ...), as Start call on the Mac writes it.
    #[serde(default)]
    pub call_type: Option<String>,
    /// W15 (D1): who the call is with (auto, client, team), as Start call on the Mac.
    #[serde(default)]
    pub audience: Option<String>,
    /// W15 (D1): the PM's role in an interview (observer, interviewer, coach).
    #[serde(default)]
    pub hiring_role: Option<String>,
    /// W14 (B17): Sales mode of this call: {enabled, method, planned_min}.
    #[serde(default)]
    pub sales: Option<Value>,
    /// W14 (A18): what this call records from its start: off, audio or video.
    #[serde(default)]
    pub recording: Option<String>,
    /// W14 (A19): the source chosen in Start call (window:<hwnd>, display:<id>) and its name.
    #[serde(default)]
    pub rec_source: Option<String>,
    #[serde(default)]
    pub rec_label: Option<String>,
    /// W14 (B18): the deck read before the call (its id in <data>/decks), its talk becomes the call's.
    #[serde(default)]
    pub deck: Option<String>,
    /// The planned length in minutes (the talk's time and Sales' next step).
    #[serde(default)]
    pub planned_min: Option<u32>,
    /// W15 (A15): Start recording when the other side speaks (the window opens first, `control/go` starts it now), as
    /// the Mac's Start call (MenuBar standby).
    #[serde(default)]
    pub standby: Option<bool>,
    /// W15 (A15, PB-268): the call comes from a calendar event with a meeting link, so the PM's own speech starts a
    /// standby call too.
    #[serde(default)]
    pub meeting_event: Option<bool>,
}

/// PB-388: the calendar event a call started from, as the core's call_sync keeps it ({"uid", "start_ms"}), taken from
/// the start's arguments (a later move or delete of the event never changes it). None without both.
pub fn event_ref(a: &StartArgs) -> Option<Value> {
    let uid = a.event_uid.as_deref().map(str::trim).filter(|u| !u.is_empty())?;
    let start = a.event_start_ms?;
    Some(json!({ "uid": uid, "start_ms": start }))
}

/// The meeting types Start call offers (the Mac's call_type values the engine and the recorder know).
pub const CALL_TYPES: &[&str] = &["auto", "presentation", "interview", "transcript"];
/// W15 (D1): the audiences and interview roles of Start call (CallSetup.swift, transcriber normalize_meeting).
pub const AUDIENCES: &[&str] = &["auto", "client", "team"];
pub const HIRING_ROLES: &[&str] = &["observer", "interviewer", "coach"];

fn lang(s: &str) -> Option<String> {
    let s = s.trim().to_ascii_lowercase();
    (s.len() >= 2 && s.len() <= 3 && s.chars().all(|c| c.is_ascii_lowercase())).then_some(s)
}

/// The start request, as the Mac app writes it: the recorder shows no prompter (the shell has its own window) and
/// names its files <stem>.app.* so the Cowork skill can record the same call.
pub fn start_request(a: &StartArgs, project_dir: &Path) -> Result<Value, String> {
    let title = a.title.trim();
    if title.is_empty() {
        return Err("Give the call a title".into());
    }
    let me = lang(&a.me_lang).ok_or("Choose your language")?;
    let mut langs = vec![me.clone()];
    for l in a.other_langs.iter().filter_map(|l| lang(l)) {
        if !langs.contains(&l) && langs.len() < crate::calllang::MAX {
            langs.push(l);
        }
    }
    let me_langs = crate::calllang::me_langs(&langs);
    let mic = match a.mic_device.as_deref() {
        Some("builtin") => "builtin".to_string(),
        Some(d) if d.starts_with("uid:") && d.len() > 4 => d.to_string(),
        _ => "default".to_string(),
    };
    let ui = if a.ui_lang.as_deref() == Some("uk") { "uk" } else { "en" };
    let mut r = json!({
        "project_dir": project_dir.display().to_string(),
        "title": title.chars().take(200).collect::<String>(),
        "me_lang": me,
        "langs": langs,
        "me_langs": me_langs,
        "mic_device": mic,
        "prompter": false,
        "stem_suffix": ".app",
        "ui_lang": ui,
    });
    if let Some(t) = a.call_type.as_deref().filter(|t| CALL_TYPES.contains(t) && *t != "auto") {
        r["call_type"] = json!(t);
    }
    if let Some(au) = a.audience.as_deref().filter(|x| AUDIENCES.contains(x) && *x != "auto") {
        r["audience"] = json!(au);
    }
    if r.get("call_type").and_then(|v| v.as_str()) == Some("interview") {
        r["hiring_role"] = json!(a.hiring_role.as_deref().filter(|x| HIRING_ROLES.contains(x)).unwrap_or("observer"));
    }
    if let Some(s) = a.sales.as_ref().filter(|s| s.get("enabled").and_then(|v| v.as_bool()) == Some(true)) {
        let method: String = s.get("method").and_then(|v| v.as_str()).unwrap_or("").chars().filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-').take(30).collect();
        let mut o = json!({"enabled": true, "method": method});
        if let Some(m) = s.get("planned_min").and_then(|v| v.as_u64()).or(a.planned_min.map(u64::from)) {
            o["planned_min"] = json!(m.clamp(5, 600));
        }
        r["sales"] = o;
    }
    if let Some(m) = a.planned_min {
        r["planned_min"] = json!(m.clamp(5, 600));
    }
    match a.recording.as_deref() {
        Some(k @ ("audio" | "video")) => r["recording"] = json!(k),
        _ => {}
    }
    if let Some(s) = a.rec_source.as_deref().filter(|s| s.starts_with("window:") || s.starts_with("display:")) {
        r["rec_source"] = json!(s);
        r["rec_label"] = json!(a.rec_label.clone().unwrap_or_default().chars().take(200).collect::<String>());
    }
    if let Some(d) = a.deck.as_deref().filter(|d| !d.is_empty()) {
        r["deck"] = json!(d);
    }
    // W15 (A15): standby is sent only when on (a request without it records at once, as before)
    if a.standby == Some(true) {
        r["standby"] = json!(true);
        if a.meeting_event == Some(true) {
            r["meeting_event"] = json!(true);
        }
    }
    Ok(r)
}

/// W15 (A15): Start in the tips window or the strip during standby: `control/go` (Prompter.startClicked).
pub fn request_go(data: &Path) -> Result<(), String> {
    let control = data.join("control");
    fs::create_dir_all(&control).map_err(|e| e.to_string())?;
    fs::write(control.join("go"), b"").map_err(|e| format!("control/go: {e}"))
}

/// W15 (A22, PB-262): the recorder saved the call and transcribes its tail in the background (status stopped with
/// `finishing`): the call ends for the window now (CallTail.savedWithTail).
pub fn saved_with_tail(s: &Value) -> bool {
    s.get("state").and_then(|v| v.as_str()) == Some("stopped") && s.get("finishing").and_then(|v| v.as_bool()) == Some(true)
}

/// W15 (A22): `transcriber.py --finish-tails` for the tail a quit left (CallEngine.finishLeftTails), to recorder.log.
pub fn tail_finisher(python: &Path, data: &Path) -> Result<Command, String> {
    let script = data.join("src").join("transcriber.py");
    if !script.exists() {
        return Err("The recorder is not installed yet".into());
    }
    let mut f = Command::new(python);
    f.arg(&script).arg("--finish-tails").current_dir(data);
    crate::sidecar::core_env(&mut f, data);
    let log = fs::OpenOptions::new().create(true).append(true).open(data.join("logs").join("recorder.log")).map_err(|e| format!("recorder.log: {e}"))?;
    let log2 = log.try_clone().map_err(|e| e.to_string())?;
    f.stdout(log).stderr(log2);
    Ok(f)
}

fn write_atomic(path: &Path, bytes: &[u8]) -> Result<(), String> {
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, bytes).map_err(|e| format!("{}: {e}", tmp.display()))?;
    fs::rename(&tmp, path).map_err(|e| format!("{}: {e}", path.display()))
}

/// control/start.json written, the last call's status and a stale stop removed, the project folder made.
pub fn prepare(data: &Path, req: &Value) -> Result<(), String> {
    let control = data.join("control");
    for d in [control.clone(), data.join("logs"), data.join("state")] {
        fs::create_dir_all(&d).map_err(|e| format!("{}: {e}", d.display()))?;
    }
    if let Some(p) = req["project_dir"].as_str() {
        fs::create_dir_all(p).map_err(|e| format!("{p}: {e}"))?;
    }
    let _ = fs::remove_file(data.join("state").join("status.json"));
    let _ = fs::remove_file(control.join("stop"));
    let body = serde_json::to_vec_pretty(req).map_err(|e| e.to_string())?;
    write_atomic(&control.join("start.json"), &body)
}

/// `python <data>/src/transcriber.py --from-control`, run in the line's folder (its ROOT), output to logs/recorder.log.
pub fn recorder(python: &Path, data: &Path) -> Result<Command, String> {
    let script = data.join("src").join("transcriber.py");
    if !script.exists() {
        return Err("The recorder is not installed yet: update the speech engine".into());
    }
    let log = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(data.join("logs").join("recorder.log"))
        .map_err(|e| format!("recorder.log: {e}"))?;
    let log2 = log.try_clone().map_err(|e| e.to_string())?;
    let mut c = Command::new(python);
    c.arg(&script).arg("--from-control").current_dir(data);
    crate::sidecar::core_env(&mut c, data);
    c.stdout(log).stderr(log2);
    // PB-356 (P-22): the recorder works below the call app and the browser; `creation_flags` replaces, so all flags are set here.
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(RECORDER_FLAGS);
    }
    Ok(c)
}

/// CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP (as `sidecar::core_env`) | BELOW_NORMAL_PRIORITY_CLASS.
pub const RECORDER_FLAGS: u32 = 0x0800_0000 | 0x0000_0200 | 0x0000_4000;

pub fn request_stop(data: &Path) -> Result<(), String> {
    let control = data.join("control");
    fs::create_dir_all(&control).map_err(|e| e.to_string())?;
    fs::write(control.join("stop"), b"").map_err(|e| format!("control/stop: {e}"))
}

pub fn read_status(data: &Path) -> Option<Value> {
    let t = fs::read(data.join("state").join("status.json")).ok()?;
    serde_json::from_slice(&t).ok()
}

/// What the window shows of a running call, from status.json (numbers and states only, never transcript text).
#[derive(Debug, Clone, Serialize, PartialEq, Default)]
#[serde(rename_all = "camelCase")]
pub struct CallView {
    pub state: String,
    pub title: String,
    pub file: String,
    pub started_at: String,
    pub lines: u64,
    pub mic: String,
    pub system_audio: String,
    /// Seconds of speech waiting for the speech model; the transcript is this far behind.
    pub queue_s: f64,
    pub behind: bool,
    pub call_audio: Option<String>,
    /// PB-293: "ok", "blocked" (Windows blocks the microphone) or "zeros" (only digital zeros for 60 s).
    pub mic_audio: Option<String>,
    pub errors: Vec<String>,
}

pub fn view(s: &Value) -> CallView {
    let st = |k: &str| s.get(k).and_then(|v| v.as_str()).unwrap_or("").to_string();
    CallView {
        state: st("state"),
        title: st("title"),
        file: st("file"),
        started_at: st("started_at"),
        lines: s.get("lines").and_then(|v| v.as_u64()).unwrap_or(0),
        mic: st("mic"),
        system_audio: st("system_audio"),
        queue_s: s.get("queue_s").and_then(|v| v.as_f64()).unwrap_or(0.0),
        behind: s.get("asr_behind").and_then(|v| v.as_bool()).unwrap_or(false),
        call_audio: s.get("call_audio").and_then(|v| v.as_str()).map(str::to_string),
        mic_audio: s.get("mic_audio").and_then(|v| v.as_str()).map(str::to_string),
        errors: s
            .get("errors")
            .and_then(|v| v.as_array())
            .map(|a| a.iter().filter_map(|e| e.as_str().map(str::to_string)).take(5).collect())
            .unwrap_or_default(),
    }
}

/// Where calls are recorded when no project is chosen: Documents\<product name>.
pub fn default_project_dir(documents: &Path, product: &str) -> PathBuf {
    documents.join(product)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-call-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    fn args(title: &str, me: &str, other: &[&str]) -> StartArgs {
        StartArgs { title: title.into(), me_lang: me.into(), other_langs: other.iter().map(|s| s.to_string()).collect(), ..Default::default() }
    }

    #[test]
    fn recorder_runs_below_normal_and_keeps_the_core_flags() {
        assert_eq!(RECORDER_FLAGS & 0x0000_4000, 0x0000_4000, "BELOW_NORMAL_PRIORITY_CLASS");
        assert_eq!(RECORDER_FLAGS & 0x0800_0000, 0x0800_0000, "CREATE_NO_WINDOW");
        assert_eq!(RECORDER_FLAGS & 0x0000_0200, 0x0000_0200, "CREATE_NEW_PROCESS_GROUP");
    }

    #[test]
    fn the_request_is_the_mac_apps_request() {
        let r = start_request(&args(" Weekly sync with Northwind ", "en", &["uk", "en", "x y"]), Path::new("C:/calls")).unwrap();
        assert_eq!(r["title"], "Weekly sync with Northwind");
        assert_eq!(r["langs"], json!(["en", "uk"]));
        assert_eq!(r["me_lang"], "en");
        assert_eq!(r["me_langs"], json!(["en", "uk"]), "the microphone switches between Ukrainian and English");
        let r2 = start_request(&args("Call", "pl", &["de", "yue", "fr", "es", "it"]), Path::new("C:/calls")).unwrap();
        assert_eq!((r2["langs"].clone(), r2["me_langs"].clone()), (json!(["pl", "de", "yue", "fr", "es"]), json!(["pl"])));
        assert_eq!(r["prompter"], false);
        assert_eq!(r["stem_suffix"], ".app");
        assert_eq!(r["mic_device"], "default");
        assert_eq!(r["ui_lang"], "en");
        assert!(start_request(&args("  ", "en", &[]), Path::new("C:/calls")).is_err());
        assert!(start_request(&args("Call", "english!", &[]), Path::new("C:/calls")).is_err());
        let mut a = args("Call", "uk", &[]);
        a.mic_device = Some("uid:{0.0.1}.{x}".into());
        a.ui_lang = Some("uk".into());
        a.prep_base = Some("C:/calls/live/x/prep-x".into());
        let r = start_request(&a, Path::new("C:/calls")).unwrap();
        assert!(r.get("prep_base").is_none(), "the preparation is the shell's, never the recorder's request");
        assert_eq!((r["mic_device"].as_str(), r["ui_lang"].as_str()), (Some("uid:{0.0.1}.{x}"), Some("uk")));
    }

    #[test]
    fn modes_and_recording_go_into_the_request_checked() {
        let mut a = args("Q4 review", "en", &[]);
        a.call_type = Some("presentation".into());
        a.sales = Some(serde_json::json!({"enabled": true, "method": "bant; rm", "planned_min": 2}));
        a.recording = Some("video".into());
        a.rec_source = Some("window:42".into());
        a.rec_label = Some("Zoom - Weekly sync".into());
        a.deck = Some("ab12".into());
        a.planned_min = Some(30);
        let r = start_request(&a, Path::new("C:/calls")).unwrap();
        assert_eq!(r["call_type"], "presentation");
        assert_eq!(r["sales"], serde_json::json!({"enabled": true, "method": "bantrm", "planned_min": 5}));
        assert_eq!((r["recording"].as_str(), r["rec_source"].as_str(), r["deck"].as_str()), (Some("video"), Some("window:42"), Some("ab12")));
        assert_eq!(r["planned_min"], 30);
        let mut b = args("Call", "en", &[]);
        b.call_type = Some("auto".into());
        b.sales = Some(serde_json::json!({"enabled": false}));
        b.recording = Some("everything".into());
        b.rec_source = Some("C:/x".into());
        let r = start_request(&b, Path::new("C:/calls")).unwrap();
        for k in ["call_type", "sales", "recording", "rec_source", "deck"] {
            assert!(r.get(k).is_none(), "{k}");
        }
    }

    #[test]
    fn the_calls_event_goes_to_the_sync_and_never_to_the_recorder() {
        // PB-388: the event's uid and start, from the start's arguments; nothing without both
        let mut a = args("Pricing", "en", &[]);
        a.event_id = Some("g-123".into());
        a.event_uid = Some(" uid-a ".into());
        a.event_start_ms = Some(1_800_000_000_000);
        assert_eq!(event_ref(&a), Some(json!({"uid": "uid-a", "start_ms": 1_800_000_000_000i64})));
        let r = start_request(&a, Path::new("C:/calls")).unwrap();
        assert!(r.get("event_uid").is_none() && !r.to_string().contains("uid-a"), "the start request does not carry it");
        a.event_start_ms = None;
        assert_eq!(event_ref(&a), None);
        a.event_start_ms = Some(1);
        a.event_uid = Some("  ".into());
        assert_eq!(event_ref(&a), None);
        assert_eq!(event_ref(&args("Ad hoc", "en", &[])), None, "a call without an event");
    }

    #[test]
    fn a_request_never_carries_settings_the_recorder_refuses() {
        // transcriber.REQUEST_BLOCKED and *_url: a start request sets call settings only
        let r = start_request(&args("Call", "en", &[]), Path::new("C:/calls")).unwrap();
        assert!(r.as_object().unwrap().keys().all(|k| !k.ends_with("_url")));
    }

    #[test]
    fn prepare_writes_the_request_and_clears_the_last_call() {
        let data = tmp("prep");
        fs::create_dir_all(data.join("state")).unwrap();
        fs::create_dir_all(data.join("control")).unwrap();
        fs::write(data.join("state").join("status.json"), "{}").unwrap();
        fs::write(data.join("control").join("stop"), "").unwrap();
        let req = start_request(&args("Call", "en", &[]), &data.join("calls")).unwrap();
        prepare(&data, &req).unwrap();
        let back: Value = serde_json::from_slice(&fs::read(data.join("control").join("start.json")).unwrap()).unwrap();
        assert_eq!(back, req);
        assert!(!data.join("state").join("status.json").exists());
        assert!(!data.join("control").join("stop").exists());
        assert!(data.join("calls").is_dir() && data.join("logs").is_dir());
        request_stop(&data).unwrap();
        assert!(data.join("control").join("stop").exists());
        let _ = fs::remove_dir_all(&data);
    }

    #[test]
    fn no_recorder_no_start() {
        let data = tmp("norec");
        assert!(recorder(Path::new("python.exe"), &data).unwrap_err().contains("update the speech engine"));
        let _ = fs::remove_dir_all(&data);
    }

    #[test]
    fn the_view_takes_numbers_and_states_only() {
        let s = json!({"state": "recording", "title": "Call", "lines": 12, "mic": "ok", "system_audio": "ok",
                       "queue_s": 7.5, "asr_behind": true, "call_audio": "silent", "errors": ["a", 3, "b"],
                       "file": "C:/x.md", "started_at": "2026-12-16T21:21:42+02:00", "last_question": "secret text"});
        let v = view(&s);
        assert_eq!((v.lines, v.queue_s, v.behind), (12, 7.5, true));
        assert_eq!(v.errors, ["a", "b"]);
        assert_eq!(v.call_audio.as_deref(), Some("silent"));
        assert_eq!(v.mic_audio, None);
        assert_eq!(view(&json!({"mic_audio": "blocked"})).mic_audio.as_deref(), Some("blocked"));
        assert_eq!(serde_json::to_value(view(&json!({"mic_audio": "zeros"}))).unwrap()["micAudio"], "zeros");
        assert!(!serde_json::to_string(&v).unwrap().contains("secret"));
        assert_eq!(view(&json!({})), CallView::default());
    }
}

/// A real call against a real line folder, run by hand only (the mic from a WAV through PN_AUDIO_FILE_MIC):
/// `PN_REAL_DATA=<data> PN_AUDIO_FILE_MIC=<wav> cargo test real_call -- --ignored --nocapture`
#[cfg(test)]
mod real {
    use super::*;

    #[test]
    fn the_audience_and_the_interview_role_go_into_the_request() {
        let p = Path::new("C:/Users/Mike/Documents/Pacenote");
        let mut a = StartArgs { title: "Interview with Emily".into(), me_lang: "en".into(), ..Default::default() };
        a.call_type = Some("interview".into());
        a.audience = Some("client".into());
        let r = start_request(&a, p).unwrap();
        assert_eq!((r["call_type"].as_str(), r["audience"].as_str(), r["hiring_role"].as_str()), (Some("interview"), Some("client"), Some("observer")));
        a.hiring_role = Some("coach".into());
        assert_eq!(start_request(&a, p).unwrap()["hiring_role"], "coach");
        a.call_type = Some("transcript".into());
        a.audience = Some("auto".into());
        let r = start_request(&a, p).unwrap();
        assert_eq!(r["call_type"], "transcript");
        assert!(r.get("audience").is_none() && r.get("hiring_role").is_none(), "auto and no interview send nothing");
        a.audience = Some("boss; rm".into());
        assert!(start_request(&a, p).unwrap().get("audience").is_none());
    }

    #[test]
    fn standby_is_sent_only_when_on_and_a_meeting_event_only_with_it() {
        let p = Path::new("C:/p");
        let mut a = StartArgs { title: "Weekly sync".into(), me_lang: "en".into(), ..Default::default() };
        let r = start_request(&a, p).unwrap();
        assert!(r.get("standby").is_none() && r.get("meeting_event").is_none());
        a.meeting_event = Some(true);
        assert!(start_request(&a, p).unwrap().get("meeting_event").is_none(), "no standby, no meeting_event");
        a.standby = Some(true);
        let r = start_request(&a, p).unwrap();
        assert_eq!((r["standby"].as_bool(), r["meeting_event"].as_bool()), (Some(true), Some(true)));
    }

    #[test]
    fn a_saved_call_with_a_tail_ends_for_the_window() {
        assert!(saved_with_tail(&json!({"state": "stopped", "finishing": true, "file": "x.md"})));
        assert!(!saved_with_tail(&json!({"state": "stopped", "finishing": false})));
        assert!(!saved_with_tail(&json!({"state": "stopped"})));
        assert!(!saved_with_tail(&json!({"state": "stopping", "finishing": true})));
    }

    #[test]
    fn go_starts_a_standby_call() {
        let d = std::env::temp_dir().join(format!("pn-go-{}", std::process::id()));
        request_go(&d).unwrap();
        assert!(d.join("control").join("go").exists());
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    #[ignore]
    fn real_call() {
        let data = PathBuf::from(std::env::var("PN_REAL_DATA").expect("PN_REAL_DATA"));
        let project = std::env::temp_dir().join(format!("pn-real-call-{}", std::process::id()));
        let a = StartArgs { title: "Weekly sync with Northwind".into(), me_lang: "en".into(), ..Default::default() };
        let req = start_request(&a, &project).unwrap();
        prepare(&data, &req).unwrap();
        let mut child = recorder(&crate::setup::venv_python(&data), &data).unwrap().spawn().unwrap();
        crate::job::adopt(&child).unwrap();
        let t = std::time::Instant::now();
        let mut seen = vec![];
        while t.elapsed() < Duration::from_secs(30) {
            if let Some(v) = read_status(&data).map(|s| view(&s)) {
                if seen.last() != Some(&v.state) {
                    println!("{:>5.1} s  {}", t.elapsed().as_secs_f64(), v.state);
                    seen.push(v.state.clone());
                }
            }
            std::thread::sleep(Duration::from_millis(500));
        }
        request_stop(&data).unwrap();
        let st = std::time::Instant::now();
        let code = loop {
            if let Some(c) = child.try_wait().unwrap() {
                break c;
            }
            assert!(st.elapsed() < STOP_GRACE, "the recorder did not stop");
            std::thread::sleep(Duration::from_millis(200));
        };
        println!("stopped in {:.1} s: {code}", st.elapsed().as_secs_f64());
        let v = view(&read_status(&data).unwrap());
        println!("final: {} lines, state {}, file {}", v.lines, v.state, v.file);
        assert!(code.success() && seen.contains(&"recording".to_string()) && v.lines > 0);
        println!("{}", fs::read_to_string(&v.file).unwrap());
        let _ = fs::remove_dir_all(&project);
    }
}
