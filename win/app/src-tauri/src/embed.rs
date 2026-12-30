//! W15 (parity B16, F5): the built-in embedding engine (the core's `livetips_m0.embed_server`, bge-m3 int8 on ONNX
//! Runtime) on 127.0.0.1:11435, as the Mac's LocalAIService: started when a call or its numbers need it, quits by itself
//! after 10 minutes without use (`--idle-exit`). The launcher file `<data>/state/embed-server.json` lets the core start
//! it too (recorder/src/semantic.py wake_builtin). Nothing leaves the computer.
use crate::setup;
use serde_json::{json, Value};
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

pub const PORT: u16 = 11435;
/// LocalAIService.defaultIdleExit (0.26.3, owner 20.11).
pub const IDLE_EXIT_S: u32 = 600;

/// The start command (LocalAIService.arguments), also written as the launcher file.
pub fn launcher(python: &Path, core: &Path, data: &Path, model_dir: &Path) -> Value {
    json!({
        "python": python,
        "cwd": core.join("spikes").join("m0"),
        "args": ["-m", "livetips_m0.embed_server", "--model-dir", model_dir, "--port", PORT.to_string(), "--idle-exit", IDLE_EXIT_S.to_string()],
        "log": data.join("logs").join("local-ai.log"),
    })
}

fn launcher_path(data: &Path) -> std::path::PathBuf {
    data.join("state").join("embed-server.json")
}

/// Whether the engine answers (GET /api/version).
pub fn ping() -> bool {
    let agent = ureq::AgentBuilder::new().timeout(Duration::from_millis(900)).build();
    agent.get(&format!("http://127.0.0.1:{PORT}/api/version")).call().map(|r| r.status() == 200).unwrap_or(false)
}

/// Starts the engine when the model is installed and nothing answers on the port; waits up to `wait` for it. True when
/// it answers. Without the model the launcher file goes, so the core never wakes an engine that cannot run.
pub fn ensure(python: &Path, core: &Path, data: &Path, wait: Duration) -> bool {
    let Some(pin) = setup::read_localai_pin(core) else { return false };
    if !setup::localai_installed(data, &pin) {
        let _ = std::fs::remove_file(launcher_path(data));
        return false;
    }
    let l = launcher(python, core, data, &setup::localai_dir(data, &pin));
    let _ = std::fs::create_dir_all(data.join("state"));
    let _ = std::fs::create_dir_all(data.join("logs"));
    let _ = std::fs::write(launcher_path(data), serde_json::to_vec_pretty(&l).unwrap_or_default());
    if ping() {
        return true;
    }
    let log = std::fs::OpenOptions::new().create(true).append(true).open(data.join("logs").join("local-ai.log"));
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.embed_server", "--model-dir"])
        .arg(setup::localai_dir(data, &pin))
        .args(["--port", &PORT.to_string(), "--idle-exit", &IDLE_EXIT_S.to_string()])
        .current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env("PYTHONDONTWRITEBYTECODE", "1");
    match log {
        Ok(f) => {
            let e = f.try_clone().map(Stdio::from).unwrap_or_else(|_| Stdio::null());
            c.stdout(Stdio::from(f)).stderr(e);
        }
        Err(_) => {
            c.stdout(Stdio::null()).stderr(Stdio::null());
        }
    }
    // not in the app's job: it outlives a restart of the app and quits by itself when idle
    if c.spawn().is_err() {
        return false;
    }
    let end = Instant::now() + wait;
    while Instant::now() < end {
        if ping() {
            return true;
        }
        std::thread::sleep(Duration::from_millis(300));
    }
    false
}

/// PB-462 (the Mac's LightEmbed): seconds without use after which a released engine quits (its idle watch checks
/// every 5 s; 20 keeps it between the requests of a preparation in the call, the core wakes one at most once in 30 s),
/// and how often a Light call releases it again (an engine something woke on demand is let go too).
pub const LIGHT_RELEASE_S: u32 = 20;
/// After a Light call the quality check wakes the engine; released after it with the recorder's end-of-call limit.
pub const AFTER_CALL_RELEASE: &str = "/api/release?after=40";
pub const LIGHT_EVERY: Duration = Duration::from_secs(60);
/// The states only this call's running recorder writes (a stopped status may be the previous call's).
const LIVE: [&str; 3] = ["loading_model", "recording", "standby"];

/// PB-462: this call's load mode from its live status (PB-354 `load_mode`): Some(true) Light, Some(false) Full, None
/// when not known (not written yet, a recorder before PB-354, a stopped status): then nothing changes, as before.
pub fn light_call(status: &Value) -> Option<bool> {
    fn field<'a>(s: &'a Value, k: &str) -> &'a str {
        s.get(k).and_then(|v| v.as_str()).unwrap_or("")
    }
    if !LIVE.contains(&field(status, "state")) || field(status, "file").is_empty() {
        return None;
    }
    match field(status, "load_mode").to_lowercase().as_str() {
        "light" => Some(true),
        "full" => Some(false),
        _ => None,
    }
}

/// PB-462: what a Light call does with the engine over the call loop's ticks. `step` gives the route to send now:
/// a release at once when the call turns out Light and every LIGHT_EVERY after it, a hold when it turns out Full after
/// a release, nothing otherwise (a Full call or an unknown mode is as before).
#[derive(Default)]
pub struct LightHold {
    released: Option<Instant>,
}

impl LightHold {
    /// The call ended Light (the engine was let go): the quality check's engine is released after it too.
    pub fn was_light(&self) -> bool {
        self.released.is_some()
    }

    pub fn step(&mut self, status: &Value, now: Instant) -> Option<String> {
        match (light_call(status), self.released) {
            (Some(true), None) => {
                self.released = Some(now);
                Some(format!("/api/release?after={LIGHT_RELEASE_S}"))
            }
            (Some(true), Some(at)) if now.duration_since(at) >= LIGHT_EVERY => {
                self.released = Some(now);
                Some(format!("/api/release?after={LIGHT_RELEASE_S}"))
            }
            (Some(false), Some(_)) => {
                self.released = None;
                Some("/api/hold".to_string())
            }
            _ => None,
        }
    }
}

/// PB-462: one lifetime request (/api/release, /api/hold) to the engine on `port`. Never starts it: a port that
/// refuses is an engine that sleeps already. True when it answered 200.
pub fn life_at(port: u16, path: &str) -> bool {
    let agent = ureq::AgentBuilder::new().timeout(Duration::from_millis(900)).build();
    agent.get(&format!("http://127.0.0.1:{port}{path}")).call().map(|r| r.status() == 200).unwrap_or(false)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn st(mode: Option<&str>, state: &str, file: &str) -> Value {
        let mut v = json!({ "state": state, "file": file });
        if let Some(m) = mode {
            v["load_mode"] = json!(m);
        }
        v
    }

    #[test]
    fn only_a_live_status_with_a_known_mode_decides() {
        assert_eq!(light_call(&st(Some("light"), "recording", "C:/calls/x.md")), Some(true));
        assert_eq!(light_call(&st(Some("light"), "loading_model", "C:/calls/x.md")), Some(true));
        assert_eq!(light_call(&st(Some("LIGHT"), "standby", "C:/calls/x.md")), Some(true));
        assert_eq!(light_call(&st(Some("full"), "recording", "C:/calls/x.md")), Some(false));
        assert_eq!(light_call(&st(None, "recording", "C:/calls/x.md")), None, "an old recorder or not written yet");
        assert_eq!(light_call(&st(Some("turbo"), "recording", "C:/calls/x.md")), None);
        assert_eq!(light_call(&st(Some("light"), "stopped", "C:/calls/x.md")), None, "the previous call's status");
        assert_eq!(light_call(&st(Some("light"), "recording", "")), None, "not this call's file yet");
    }

    #[test]
    fn a_light_call_releases_at_once_and_every_minute_a_full_call_never() {
        let t0 = Instant::now();
        let mut h = LightHold::default();
        assert_eq!(h.step(&st(None, "loading_model", "x.md"), t0), None, "the mode is not known yet: as before");
        assert!(!h.was_light());
        assert_eq!(h.step(&st(Some("light"), "recording", "x.md"), t0).as_deref(), Some("/api/release?after=20"));
        assert!(h.was_light(), "the quality check's engine is released after a Light call");
        assert_eq!(h.step(&st(Some("light"), "recording", "x.md"), t0 + Duration::from_secs(30)), None);
        assert_eq!(h.step(&st(Some("light"), "recording", "x.md"), t0 + Duration::from_secs(61)).as_deref(), Some("/api/release?after=20"));
        assert_eq!(h.step(&st(Some("full"), "recording", "x.md"), t0 + Duration::from_secs(62)).as_deref(), Some("/api/hold"));
        assert_eq!(h.step(&st(Some("full"), "recording", "x.md"), t0 + Duration::from_secs(200)), None);
        assert!(!h.was_light());
        let mut full = LightHold::default();
        for s in 0..300 {
            assert_eq!(full.step(&st(Some("full"), "recording", "x.md"), t0 + Duration::from_secs(s)), None, "Full: no change");
        }
        assert!(!full.was_light());
        assert_eq!(AFTER_CALL_RELEASE, "/api/release?after=40");
    }

    #[test]
    fn the_call_loop_lets_the_engine_go_in_a_light_call() {
        let lib = include_str!("lib.rs");
        assert!(lib.contains("let mut light_hold = embed::LightHold::default();"));
        assert!(lib.contains("if let Some(route) = light_hold.step(&s, std::time::Instant::now()) {"));
        assert!(lib.contains("std::thread::spawn(move || embed::life_at(embed::PORT, &route));"));
        assert!(lib.contains("if was_light {\n                    embed::life_at(embed::PORT, embed::AFTER_CALL_RELEASE);"),
            "after a Light call the quality check's engine is released");
    }

    #[test]
    fn the_release_is_sent_and_never_wakes_a_sleeping_engine() {
        use std::io::{Read, Write};
        let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = l.local_addr().unwrap().port();
        let srv = std::thread::spawn(move || {
            let (mut s, _) = l.accept().unwrap();
            let mut buf = [0u8; 1024];
            let n = s.read(&mut buf).unwrap();
            let _ = s.write_all(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 11\r\nConnection: close\r\n\r\n{\"ok\":true}");
            String::from_utf8_lossy(&buf[..n]).lines().next().unwrap_or("").to_string()
        });
        assert!(life_at(port, "/api/release?after=20"));
        assert_eq!(srv.join().unwrap(), "GET /api/release?after=20 HTTP/1.1");
        // a closed port: false, and nothing listens there afterwards (no engine was started)
        let closed = std::net::TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        assert!(!life_at(closed, "/api/release?after=20"));
        assert!(std::net::TcpStream::connect(("127.0.0.1", closed)).is_err());
    }

    #[test]
    fn the_launcher_is_the_macs_command_with_the_idle_exit() {
        let l = launcher(Path::new("C:/py/python.exe"), Path::new("C:/core"), Path::new("C:/data"), Path::new("C:/data/models/bge-m3-int8"));
        let args: Vec<&str> = l["args"].as_array().unwrap().iter().map(|v| v.as_str().unwrap()).collect();
        assert_eq!(args[..3], ["-m", "livetips_m0.embed_server", "--model-dir"]);
        assert_eq!(args[4..], ["--port", "11435", "--idle-exit", "600"]);
        assert!(l["cwd"].as_str().unwrap().replace('\\', "/").ends_with("core/spikes/m0"));
        assert!(l["log"].as_str().unwrap().replace('\\', "/").ends_with("logs/local-ai.log"));
    }

    #[test]
    fn no_engine_and_no_launcher_without_the_model() {
        let data = std::env::temp_dir().join(format!("pn-embed-{}", std::process::id()));
        let core = Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("component");
        std::fs::create_dir_all(data.join("state")).unwrap();
        std::fs::write(launcher_path(&data), "{}").unwrap();
        assert!(!ensure(Path::new("python.exe"), &core, &data, Duration::from_millis(10)));
        assert!(!launcher_path(&data).exists(), "the core must not wake an engine that cannot run");
    }
}
