//! The call agent's optional component (parity: the call agent, Mac setup.sh install:agent): the Claude Agent SDK
//! (claude-agent-sdk, which brings its own Claude Code) in `<data>\venv`, pinned with SHA-256 hashes in
//! `win/component/agent.lock` on top of core.lock (`node win/app/scripts/lock-core.mjs agent`). Settings > Call agent
//! installs it on a click with --require-hashes, checks it and removes it; the tips engine's `livetips_m0.agent` uses
//! it when the call agent is on (without it the deep lookup answers, as on the Mac).

use std::path::{Path, PathBuf};
use std::process::Command;

pub const LOCK: &str = "agent.lock";

pub fn lock_path(core: &Path) -> PathBuf {
    core.join(LOCK)
}

/// `python -c` that prints `OK <version>` when the SDK imports in the venv.
pub fn check_cmd(data: &Path) -> Command {
    let mut c = Command::new(crate::setup::venv_python(data));
    c.args(["-c", "import importlib.metadata as m, claude_agent_sdk; print('OK', m.version('claude-agent-sdk'))"]);
    c.env("PYTHONUTF8", "1").env("PYTHONDONTWRITEBYTECODE", "1");
    c
}

/// The version from the check's output, or None (not installed).
pub fn version_of(out: &str) -> Option<String> {
    out.lines().find_map(|l| l.trim().strip_prefix("OK ").map(|v| v.trim().to_string())).filter(|v| !v.is_empty())
}

/// pip installs exactly the lock's wheels into the venv: hashes required, no other package, binaries only.
pub fn install_cmd(data: &Path, lock: &Path, proxy: Option<&str>) -> Command {
    let mut c = Command::new(crate::setup::venv_python(data));
    c.args(["-m", "pip", "install", "--progress-bar", "off", "--timeout", "30", "--retries", "2"])
        .args(["--require-hashes", "--no-deps", "--only-binary", ":all:", "-r"])
        .arg(lock);
    if let Some(p) = proxy {
        c.env("HTTPS_PROXY", p).env("HTTP_PROXY", p);
    }
    c
}

/// Removes the SDK (its own package; the shared ones stay, as setup.sh remove:agent does).
pub fn remove_cmd(data: &Path) -> Command {
    let mut c = Command::new(crate::setup::venv_python(data));
    c.args(["-m", "pip", "uninstall", "-y", "claude-agent-sdk"]);
    c
}

/// The state Settings shows: whether this build carries the pin, and the installed version.
pub fn status(core: Option<&Path>, data: &Path) -> serde_json::Value {
    let pinned = core.map(|c| lock_path(c).is_file()).unwrap_or(false);
    let version = if crate::setup::venv_python(data).is_file() {
        let mut c = check_cmd(data);
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            c.creation_flags(0x0800_0000);
        }
        c.output().ok().and_then(|o| version_of(&String::from_utf8_lossy(&o.stdout)))
    } else {
        None
    };
    serde_json::json!({"pinned": pinned, "installed": version.is_some(), "version": version})
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_component_is_installed_from_the_pinned_lock_only() {
        let data = Path::new("C:/data");
        let c = install_cmd(data, Path::new("C:/core/agent.lock"), Some("http://proxy:8080"));
        let args: Vec<String> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        for want in ["--require-hashes", "--no-deps", "--only-binary", ":all:", "-r", "C:/core/agent.lock"] {
            assert!(args.iter().any(|a| a == want), "{want}");
        }
        assert!(c.get_program().to_string_lossy().ends_with("python.exe"));
        assert_eq!(version_of("OK 0.2.178\n").as_deref(), Some("0.2.178"));
        assert_eq!(version_of("Traceback ...\nModuleNotFoundError"), None);
        let r: Vec<String> = remove_cmd(data).get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(r, ["-m", "pip", "uninstall", "-y", "claude-agent-sdk"]);
    }

    #[test]
    fn the_repo_pins_the_agent_with_hashes_on_top_of_core_lock() {
        let comp = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../component");
        let lock = std::fs::read_to_string(comp.join(LOCK)).unwrap();
        let core = std::fs::read_to_string(comp.join("core.lock")).unwrap();
        let pins = crate::setup::lock_pins(&lock);
        assert!(pins.iter().any(|p| p.starts_with("claude-agent-sdk==")), "{pins:?}");
        assert!(lock.matches("--hash=sha256:").count() >= pins.len());
        for p in &pins {
            assert!(!core.contains(&format!("{p} \\")), "{p} is in core.lock already");
        }
        let range = std::fs::read_to_string(comp.join("agent.in")).unwrap();
        assert!(range.contains("claude-agent-sdk>=0.2.170,<=0.2.178"), "the Mac's range");
    }
}
