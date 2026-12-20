//! pnmedia.exe - the call recording helper of Pacenote for Windows (the Mac does this inside the app with
//! ScreenCaptureKit, AVFoundation and AppleScript: CallRecorder.swift, RecordingPicker.swift, SlideSync.swift).
//!
//!   pnmedia list [--exclude-pid N]...      JSON: the screens and the windows a recording can take
//!   pnmedia thumb --source window:<hwnd>|display:<id> [--width 240]     JSON: a small picture as a data URL
//!   pnmedia record --out <file.mp4|.m4a> --kind video|audio [--source ...] [--fps 10] [--max-width 1280]
//!                  [--kbps 600] [--codec h264|hevc] [--audio-kbps 96] [--mic default|builtin|uid:<ID>|off]
//!                  [--mic-muted] [--seconds N] [--no-cursor]
//!       commands on stdin (pause, resume, mic off, mic on, source <...>, stop), events on stdout (JSON lines)
//!   pnmedia ppt-follow                     the slide of a running PowerPoint show, a JSON line on every change
//!   pnmedia ppt-thumbs --file <deck.pptx> --out <dir> [--width 320]   NN.png per shown slide, through PowerPoint
//!
//! Which file, quality and source come from the core (livetips_m0.recording plan); this program only records.
//! Diagnostics go to stderr.

mod audio;
mod capture;
mod encode;
mod list;
mod mix;
mod pixels;
mod ppt;
mod record;

use std::io::Write;
use std::process::ExitCode;

pub fn log(s: &str) {
    let t = unsafe { windows::Win32::System::SystemInformation::GetLocalTime() };
    let _ = writeln!(std::io::stderr(), "[pnmedia] {:02}:{:02}:{:02} {}", t.wHour, t.wMinute, t.wSecond, s);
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

#[derive(Debug, PartialEq)]
pub enum Cmd {
    List(Vec<u32>),
    Thumb(capture::Source, u32),
    Record(record::Opts),
    PptFollow,
    PptThumbs { file: String, out: String, width: i32 },
}

pub const USAGE: &str = "usage: pnmedia list | thumb --source <s> | record --out <file> --kind video|audio [...] | ppt-follow | ppt-thumbs --file <pptx> --out <dir>";

pub fn parse(args: &[String]) -> Result<Cmd, String> {
    let cmd = args.first().map(String::as_str).ok_or("a command is required")?;
    let rest = &args[1..];
    let mut kv: Vec<(String, Option<String>)> = vec![];
    let mut i = 0;
    while i < rest.len() {
        let k = rest[i].clone();
        if !k.starts_with("--") {
            return Err(format!("unknown argument {k}"));
        }
        let flag = matches!(k.as_str(), "--mic-muted" | "--no-cursor");
        if flag {
            kv.push((k, None));
            i += 1;
        } else {
            let v = rest.get(i + 1).cloned().ok_or_else(|| format!("{k} needs a value"))?;
            kv.push((k, Some(v)));
            i += 2;
        }
    }
    let get = |k: &str| kv.iter().rev().find(|(a, _)| a == k).and_then(|(_, v)| v.clone());
    let has = |k: &str| kv.iter().any(|(a, _)| a == k);
    let num = |k: &str, d: u32| -> Result<u32, String> { get(k).map(|v| v.parse::<u32>().map_err(|_| format!("bad {k} {v}"))).unwrap_or(Ok(d)) };
    match cmd {
        "list" => Ok(Cmd::List(kv.iter().filter(|(k, _)| k == "--exclude-pid").filter_map(|(_, v)| v.as_ref()?.parse().ok()).collect())),
        "thumb" => Ok(Cmd::Thumb(capture::Source::parse(&get("--source").ok_or("--source is required")?)?, num("--width", 240)?.clamp(32, 1280))),
        "ppt-follow" => Ok(Cmd::PptFollow),
        "ppt-thumbs" => Ok(Cmd::PptThumbs {
            file: get("--file").ok_or("--file is required")?,
            out: get("--out").ok_or("--out is required")?,
            width: num("--width", 320)? as i32,
        }),
        "record" => {
            let kind = get("--kind").unwrap_or_else(|| "video".into());
            if kind != "video" && kind != "audio" {
                return Err(format!("unknown kind {kind}"));
            }
            let codec = get("--codec").unwrap_or_else(|| "h264".into());
            if codec != "h264" && codec != "hevc" {
                return Err(format!("unknown codec {codec}"));
            }
            let mic = get("--mic").unwrap_or_else(|| "default".into());
            let seconds = match get("--seconds") {
                Some(v) => Some(v.parse::<f64>().map_err(|_| format!("bad --seconds {v}"))?),
                None => None,
            };
            Ok(Cmd::Record(record::Opts {
                out: get("--out").ok_or("--out is required")?,
                video: kind == "video",
                source: capture::Source::parse(&get("--source").unwrap_or_else(|| "display:".into()))?,
                fps: num("--fps", 10)?.clamp(1, 60),
                max_width: num("--max-width", 1280)?.clamp(320, 7680),
                kbps: num("--kbps", 600)?.clamp(100, 50_000),
                hevc: codec == "hevc",
                audio_kbps: num("--audio-kbps", 96)?,
                mic: if mic == "off" { None } else { Some(mic) },
                mic_muted: has("--mic-muted"),
                seconds,
                cursor: !has("--no-cursor"),
            }))
        }
        other => Err(format!("unknown command {other}")),
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let cmd = match parse(&args) {
        Ok(c) => c,
        Err(e) => {
            eprintln!("pnmedia: {e}\n{USAGE}");
            return ExitCode::from(64);
        }
    };
    let err = |e: String| {
        println!("{{\"ok\":false,\"event\":\"error\",\"error\":{}}}", json_str(&e));
        ExitCode::from(2)
    };
    match cmd {
        Cmd::List(ex) => {
            println!("{}", list::json(&list::displays(), &list::windows(&ex)));
            ExitCode::SUCCESS
        }
        Cmd::Thumb(src, width) => {
            unsafe {
                let _ = windows::Win32::System::WinRT::RoInitialize(windows::Win32::System::WinRT::RO_INIT_MULTITHREADED);
            }
            match capture::snapshot(&src, std::time::Duration::from_secs(2)) {
                Ok(f) => {
                    let (w, h) = (width, ((f.h as u64 * width as u64 / f.w.max(1) as u64) as u32).max(2));
                    let pic = pixels::scale_bgra(&f.bgra, f.w, f.h, f.w as usize * 4, w, h);
                    println!("{{\"ok\":true,\"width\":{},\"height\":{},\"thumb\":{}}}", f.w, f.h, json_str(&pixels::bmp_data_url(&pic, w, h)));
                    ExitCode::SUCCESS
                }
                Err(e) => err(e),
            }
        }
        Cmd::Record(o) => match record::run(o) {
            Ok(()) => ExitCode::SUCCESS,
            Err(e) => {
                log(&format!("stopped: {e}"));
                err(e)
            }
        },
        Cmd::PptFollow => {
            ppt::follow();
            ExitCode::SUCCESS
        }
        Cmd::PptThumbs { file, out, width } => {
            let _ = std::fs::create_dir_all(&out);
            match ppt::thumbs(&file, &out, width) {
                Ok(n) => {
                    println!("{{\"ok\":true,\"count\":{n}}}");
                    ExitCode::SUCCESS
                }
                Err(e) => err(e),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn p(a: &[&str]) -> Result<Cmd, String> {
        parse(&a.iter().map(|s| s.to_string()).collect::<Vec<_>>())
    }

    #[test]
    fn the_core_plan_arguments_parse() {
        // the same list livetips_m0.recording.plan writes
        let c = p(&["record", "--out", "C:\\P\\video\\x.recording.mp4", "--kind", "video", "--source", "display:", "--fps", "12",
                    "--max-width", "1920", "--kbps", "1200", "--codec", "h264", "--audio-kbps", "96", "--mic", "off"])
        .unwrap();
        let Cmd::Record(o) = c else { panic!() };
        assert!(o.video && !o.hevc && o.mic.is_none() && o.fps == 12 && o.max_width == 1920 && o.cursor);
        let Cmd::Record(a) = p(&["record", "--out", "x.m4a", "--kind", "audio", "--mic", "uid:{0.0.1}", "--mic-muted"]).unwrap() else { panic!() };
        assert!(!a.video && a.mic.as_deref() == Some("uid:{0.0.1}") && a.mic_muted);
        assert!(p(&["record", "--kind", "video"]).is_err());
        assert!(p(&["record", "--out", "x", "--codec", "av1"]).is_err());
        assert!(p(&["record", "--out", "x", "--source", "screen"]).is_err());
    }

    #[test]
    fn other_commands_parse() {
        assert_eq!(p(&["list", "--exclude-pid", "12", "--exclude-pid", "x"]), Ok(Cmd::List(vec![12])));
        assert_eq!(p(&["thumb", "--source", "window:5"]), Ok(Cmd::Thumb(capture::Source::Window(5), 240)));
        assert_eq!(p(&["ppt-follow"]), Ok(Cmd::PptFollow));
        assert!(p(&[]).is_err());
        assert!(p(&["dance"]).is_err());
        assert!(p(&["list", "oops"]).is_err());
    }

    #[test]
    fn json_strings_are_escaped() {
        assert_eq!(json_str("Zoom \"A\"\\B\n"), "\"Zoom \\\"A\\\"\\\\B\\n\"");
    }
}
