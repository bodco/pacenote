//! One part of a call's recording (RecSession on the Mac): the picture at a steady frame rate, the call's sound and
//! the microphone mixed into one track, written as it goes. Commands come on stdin, one a line: pause, resume,
//! mic off, mic on, source <window:N|display:ID>, stop. Events go to stdout as JSON lines: started, tick (every
//! second), source, warning, saved, error. A closed stdin (the app is gone) saves the part and ends.

use crate::capture::{Capture, Source};
use crate::encode::{hns, VideoCfg, Writer};
use crate::mix::{to_i16, Mixer, SR};
use crate::{json_str, pixels};
use std::io::BufRead;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{channel, Receiver, TryRecvError};
use std::sync::Arc;
use std::time::{Duration, Instant};

#[derive(Debug, Clone, PartialEq)]
pub struct Opts {
    pub out: String,
    pub video: bool,
    pub source: Source,
    pub fps: u32,
    pub max_width: u32,
    pub kbps: u32,
    pub hevc: bool,
    pub audio_kbps: u32,
    /// None: the microphone is not in the recording (Settings > Call recording > Your microphone off).
    pub mic: Option<String>,
    pub mic_muted: bool,
    pub seconds: Option<f64>,
    pub cursor: bool,
}

#[derive(Debug, PartialEq)]
pub enum Cmd {
    Pause,
    Resume,
    Mic(bool),
    Source(Source),
    Stop,
}

pub fn command(line: &str) -> Option<Cmd> {
    let l = line.trim();
    match l {
        "pause" => Some(Cmd::Pause),
        "resume" => Some(Cmd::Resume),
        "mic off" => Some(Cmd::Mic(false)),
        "mic on" => Some(Cmd::Mic(true)),
        "stop" => Some(Cmd::Stop),
        _ => l.strip_prefix("source ").and_then(|s| Source::parse(s.trim()).ok()).map(Cmd::Source),
    }
}

/// The recording's clock: seconds since the start without the paused time.
pub struct Clock {
    start: Instant,
    paused_total: Duration,
    paused_at: Option<Instant>,
}

impl Clock {
    pub fn new(start: Instant) -> Self {
        Clock { start, paused_total: Duration::ZERO, paused_at: None }
    }
    pub fn at(&self, now: Instant) -> f64 {
        let end = self.paused_at.unwrap_or(now);
        (end.saturating_duration_since(self.start).saturating_sub(self.paused_total)).as_secs_f64()
    }
    pub fn pause(&mut self, now: Instant) {
        if self.paused_at.is_none() {
            self.paused_at = Some(now);
        }
    }
    pub fn resume(&mut self, now: Instant) {
        if let Some(p) = self.paused_at.take() {
            self.paused_total += now.saturating_duration_since(p);
        }
    }
    pub fn paused(&self) -> bool {
        self.paused_at.is_some()
    }
}

fn say(s: String) {
    use std::io::Write;
    let mut o = std::io::stdout().lock();
    let _ = writeln!(o, "{s}");
    let _ = o.flush();
}

fn stdin_commands() -> Receiver<Option<Cmd>> {
    let (tx, rx) = channel();
    std::thread::spawn(move || {
        let stdin = std::io::stdin();
        for line in stdin.lock().lines() {
            let Ok(l) = line else { break };
            if let Some(c) = command(&l) {
                if tx.send(Some(c)).is_err() {
                    return;
                }
            }
        }
        let _ = tx.send(None); // the app is gone: save and end
    });
    rx
}

struct Picture {
    cap: Capture,
    out_w: u32,
    out_h: u32,
    last: Option<Vec<u8>>,
    closed_said: bool,
}

impl Picture {
    fn frame(&mut self) -> Option<&Vec<u8>> {
        match self.cap.latest() {
            Ok(Some(f)) => {
                let r = pixels::fit(f.w, f.h, self.out_w, self.out_h);
                let pic = pixels::scale_bgra(&f.bgra, f.w, f.h, f.w as usize * 4, r.2, r.3);
                self.last = Some(pixels::to_nv12(&pic, self.out_w, self.out_h, r));
            }
            Ok(None) => {}
            Err(e) => crate::log(&format!("frame: {e}")),
        }
        if self.cap.closed() && !self.closed_said {
            self.closed_said = true;
            say("{\"event\":\"warning\",\"warning\":\"source_closed\"}".into());
        }
        if self.last.is_none() {
            // nothing yet (a still window gives its first frame at once, but a covered one may not): a black frame
            self.last = Some(pixels::to_nv12(&[], self.out_w, self.out_h, (0, 0, 0, 0)));
        }
        self.last.as_ref()
    }
}

pub fn run(o: Opts) -> Result<(), String> {
    unsafe {
        let _ = windows::Win32::System::WinRT::RoInitialize(windows::Win32::System::WinRT::RO_INIT_MULTITHREADED);
    }
    crate::encode::startup()?;
    let mut picture = None;
    if o.video {
        if !Capture::supported() {
            return Err("screen capture is not supported on this Windows".into());
        }
        let cap = Capture::open(&o.source, o.cursor)?;
        let (sw, sh) = cap.source_size();
        let (w, h) = pixels::output_size(sw, sh, o.max_width);
        picture = Some(Picture { cap, out_w: w, out_h: h, last: None, closed_said: false });
    }
    if let Some(dir) = std::path::Path::new(&o.out).parent() {
        std::fs::create_dir_all(dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    }
    let vcfg = picture.as_ref().map(|p| VideoCfg { w: p.out_w, h: p.out_h, fps: o.fps.clamp(1, 60), kbps: o.kbps, hevc: o.hevc });
    let writer = Writer::open(&o.out, vcfg, o.audio_kbps)?;
    let stop = Arc::new(AtomicBool::new(false));
    let (atx, arx) = channel();
    let mut threads = vec![crate::audio::start(0, true, String::new(), atx.clone(), stop.clone())];
    if let Some(m) = &o.mic {
        threads.push(crate::audio::start(1, false, m.clone(), atx.clone(), stop.clone()));
    }
    drop(atx);
    let mut mixer = Mixer::new(threads.len());
    let cmds = stdin_commands();
    let label = picture.as_ref().map(|p| p.cap.label.clone()).unwrap_or_default();
    say(format!(
        "{{\"event\":\"started\",\"file\":{},\"kind\":\"{}\",\"codec\":\"{}\",\"fragmented\":{},\"width\":{},\"height\":{},\"fps\":{},\"source\":{}}}",
        json_str(&o.out),
        if o.video { "video" } else { "audio" },
        writer.codec,
        writer.fragmented,
        vcfg.map(|c| c.w).unwrap_or(0),
        vcfg.map(|c| c.h).unwrap_or(0),
        vcfg.map(|c| c.fps).unwrap_or(0),
        json_str(&label)
    ));
    let fps = vcfg.map(|c| c.fps).unwrap_or(10) as f64;
    let mut clock = Clock::new(Instant::now());
    let mut muted = o.mic_muted;
    let mut frames: u64 = 0;
    let mut last_tick = 0u64;
    let mut failure = None;
    'main: loop {
        std::thread::sleep(Duration::from_millis(5));
        loop {
            match cmds.try_recv() {
                Ok(Some(Cmd::Stop)) | Ok(None) | Err(TryRecvError::Disconnected) => break 'main,
                Ok(Some(Cmd::Pause)) => clock.pause(Instant::now()),
                Ok(Some(Cmd::Resume)) => {
                    if clock.paused() {
                        clock.resume(Instant::now());
                        mixer.resync();
                    }
                }
                Ok(Some(Cmd::Mic(on))) => muted = !on,
                Ok(Some(Cmd::Source(s))) => {
                    if let Some(p) = picture.as_mut() {
                        match Capture::open(&s, o.cursor) {
                            Ok(c) => {
                                say(format!("{{\"event\":\"source\",\"source\":{}}}", json_str(&c.label)));
                                p.cap = c;
                                p.closed_said = false;
                            }
                            Err(e) => say(format!("{{\"event\":\"warning\",\"warning\":\"source\",\"detail\":{}}}", json_str(&e))),
                        }
                    }
                }
                Err(TryRecvError::Empty) => break,
            }
        }
        let paused = clock.paused();
        let t = clock.at(Instant::now());
        let pos = (t * SR as f64) as u64;
        while let Ok(c) = arx.try_recv() {
            if paused {
                continue;
            }
            if c.source == 1 && muted {
                mixer.push(1, &vec![0.0; c.samples.len()], pos);
            } else {
                mixer.push(c.source, &c.samples, pos);
            }
        }
        if paused {
            continue;
        }
        mixer.fill(pos);
        let at = mixer.written();
        let s = mixer.take();
        if let Err(e) = writer.audio(&to_i16(&s), hns(at as f64 / SR as f64)) {
            failure = Some(e);
            break;
        }
        if let Some(p) = picture.as_mut() {
            // steady frames: a still screen repeats its last frame; a slow moment skips ahead, never piles up
            let due = (t * fps) as u64;
            if due > frames + fps as u64 {
                frames = due;
            }
            while frames <= due {
                let Some(f) = p.frame() else { break };
                if let Err(e) = writer.video(f, hns(frames as f64 / fps), hns(1.0 / fps)) {
                    failure = Some(e);
                    break 'main;
                }
                frames += 1;
            }
        }
        if t as u64 > last_tick {
            last_tick = t as u64;
            say(format!("{{\"event\":\"tick\",\"seconds\":{last_tick}}}"));
        }
        if o.seconds.is_some_and(|lim| t >= lim) {
            break;
        }
    }
    stop.store(true, Ordering::SeqCst);
    let seconds = clock.at(Instant::now());
    if failure.is_none() {
        while let Ok(c) = arx.try_recv() {
            if !clock.paused() {
                mixer.push(c.source, &if c.source == 1 && muted { vec![0.0; c.samples.len()] } else { c.samples }, (seconds * SR as f64) as u64);
            }
        }
        let at = mixer.written();
        let s = mixer.close((seconds * SR as f64) as u64);
        if let Err(e) = writer.audio(&to_i16(&s), hns(at as f64 / SR as f64)) {
            failure = Some(e);
        }
    }
    if let Some(p) = picture.as_ref() {
        p.cap.stop();
    }
    let codec = writer.codec;
    let fin = writer.finish();
    for t in threads {
        let _ = t.join();
    }
    if let Some(e) = failure.or(fin.err()) {
        return Err(e);
    }
    say(format!("{{\"event\":\"saved\",\"file\":{},\"seconds\":{:.2},\"codec\":\"{}\"}}", json_str(&o.out), seconds, codec));
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn commands_parse() {
        assert_eq!(command("pause\r"), Some(Cmd::Pause));
        assert_eq!(command(" resume "), Some(Cmd::Resume));
        assert_eq!(command("mic off"), Some(Cmd::Mic(false)));
        assert_eq!(command("source window:42"), Some(Cmd::Source(Source::Window(42))));
        assert_eq!(command("source display:"), Some(Cmd::Source(Source::Display(String::new()))));
        assert_eq!(command("source nowhere"), None);
        assert_eq!(command("stop"), Some(Cmd::Stop));
        assert_eq!(command("dance"), None);
    }

    #[test]
    fn the_clock_leaves_out_paused_time() {
        let t0 = Instant::now();
        let mut c = Clock::new(t0);
        assert!((c.at(t0 + Duration::from_secs(10)) - 10.0).abs() < 1e-9);
        c.pause(t0 + Duration::from_secs(10));
        assert!((c.at(t0 + Duration::from_secs(25)) - 10.0).abs() < 1e-9);
        c.resume(t0 + Duration::from_secs(30));
        assert!((c.at(t0 + Duration::from_secs(35)) - 15.0).abs() < 1e-9);
        assert!(!c.paused());
    }
}
