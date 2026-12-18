//! D9 and D10 (docs/parity.md): who holds the microphone, for the core's meeting-end rule and for the offer to start
//! tips. The shell only lists the holders (`audiocap.exe sessions`, WASAPI capture sessions) and writes them to
//! `state/mic-holders.json` every 2 s during a call; the decision (PB-269: held 10 s, released 4 s, ask 5 s, quiet
//! system sound 20 s) runs in the recorder (recorder/src/meeting_end.py). With no call, every 20 s a meeting app
//! (Zoom, Teams) holding the microphone gives one offer per process: a toast and a banner on Home. It never records
//! by itself. Both are on by default and switch off in Settings (`state/meeting.json`).

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::HashSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

pub const STEP_S: u64 = 2;
pub const SUGGEST_EVERY: u64 = 10; // ticks of STEP_S: 20 s, the Mac's AutoStart timer

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Prefs {
    /// D10: stop the call when the meeting ends (the Mac's "Stop the call when the meeting ends").
    #[serde(default = "yes")]
    pub stop_on_end: bool,
    /// D9: suggest starting tips when a meeting app takes the microphone.
    #[serde(default = "yes")]
    pub suggest: bool,
}

fn yes() -> bool {
    true
}

impl Default for Prefs {
    fn default() -> Self {
        Prefs { stop_on_end: true, suggest: true }
    }
}

pub fn prefs_path(data: &Path) -> PathBuf {
    data.join("state").join("meeting.json")
}

pub fn load_prefs(data: &Path) -> Prefs {
    fs::read(prefs_path(data)).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default()
}

pub fn save_prefs(data: &Path, p: &Prefs) -> Result<(), String> {
    let f = prefs_path(data);
    fs::create_dir_all(f.parent().unwrap_or(data)).map_err(|e| e.to_string())?;
    fs::write(&f, serde_json::to_vec_pretty(p).unwrap_or_default()).map_err(|e| format!("{}: {e}", f.display()))
}

#[derive(Debug, Clone, PartialEq)]
pub struct Holder {
    pub pid: u32,
    pub exe: String,
    pub path: String,
}

/// The output of `audiocap sessions`; None when Windows could not say (or the helper failed).
pub fn parse_sessions(out: &str) -> Option<Vec<Holder>> {
    let v: Value = serde_json::from_str(out.trim()).ok()?;
    if v.get("ok").and_then(Value::as_bool) != Some(true) {
        return None;
    }
    let list = v.get("holders")?.as_array()?;
    Some(
        list.iter()
            .filter_map(|h| {
                Some(Holder {
                    pid: h.get("pid")?.as_u64()? as u32,
                    exe: h.get("exe")?.as_str()?.to_string(),
                    path: h.get("path").and_then(Value::as_str).unwrap_or("").to_string(),
                })
            })
            .collect(),
    )
}

fn under(path: &str, dir: &Path) -> bool {
    let d = dir.display().to_string().to_lowercase();
    let d = d.trim_end_matches(['\\', '/']);
    !d.is_empty() && path.to_lowercase().replace('/', "\\").starts_with(&format!("{}\\", d.replace('/', "\\")))
}

/// Pacenote's own processes never count: anything run from the line's folder (the recorder's Python, audiocap.exe,
/// the tips engine) or from the shell's own folder, and the shell itself.
pub fn without_ours(list: Vec<Holder>, data: &Path, shell_dir: Option<&Path>, me: u32) -> Vec<Holder> {
    list.into_iter()
        .filter(|h| h.pid != me && !under(&h.path, data) && !shell_dir.is_some_and(|d| under(&h.path, d)))
        .collect()
}

/// state/mic-holders.json: {"t": <epoch s>, "holders": [exe names] | null}. The core reads it (meeting_end.read_holders).
pub fn holders_json(t: f64, holders: Option<&[Holder]>) -> String {
    let h = holders.map(|l| l.iter().map(|h| h.exe.clone()).collect::<Vec<_>>());
    json!({"t": t, "holders": h}).to_string()
}

/// D9: a meeting app by its exe name (the core's meeting_end.MEETING_APPS). A browser needs a calendar call with its
/// link (the Mac's AutoStart.meetingActive); Windows has no calendar yet (D7), so a browser offers nothing.
pub fn meeting_app(exe: &str) -> Option<&'static str> {
    match exe.to_ascii_lowercase().as_str() {
        "zoom.exe" => Some("Zoom"),
        "ms-teams.exe" | "teams.exe" => Some("Microsoft Teams"),
        _ => None,
    }
}

/// The offer to make now, once per process: the first meeting app not asked about yet.
pub fn next_offer(holders: &[Holder], asked: &HashSet<u32>) -> Option<(u32, &'static str)> {
    holders.iter().find_map(|h| meeting_app(&h.exe).filter(|_| !asked.contains(&h.pid)).map(|a| (h.pid, a)))
}

/// The words of the toasts, in the window's language.
pub struct Texts {
    pub suggest_title: String,
    pub suggest_body: &'static str,
    pub end_title: &'static str,
    pub end_body: &'static str,
}

pub fn texts(lang: &str, app: &str) -> Texts {
    if lang == "uk" {
        Texts {
            suggest_title: format!("{app} використовує мікрофон"),
            suggest_body: "Почати підказки для цього мітингу? Відкрийте Pacenote, щоб почати.",
            end_title: "Мітинг закінчився?",
            end_body: "Зупиняю дзвінок за 5 с. Щоб записувати далі, натисніть Не зупиняти у вікні підказок.",
        }
    } else {
        Texts {
            suggest_title: format!("{app} is using the microphone"),
            suggest_body: "Start tips for this meeting? Open Pacenote to start.",
            end_title: "The meeting has ended?",
            end_body: "Stopping the call in 5 s. To keep recording, click Keep recording in the tips window.",
        }
    }
}

/// The audiocap.exe to ask: the installer's own copy (`<core>\recorder\bin`), which is this build's even before the
/// first call after an update copies it to `<data>\bin` (an older copy there has no `sessions`), else `<data>\bin`.
pub fn audiocap(bundled: Option<&Path>, data: &Path) -> Option<PathBuf> {
    let own = bundled.map(|b| b.join("recorder").join("bin").join("audiocap.exe")).filter(|p| p.is_file());
    own.or_else(|| Some(data.join("bin").join("audiocap.exe")).filter(|p| p.is_file()))
}

/// `audiocap.exe sessions`, without a console window. None when it is missing or Windows cannot say.
pub fn holders_now(exe: &Path) -> Option<Vec<Holder>> {
    let mut c = Command::new(exe);
    c.arg("sessions");
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let out = c.output().ok()?;
    parse_sessions(&String::from_utf8_lossy(&out.stdout))
}

pub fn write_holders(data: &Path, holders: Option<&[Holder]>) -> Result<(), String> {
    let state = data.join("state");
    fs::create_dir_all(&state).map_err(|e| e.to_string())?;
    let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0);
    let tmp = state.join("mic-holders.json.tmp");
    fs::write(&tmp, holders_json(t, holders)).map_err(|e| e.to_string())?;
    fs::rename(&tmp, state.join("mic-holders.json")).map_err(|e| e.to_string())
}

pub fn clear_holders(data: &Path) {
    let _ = fs::remove_file(data.join("state").join("mic-holders.json"));
}

/// The tips page's answer to the meeting-end question (Keep recording, Stop now): control/meetend for the recorder.
pub fn answer(data: &Path, item: &str) -> Result<(), String> {
    let a = match item {
        "keep" => "keep",
        "stop" => "stop",
        _ => return Err(format!("unknown meeting-end answer {item}")),
    };
    let control = data.join("control");
    fs::create_dir_all(&control).map_err(|e| e.to_string())?;
    fs::write(control.join("meetend"), a).map_err(|e| format!("control/meetend: {e}"))
}

/// The page call for status.json's `meeting_end` field ({"left": n} while the recorder asks).
pub fn meet_end_js(status: &Value) -> String {
    match status.get("meeting_end").and_then(|m| m.get("left")).and_then(Value::as_i64) {
        Some(n) => format!("window.LiveTips && LiveTips.setMeetEnd({{left: {}}})", n.max(0)),
        None => "window.LiveTips && LiveTips.setMeetEnd(null)".into(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn h(pid: u32, exe: &str, path: &str) -> Holder {
        Holder { pid, exe: exe.into(), path: path.into() }
    }

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-meeting-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn sessions_parse_and_unknown_is_none() {
        let out = r#"{"ok":true,"holders":[{"pid":42,"exe":"Zoom.exe","path":"C:\\Program Files\\Zoom\\bin\\Zoom.exe"}]}"#;
        assert_eq!(parse_sessions(out), Some(vec![h(42, "Zoom.exe", r"C:\Program Files\Zoom\bin\Zoom.exe")]));
        assert_eq!(parse_sessions(r#"{"ok":true,"holders":[]}"#), Some(vec![]));
        assert_eq!(parse_sessions(r#"{"ok":false,"error":"no COM"}"#), None);
        assert_eq!(parse_sessions(""), None);
    }

    #[test]
    fn our_own_processes_never_count() {
        let data = Path::new(r"C:\Users\Mike\AppData\Roaming\Pacenote");
        let shell = Path::new(r"C:\Users\Mike\AppData\Local\Pacenote");
        let list = vec![
            h(1, "python.exe", r"C:\Users\Mike\AppData\Roaming\Pacenote\venv\Scripts\python.exe"),
            h(2, "audiocap.exe", r"c:\users\mike\appdata\roaming\pacenote\bin\audiocap.exe"),
            h(3, "pacenote-win.exe", r"C:\Users\Mike\AppData\Local\Pacenote\pacenote-win.exe"),
            h(4, "Zoom.exe", r"C:\Users\Mike\AppData\Roaming\Zoom\bin\Zoom.exe"),
            h(5, "Pacenote Dev.exe", r"C:\Users\Mike\AppData\Roaming\Pacenote Dev\x.exe"),
            h(9, "self.exe", ""),
        ];
        let kept: Vec<u32> = without_ours(list, data, Some(shell), 9).iter().map(|h| h.pid).collect();
        assert_eq!(kept, [4, 5]); // another line's folder (Pacenote Dev) is not this one's
    }

    #[test]
    fn the_holders_file_is_what_the_core_reads() {
        let v: Value = serde_json::from_str(&holders_json(1.5, Some(&[h(4, "Zoom.exe", "")]))).unwrap();
        assert_eq!(v, json!({"t": 1.5, "holders": ["Zoom.exe"]}));
        let v: Value = serde_json::from_str(&holders_json(2.0, None)).unwrap();
        assert_eq!(v, json!({"t": 2.0, "holders": null}));
        let d = tmp("holders");
        write_holders(&d, Some(&[])).unwrap();
        let v: Value = serde_json::from_slice(&fs::read(d.join("state").join("mic-holders.json")).unwrap()).unwrap();
        assert_eq!(v["holders"], json!([]));
        clear_holders(&d);
        assert!(!d.join("state").join("mic-holders.json").exists());
    }

    #[test]
    fn one_offer_per_meeting_app_process_and_never_for_a_browser() {
        let mut asked = HashSet::new();
        let list = vec![h(7, "msedge.exe", ""), h(8, "python.exe", ""), h(9, "ms-teams.exe", "")];
        assert_eq!(next_offer(&list, &asked), Some((9, "Microsoft Teams")));
        asked.insert(9);
        assert_eq!(next_offer(&list, &asked), None);
        assert_eq!(next_offer(&[h(10, "ZOOM.EXE", "")], &asked), Some((10, "Zoom")));
        assert_eq!(meeting_app("chrome.exe"), None);
    }

    #[test]
    fn prefs_default_on_and_survive_a_partial_file() {
        let d = tmp("prefs");
        assert_eq!(load_prefs(&d), Prefs::default());
        save_prefs(&d, &Prefs { stop_on_end: false, suggest: true }).unwrap();
        assert_eq!(load_prefs(&d), Prefs { stop_on_end: false, suggest: true });
        fs::write(prefs_path(&d), r#"{"suggest": false}"#).unwrap();
        assert_eq!(load_prefs(&d), Prefs { stop_on_end: true, suggest: false });
        fs::write(prefs_path(&d), "{").unwrap();
        assert_eq!(load_prefs(&d), Prefs::default());
    }

    #[test]
    fn the_answer_goes_to_the_recorder_and_the_ask_to_the_page() {
        let d = tmp("answer");
        answer(&d, "keep").unwrap();
        assert_eq!(fs::read_to_string(d.join("control").join("meetend")).unwrap(), "keep");
        answer(&d, "stop").unwrap();
        assert_eq!(fs::read_to_string(d.join("control").join("meetend")).unwrap(), "stop");
        assert!(answer(&d, "maybe").is_err());
        assert_eq!(meet_end_js(&json!({"meeting_end": {"left": 3}})), "window.LiveTips && LiveTips.setMeetEnd({left: 3})");
        assert_eq!(meet_end_js(&json!({"state": "recording"})), "window.LiveTips && LiveTips.setMeetEnd(null)");
    }

    #[test]
    fn the_installers_audiocap_comes_first() {
        let d = tmp("audiocap");
        let (core, data) = (d.join("core"), d.join("data"));
        assert_eq!(audiocap(Some(&core), &data), None);
        fs::create_dir_all(data.join("bin")).unwrap();
        fs::write(data.join("bin").join("audiocap.exe"), b"old").unwrap();
        assert_eq!(audiocap(Some(&core), &data), Some(data.join("bin").join("audiocap.exe")));
        fs::create_dir_all(core.join("recorder").join("bin")).unwrap();
        fs::write(core.join("recorder").join("bin").join("audiocap.exe"), b"new").unwrap();
        assert_eq!(audiocap(Some(&core), &data), Some(core.join("recorder").join("bin").join("audiocap.exe")));
        assert_eq!(audiocap(None, &data), Some(data.join("bin").join("audiocap.exe")));
    }

    #[test]
    fn toast_words_have_no_em_dash() {
        for l in ["en", "uk"] {
            let t = texts(l, "Zoom");
            for s in [t.suggest_title.as_str(), t.suggest_body, t.end_title, t.end_body] {
                assert!(!s.contains('\u{2014}'), "{s}");
            }
            assert!(t.suggest_title.contains("Zoom"));
        }
    }
}
