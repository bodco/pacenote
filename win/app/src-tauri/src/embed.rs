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

#[cfg(test)]
mod tests {
    use super::*;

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
