//! audiocap.exe - captures one audio source and writes raw 16 kHz mono float32 (little endian) to stdout.
//!
//! The Windows build of recorder/src/audiocap.swift, with the same arguments, so recorder/src/transcriber.py runs it
//! unchanged:
//!   audiocap --source system           what the computer plays (WASAPI loopback of the output device)
//!   audiocap --source mic              the default input; follows a change of the default (a headset on or off)
//!   audiocap --source mic --device builtin     the computer's own microphone, whatever the default input is
//!   audiocap --source mic --device uid:<ID>    one chosen input (IDs from --list-inputs)
//!   audiocap --list-inputs             JSON list of the inputs: uid, name, builtin, default
//!   audiocap --output-running          1 if an app plays to the default output now, else 0
//!   audiocap sessions                  JSON: the processes capturing from a microphone now (D9, D10), see sessions_json
//!   audiocap --source system --seconds 5 > test.raw    a short test run
//!
//! A WAV file can stand in for a device (tests, the demo): --file <wav>, or PN_AUDIO_FILE_MIC / PN_AUDIO_FILE_SYSTEM.
//! It plays in real time; PN_AUDIO_EPOCH_FILE makes a restarted capture resume where a live device would be.
//! PN_LOOPBACK_DEVICE (part of a name) picks the output to capture instead of the default one.
//!
//! Loopback gives no data while nothing plays, so the system source fills those gaps with zeros: the stream stays at
//! real time like the Mac tap, and the recorder's stall watchdog sees a live device.
//! A microphone that Windows blocks (privacy settings, E_ACCESSDENIED) is its own line on stderr, "mic-blocked: ...",
//! and exit code 3, never silence.
//! Diagnostics go to stderr. A closed stdout ends the process quietly.

mod device;
mod wav;

use std::io::Write;
use std::process::ExitCode;

pub const SR: usize = 16_000;
pub const CHUNK: usize = 1_600; // 0.1 s, the size transcriber.Capture reads

pub fn log(s: &str) {
    let t = unsafe { windows::Win32::System::SystemInformation::GetLocalTime() };
    let _ = writeln!(std::io::stderr(), "[audiocap] {:02}:{:02}:{:02} {}", t.wHour, t.wMinute, t.wSecond, s);
}

#[derive(Debug, PartialEq)]
pub enum Mic {
    Default,
    Builtin,
    Uid(String),
}

#[derive(Debug, PartialEq)]
pub enum Cmd {
    Capture { system: bool, mic: Mic, seconds: Option<f64>, file: Option<String> },
    ListInputs,
    OutputRunning,
    Sessions,
}

pub const USAGE: &str = "usage: audiocap --source system|mic [--device default|builtin|uid:<ID>] [--seconds N] [--file <wav>] | --list-inputs | --output-running | sessions";

pub fn parse(args: &[String], env: impl Fn(&str) -> Option<String>) -> Result<Cmd, String> {
    let (mut source, mut mic, mut seconds, mut file) = (None, Mic::Default, None, None);
    let mut i = 0;
    while i < args.len() {
        let a = args[i].as_str();
        let val = |i: usize| args.get(i + 1).cloned().ok_or_else(|| format!("{a} needs a value"));
        match a {
            "--list-inputs" => return Ok(Cmd::ListInputs),
            "--output-running" => return Ok(Cmd::OutputRunning),
            "sessions" | "--sessions" => return Ok(Cmd::Sessions),
            "--source" => {
                let v = val(i)?;
                if v != "mic" && v != "system" {
                    return Err(format!("unknown source {v}"));
                }
                source = Some(v);
                i += 1;
            }
            "--device" => {
                let v = val(i)?;
                mic = if v == "builtin" {
                    Mic::Builtin
                } else if let Some(id) = v.strip_prefix("uid:").filter(|s| !s.is_empty()) {
                    Mic::Uid(id.to_string())
                } else {
                    Mic::Default
                };
                i += 1;
            }
            "--seconds" => {
                let v = val(i)?;
                seconds = Some(v.parse::<f64>().map_err(|_| format!("bad --seconds {v}"))?);
                i += 1;
            }
            "--file" => {
                file = Some(val(i)?);
                i += 1;
            }
            "--mic-backend" => i += 1, // a Mac option (engine or direct); WASAPI has one path
            _ => return Err(format!("unknown argument {a}")),
        }
        i += 1;
    }
    let source = source.ok_or("--source is required")?;
    let system = source == "system";
    let file = file.or_else(|| env(if system { "PN_AUDIO_FILE_SYSTEM" } else { "PN_AUDIO_FILE_MIC" })).filter(|f| !f.is_empty());
    Ok(Cmd::Capture { system, mic, seconds, file })
}

/// The stdout sink: whole float32 samples, at most `limit` of them; false once the reader is gone or the limit is met.
pub struct Out<W: Write> {
    w: W,
    pub sent: u64,
    limit: Option<u64>,
}

impl<W: Write> Out<W> {
    pub fn new(w: W, seconds: Option<f64>) -> Self {
        Out { w, sent: 0, limit: seconds.map(|s| (s.max(0.0) * SR as f64) as u64) }
    }
    pub fn push(&mut self, samples: &[f32]) -> bool {
        let n = match self.limit {
            Some(l) => samples.len().min(l.saturating_sub(self.sent) as usize),
            None => samples.len(),
        };
        let mut bytes = Vec::with_capacity(n * 4);
        for s in &samples[..n] {
            bytes.extend_from_slice(&s.to_le_bytes());
        }
        if self.w.write_all(&bytes).and_then(|_| self.w.flush()).is_err() {
            return false;
        }
        self.sent += n as u64;
        !self.done()
    }
    pub fn done(&self) -> bool {
        self.limit.is_some_and(|l| self.sent >= l)
    }
}

/// One process with an active capture session on a microphone.
#[derive(Debug, PartialEq)]
pub struct Holder {
    pub pid: u32,
    pub exe: String,
    pub path: String,
}

/// `audiocap sessions`: {"ok": true, "holders": [{"pid", "exe", "path"}]} or {"ok": false, "error"} when Windows
/// cannot say (the shell then writes holders null: unknown, never a stop on a guess). One process is listed once.
pub fn sessions_json(r: &Result<Vec<Holder>, String>) -> String {
    match r {
        Ok(list) => {
            let mut seen = std::collections::BTreeSet::new();
            let items: Vec<String> = list
                .iter()
                .filter(|h| seen.insert(h.pid))
                .map(|h| format!("{{\"pid\":{},\"exe\":{},\"path\":{}}}", h.pid, json_str(&h.exe), json_str(&h.path)))
                .collect();
            format!("{{\"ok\":true,\"holders\":[{}]}}", items.join(","))
        }
        Err(e) => format!("{{\"ok\":false,\"error\":{}}}", json_str(e)),
    }
}

pub fn json_str(s: &str) -> String {
    let mut o = String::with_capacity(s.len() + 2);
    o.push('"');
    for c in s.chars() {
        match c {
            '"' => o.push_str("\\\""),
            '\\' => o.push_str("\\\\"),
            '\n' => o.push_str("\\n"),
            '\r' => o.push_str("\\r"),
            '\t' => o.push_str("\\t"),
            c if (c as u32) < 0x20 => o.push_str(&format!("\\u{:04x}", c as u32)),
            c => o.push(c),
        }
    }
    o.push('"');
    o
}

/// 3: Windows blocks the microphone (privacy settings, E_ACCESSDENIED); 2: any other capture failure.
pub const EXIT_BLOCKED: u8 = 3;

pub fn exit_code(error: &str) -> u8 {
    if device::is_blocked(error) {
        EXIT_BLOCKED
    } else {
        2
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let cmd = match parse(&args, |k| std::env::var(k).ok()) {
        Ok(c) => c,
        Err(e) => {
            eprintln!("audiocap: {e}\n{USAGE}");
            return ExitCode::from(64);
        }
    };
    match cmd {
        Cmd::ListInputs => {
            let list = device::list_inputs();
            println!("{list}");
            ExitCode::SUCCESS
        }
        Cmd::OutputRunning => {
            println!("{}", if device::output_running() { "1" } else { "0" });
            ExitCode::SUCCESS
        }
        Cmd::Sessions => {
            let r = device::mic_sessions();
            println!("{}", sessions_json(&r));
            if r.is_ok() { ExitCode::SUCCESS } else { ExitCode::from(2) }
        }
        Cmd::Capture { system, mic, seconds, file } => {
            let mut out = Out::new(std::io::stdout().lock(), seconds);
            let r = match file {
                Some(f) => wav::play(&f, &mut out),
                None => device::capture(system, &mic, &mut out),
            };
            match r {
                Ok(()) => ExitCode::SUCCESS,
                Err(e) => {
                    log(&format!("stopped: {e}"));
                    ExitCode::from(exit_code(&e))
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn p(a: &[&str]) -> Result<Cmd, String> {
        parse(&a.iter().map(|s| s.to_string()).collect::<Vec<_>>(), |_| None)
    }

    #[test]
    fn the_mac_arguments_parse() {
        assert_eq!(p(&["--source", "system"]), Ok(Cmd::Capture { system: true, mic: Mic::Default, seconds: None, file: None }));
        assert_eq!(p(&["--source", "mic", "--device", "builtin"]).unwrap(), Cmd::Capture { system: false, mic: Mic::Builtin, seconds: None, file: None });
        assert_eq!(
            p(&["--source", "mic", "--device", "uid:{0.0.1.00000000}.{abc}", "--seconds", "2.5"]).unwrap(),
            Cmd::Capture { system: false, mic: Mic::Uid("{0.0.1.00000000}.{abc}".into()), seconds: Some(2.5), file: None }
        );
        assert_eq!(p(&["--source", "mic", "--device", "uid:"]).unwrap(), Cmd::Capture { system: false, mic: Mic::Default, seconds: None, file: None });
        assert_eq!(p(&["--source", "mic", "--mic-backend", "direct"]).unwrap(), Cmd::Capture { system: false, mic: Mic::Default, seconds: None, file: None });
        assert_eq!(p(&["--list-inputs"]), Ok(Cmd::ListInputs));
        assert_eq!(p(&["--output-running"]), Ok(Cmd::OutputRunning));
        assert_eq!(p(&["sessions"]), Ok(Cmd::Sessions));
        assert_eq!(p(&["--sessions"]), Ok(Cmd::Sessions));
        assert!(p(&[]).is_err());
        assert!(p(&["--source", "speakers"]).is_err());
        assert!(p(&["--source"]).is_err());
    }

    #[test]
    fn a_file_comes_from_the_source_own_variable() {
        let env = |k: &str| (k == "PN_AUDIO_FILE_SYSTEM").then(|| "them.wav".to_string());
        let sys = parse(&["--source".into(), "system".into()], env).unwrap();
        let mic = parse(&["--source".into(), "mic".into()], env).unwrap();
        assert!(matches!(sys, Cmd::Capture { file: Some(ref f), .. } if f == "them.wav"));
        assert!(matches!(mic, Cmd::Capture { file: None, .. }));
    }

    #[test]
    fn out_stops_at_the_limit_and_writes_little_endian_floats() {
        let mut buf = Vec::new();
        {
            let mut o = Out::new(&mut buf, Some(3.0 / SR as f64));
            assert!(o.push(&[1.0, -0.5]));
            assert!(!o.push(&[0.25, 9.0, 9.0]));
            assert_eq!(o.sent, 3);
        }
        assert_eq!(buf.len(), 12);
        assert_eq!(f32::from_le_bytes(buf[4..8].try_into().unwrap()), -0.5);
        assert_eq!(f32::from_le_bytes(buf[8..12].try_into().unwrap()), 0.25);
    }

    #[test]
    fn a_closed_reader_ends_the_stream() {
        struct Gone;
        impl Write for Gone {
            fn write(&mut self, _: &[u8]) -> std::io::Result<usize> {
                Err(std::io::ErrorKind::BrokenPipe.into())
            }
            fn flush(&mut self) -> std::io::Result<()> {
                Ok(())
            }
        }
        assert!(!Out::new(Gone, None).push(&[0.0]));
    }

    #[test]
    fn a_blocked_microphone_exits_with_its_own_code() {
        let blocked = device::open_error(false, "audio client", "Access is denied. (0x80070005)");
        assert_eq!(exit_code(&blocked), EXIT_BLOCKED);
        assert_eq!(exit_code("read: gone"), 2);
    }

    #[test]
    fn sessions_list_each_process_once_and_say_when_windows_cannot() {
        let h = |pid: u32, exe: &str| Holder { pid, exe: exe.into(), path: format!("C:\\Apps\\{exe}") };
        let ok = sessions_json(&Ok(vec![h(42, "Zoom.exe"), h(42, "Zoom.exe"), h(7, "ms-teams.exe")]));
        assert_eq!(ok, r#"{"ok":true,"holders":[{"pid":42,"exe":"Zoom.exe","path":"C:\\Apps\\Zoom.exe"},{"pid":7,"exe":"ms-teams.exe","path":"C:\\Apps\\ms-teams.exe"}]}"#);
        assert_eq!(sessions_json(&Ok(vec![])), r#"{"ok":true,"holders":[]}"#);
        assert_eq!(sessions_json(&Err("no COM".into())), r#"{"ok":false,"error":"no COM"}"#);
    }

    #[test]
    fn json_strings_are_escaped() {
        assert_eq!(json_str("Mic \"A\"\\B\n"), "\"Mic \\\"A\\\"\\\\B\\n\"");
        assert_eq!(json_str("Мікрофон"), "\"Мікрофон\"");
    }
}
