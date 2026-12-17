//! PB-293: is the microphone ready? `pn_mic_check` asks the line's audiocap.exe (`<data>\bin`, the same binary a call
//! uses) for the inputs, whether the output plays, and 1.5 s of the default input; the Windows privacy setting comes
//! from audiocap's exit code 3 (E_ACCESSDENIED) and the consent registry values. `pn_open_privacy_settings` opens
//! Settings > Privacy & security > Microphone. No crates beyond the shell's own: audiocap and reg.exe do the OS work.

use serde::Serialize;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

pub const PRIVACY_URI: &str = "ms-settings:privacy-microphone";
/// How much of the default input the check listens to.
pub const LEVEL_S: &str = "1.5";
/// audiocap.exe: Windows blocks the microphone (win/audiocap, device::BLOCKED).
pub const EXIT_BLOCKED: i32 = 3;
const TIMEOUT: Duration = Duration::from_secs(8);

/// The consent values Windows keeps per user (all apps, then desktop apps) and per device.
const CONSENT: [&str; 3] = [
    r"HKCU\Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone",
    r"HKCU\Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone\NonPackaged",
    r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone",
];

#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct Input {
    /// The value a call start takes as `micDevice` ("uid:<WASAPI id>").
    pub id: String,
    pub name: String,
    pub is_default: bool,
}

/// The contract with the main window (PB-295); `ok` and `message` are for a window that reads only those.
#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct MicCheck {
    /// "allowed" | "denied" | "unknown"
    pub privacy: String,
    pub inputs: Vec<Input>,
    /// Peak of the default input over about 1.5 s in dBFS; None when nothing came or only exact zeros.
    pub level_db: Option<f64>,
    pub output_running: bool,
    pub ok: bool,
    pub message: Option<String>,
}

/// audiocap --list-inputs (uid, name, builtin, default) as the window's inputs.
pub fn parse_inputs(json: &str) -> Vec<Input> {
    let v: serde_json::Value = serde_json::from_str(json.trim()).unwrap_or_default();
    v.as_array()
        .map(|a| {
            a.iter()
                .filter_map(|d| {
                    let uid = d.get("uid")?.as_str().filter(|s| !s.is_empty())?;
                    Some(Input {
                        id: format!("uid:{uid}"),
                        name: d.get("name").and_then(|n| n.as_str()).unwrap_or("").to_string(),
                        is_default: d.get("default").and_then(|b| b.as_bool()).unwrap_or(false),
                    })
                })
                .collect()
        })
        .unwrap_or_default()
}

/// The peak of raw float32 little endian samples in dBFS (one decimal); None for no samples or exact zeros.
pub fn peak_db(raw: &[u8]) -> Option<f64> {
    let peak = raw
        .chunks_exact(4)
        .map(|b| f32::from_le_bytes([b[0], b[1], b[2], b[3]]).abs())
        .filter(|x| x.is_finite())
        .fold(0f32, f32::max);
    (peak > 0.0).then(|| ((20.0 * (peak.min(1.0) as f64).log10()) * 10.0).round() / 10.0)
}

/// The `Value` of one consent key from `reg query <key> /v Value` ("Allow" or "Deny").
pub fn reg_value(out: &str) -> Option<String> {
    out.lines().find_map(|l| {
        let mut w = l.split_whitespace();
        (w.next() == Some("Value") && w.next() == Some("REG_SZ")).then(|| w.collect::<Vec<_>>().join(" "))
    })
}

/// In this order: denied when audiocap says so (exit 3); allowed when the mic gave real samples (they beat any registry
/// value); denied when a consent value is Deny; allowed when every value that exists is Allow; else unknown (exact
/// zeros alone never prove an allowed mic).
pub fn privacy(exit: Option<i32>, consent: &[Option<String>], level_db: Option<f64>) -> &'static str {
    if exit == Some(EXIT_BLOCKED) {
        return "denied";
    }
    if level_db.is_some() {
        return "allowed";
    }
    let known: Vec<_> = consent.iter().flatten().collect();
    if known.iter().any(|v| v.eq_ignore_ascii_case("deny")) {
        return "denied";
    }
    if !known.is_empty() && known.iter().all(|v| v.eq_ignore_ascii_case("allow")) {
        return "allowed";
    }
    "unknown"
}

/// The one line the window shows for the check, or None when the mic is ready.
pub fn message(privacy: &str, inputs: &[Input], level_db: Option<f64>) -> Option<String> {
    if privacy == "denied" {
        return Some("Windows blocks the microphone: open Settings > Privacy & security > Microphone and allow desktop apps".into());
    }
    if inputs.is_empty() {
        return Some("No microphone found: connect one or turn it on in Settings > System > Sound".into());
    }
    if level_db.is_none() {
        return Some("The microphone gives no sound at all: check that it is on and not muted".into());
    }
    None
}

pub fn audiocap(data: &Path) -> PathBuf {
    data.join("bin").join("audiocap.exe")
}

fn hidden(c: &mut Command) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    #[cfg(not(windows))]
    let _ = c;
}

/// Runs a short helper: (exit code, stdout); None when it did not start or did not end in `timeout` (then killed).
fn run(mut c: Command, timeout: Duration) -> Option<(Option<i32>, Vec<u8>)> {
    hidden(&mut c);
    let mut child = c.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().ok()?;
    let _ = crate::job::adopt(&child);
    let mut out = child.stdout.take()?;
    let reader = std::thread::spawn(move || {
        let mut b = Vec::new();
        let _ = out.read_to_end(&mut b);
        b
    });
    let t = Instant::now();
    let status = loop {
        match child.try_wait() {
            Ok(Some(s)) => break Some(s),
            Ok(None) if t.elapsed() < timeout => std::thread::sleep(Duration::from_millis(50)),
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                break None;
            }
        }
    };
    let bytes = reader.join().unwrap_or_default();
    status.map(|s| (s.code(), bytes))
}

fn consent() -> Vec<Option<String>> {
    CONSENT
        .iter()
        .map(|k| {
            let mut c = Command::new("reg");
            c.args(["query", k, "/v", "Value"]);
            run(c, Duration::from_secs(3)).and_then(|(_, b)| reg_value(&String::from_utf8_lossy(&b)))
        })
        .collect()
}

pub fn check(data: &Path) -> Result<MicCheck, String> {
    let exe = audiocap(data);
    if !exe.exists() {
        return Err("The audio helper is not installed yet: update the speech engine".into());
    }
    let cmd = |args: &[&str]| {
        let mut c = Command::new(&exe);
        c.args(args);
        c
    };
    let inputs = run(cmd(&["--list-inputs"]), TIMEOUT).map(|(_, b)| parse_inputs(&String::from_utf8_lossy(&b))).unwrap_or_default();
    let output_running = run(cmd(&["--output-running"]), TIMEOUT).is_some_and(|(_, b)| String::from_utf8_lossy(&b).trim() == "1");
    let (exit, level_db) = match run(cmd(&["--source", "mic", "--seconds", LEVEL_S]), TIMEOUT) {
        Some((code, b)) => (code, peak_db(&b)),
        None => (None, None),
    };
    let privacy = privacy(exit, &consent(), level_db).to_string();
    let message = message(&privacy, &inputs, level_db);
    Ok(MicCheck { ok: message.is_none(), message, privacy, inputs, level_db, output_running })
}

/// `explorer.exe ms-settings:privacy-microphone`: the Settings page, never a path the window names.
pub fn privacy_settings_command() -> Command {
    let mut c = Command::new("explorer.exe");
    c.arg(PRIVACY_URI);
    c
}

#[tauri::command]
pub async fn pn_mic_check() -> Result<MicCheck, String> {
    let data = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
    tauri::async_runtime::spawn_blocking(move || check(&data)).await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub fn pn_open_privacy_settings() -> Result<(), String> {
    privacy_settings_command().spawn().map(|_| ()).map_err(|e| format!("explorer: {e}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn f32s(v: &[f32]) -> Vec<u8> {
        v.iter().flat_map(|x| x.to_le_bytes()).collect()
    }

    #[test]
    fn inputs_come_from_audiocap_list() {
        let j = r#"[{"uid":"{0.0.1.00000000}.{a}","name":"Microphone Array","builtin":true,"default":true},
                    {"uid":"{0.0.1.00000000}.{b}","name":"Headset","builtin":false,"default":false},{"uid":""}]"#;
        let i = parse_inputs(j);
        assert_eq!(i.len(), 2);
        assert_eq!(i[0], Input { id: "uid:{0.0.1.00000000}.{a}".into(), name: "Microphone Array".into(), is_default: true });
        assert!(!i[1].is_default);
        assert!(parse_inputs("not json").is_empty() && parse_inputs("[]").is_empty());
        let v = serde_json::to_value(&i[0]).unwrap();
        assert_eq!((v["id"].as_str(), v["isDefault"].as_bool()), (Some("uid:{0.0.1.00000000}.{a}"), Some(true)));
    }

    #[test]
    fn the_level_is_the_peak_in_dbfs_and_zeros_are_none() {
        assert_eq!(peak_db(&f32s(&[0.0, 0.5, -0.1])), Some(-6.0));
        assert_eq!(peak_db(&f32s(&[0.0, -1.0])), Some(0.0));
        assert_eq!(peak_db(&f32s(&[3e-5, -1e-5])), Some(-90.5)); // a quiet room: a level, not "no sound"
        assert_eq!(peak_db(&f32s(&[0.0; 100])), None);
        assert_eq!(peak_db(&[]), None);
        assert_eq!(peak_db(&[0, 0]), None); // a cut sample is ignored
    }

    #[test]
    fn privacy_takes_audiocap_and_the_consent_values() {
        let s = |v: &str| Some(v.to_string());
        assert_eq!(privacy(Some(3), &[s("Allow"), s("Allow"), None], None), "denied");
        assert_eq!(privacy(Some(0), &[s("Allow"), s("Deny"), None], None), "denied");
        assert_eq!(privacy(Some(0), &[s("Allow"), s("Deny"), None], Some(-40.0)), "allowed"); // real samples win
        assert_eq!(privacy(Some(0), &[None, None, None], Some(-40.0)), "allowed");
        assert_eq!(privacy(Some(0), &[s("Allow"), None, s("Allow")], None), "allowed");
        assert_eq!(privacy(Some(0), &[None, None, None], None), "unknown"); // zeros alone prove nothing
        assert_eq!(privacy(None, &[], None), "unknown");
    }

    #[test]
    fn reg_output_gives_the_value() {
        let out = "\r\nHKEY_CURRENT_USER\\Software\\...\\microphone\r\n    Value    REG_SZ    Deny\r\n\r\n";
        assert_eq!(reg_value(out).as_deref(), Some("Deny"));
        assert_eq!(reg_value("ERROR: The system was unable to find the specified registry key or value."), None);
    }

    #[test]
    fn the_message_names_the_first_problem() {
        let one = vec![Input { id: "uid:x".into(), name: "Mic".into(), is_default: true }];
        assert!(message("denied", &one, Some(-20.0)).unwrap().contains("Privacy & security > Microphone"));
        assert!(message("allowed", &[], Some(-20.0)).unwrap().contains("No microphone"));
        assert!(message("unknown", &one, None).unwrap().contains("no sound"));
        assert_eq!(message("allowed", &one, Some(-60.0)), None);
    }

    #[test]
    fn privacy_settings_open_the_settings_page_only() {
        let c = privacy_settings_command();
        assert_eq!(c.get_program(), "explorer.exe");
        assert_eq!(c.get_args().collect::<Vec<_>>(), [PRIVACY_URI]);
        assert_eq!(PRIVACY_URI, "ms-settings:privacy-microphone");
    }

    #[test]
    fn no_audiocap_no_check() {
        let d = std::env::temp_dir().join(format!("pn-audio-none-{}", std::process::id()));
        assert!(check(&d).unwrap_err().contains("update the speech engine"));
    }
}
