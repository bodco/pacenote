//! The Python core as a sidecar (W4 step 2). The shell finds a Python and the core, then runs core commands with the
//! same environment every time: PYTHONUTF8=1 (no cp1251 in pipes and files), LT_SUPPORT_DIR = this line's folder,
//! the speech models in <data>/models. No new API: the shell runs the same scripts the Mac app runs.
//!
//! Where Python and the core come from, first match wins:
//!   1. PN_PYTHON / PN_CORE (developer override)
//!   2. the installed component: <data>/venv (setup.rs) with the core the installer carries (resources/core)
//!   3. debug builds only: the repo this shell was built from (win/spike/.venv and the repo root)

use serde::Serialize;
use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct Core {
    pub python: PathBuf,
    /// The folder holding recorder/src and spikes/m0 (the repo root in development).
    pub root: PathBuf,
    pub source: &'static str,
}

/// What `locate` may look at, so tests do not depend on this computer.
pub struct Probe<'a> {
    pub env: &'a dyn Fn(&str) -> Option<OsString>,
    pub exists: &'a dyn Fn(&Path) -> bool,
    pub dev_repo: Option<PathBuf>,
    /// The core the installer carries (resources/core), when there is one.
    pub bundled: Option<PathBuf>,
}

fn is_core(root: &Path, exists: &dyn Fn(&Path) -> bool) -> bool {
    exists(&root.join("recorder").join("src").join("asr_choice.py"))
}

pub fn locate(data: &Path, p: &Probe) -> Result<Core, String> {
    if let (Some(py), Some(root)) = ((p.env)("PN_PYTHON"), (p.env)("PN_CORE")) {
        let (py, root) = (PathBuf::from(py), PathBuf::from(root));
        if !(p.exists)(&py) {
            return Err(format!("PN_PYTHON does not exist: {}", py.display()));
        }
        if !is_core(&root, p.exists) {
            return Err(format!("PN_CORE has no recorder/src/asr_choice.py: {}", root.display()));
        }
        return Ok(Core { python: py, root, source: "override" });
    }
    if let Some(root) = &p.bundled {
        let py = crate::setup::venv_python(data);
        if (p.exists)(&py) && is_core(root, p.exists) {
            return Ok(Core { python: py, root: root.clone(), source: "installed" });
        }
    }
    if let Some(repo) = &p.dev_repo {
        let py = repo.join("win").join("spike").join(".venv").join("Scripts").join("python.exe");
        if (p.exists)(&py) && is_core(repo, p.exists) {
            return Ok(Core { python: py, root: repo.clone(), source: "repo" });
        }
    }
    Err("The speech engine is not installed yet".into())
}

/// The repo this shell was built from, in debug builds only (src-tauri -> app -> win -> repo).
pub fn dev_repo() -> Option<PathBuf> {
    if cfg!(debug_assertions) {
        Some(Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join(".."))
    } else {
        None
    }
}

/// The core this shell carries: resources/core when installed; in debug builds the staged src-tauri/core.
pub fn bundled_core(resource_dir: Option<PathBuf>) -> Option<PathBuf> {
    let installed = resource_dir.map(|r| r.join("core")).filter(|c| c.join("core.lock").exists());
    installed.or_else(|| {
        let staged = Path::new(env!("CARGO_MANIFEST_DIR")).join("core");
        (cfg!(debug_assertions) && staged.join("core.lock").exists()).then_some(staged)
    })
}

pub fn probe_here(bundled: Option<PathBuf>) -> Result<Core, String> {
    let line = crate::line::current();
    let data = crate::line::data_dir(&line, crate::line::appdata())?;
    let env = |k: &str| std::env::var_os(k);
    let exists = |p: &Path| p.exists();
    locate(&data, &Probe { env: &env, exists: &exists, dev_repo: dev_repo(), bundled })
}

/// The command line of one core step: `python recorder/src/asr_choice.py <cmd> --root <data> --hub <data>/models`.
pub fn asr_choice(core: &Core, data: &Path, cmd: &str) -> Command {
    let mut c = Command::new(&core.python);
    c.arg(core.root.join("recorder").join("src").join("asr_choice.py"))
        .arg(cmd)
        .arg("--root")
        .arg(data)
        .arg("--hub")
        .arg(data.join("models"));
    core_env(&mut c, data);
    c
}

pub fn core_env(c: &mut Command, data: &Path) {
    c.env("PYTHONUTF8", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .env("LT_SUPPORT_DIR", data)
        .env("PACENOTE_WHISPER_HUB", data.join("models"))
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
        c.creation_flags(CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP);
    }
    c.env_remove("PYTHONPATH").env_remove("PYTHONHOME");
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::{HashMap, HashSet};

    fn run(env: HashMap<&str, &str>, files: &[&str], dev: Option<&str>) -> Result<Core, String> {
        let files: HashSet<PathBuf> = files.iter().map(PathBuf::from).collect();
        let e = move |k: &str| env.get(k).map(OsString::from);
        let x = move |p: &Path| files.contains(p);
        let bundled = Some(PathBuf::from(r"C:\Apps\Pacenote Dev\core"));
        locate(Path::new(r"C:\Data\LiveTips-dev"), &Probe { env: &e, exists: &x, dev_repo: dev.map(PathBuf::from), bundled })
    }

    const INST_PY: &str = r"C:\Data\LiveTips-dev\venv\Scripts\python.exe";
    const INST_CORE: &str = r"C:\Apps\Pacenote Dev\core\recorder\src\asr_choice.py";
    const REPO_PY: &str = r"C:\repo\win\spike\.venv\Scripts\python.exe";
    const REPO_CORE: &str = r"C:\repo\recorder\src\asr_choice.py";

    #[test]
    fn the_installed_component_wins_over_the_repo() {
        let c = run(HashMap::new(), &[INST_PY, INST_CORE, REPO_PY, REPO_CORE], Some(r"C:\repo")).unwrap();
        assert_eq!(c.source, "installed");
        assert_eq!(c.python, PathBuf::from(INST_PY));
        assert_eq!(c.root, PathBuf::from(r"C:\Apps\Pacenote Dev\core"));
    }

    #[test]
    fn the_bundled_core_without_its_python_is_not_installed_yet() {
        let e = run(HashMap::new(), &[INST_CORE], None).unwrap_err();
        assert!(e.contains("not installed"));
    }

    #[test]
    fn a_debug_build_falls_back_to_the_repo() {
        let c = run(HashMap::new(), &[REPO_PY, REPO_CORE], Some(r"C:\repo")).unwrap();
        assert_eq!((c.source, c.root), ("repo", PathBuf::from(r"C:\repo")));
    }

    #[test]
    fn a_release_build_without_the_component_says_so() {
        let e = run(HashMap::new(), &[REPO_PY, REPO_CORE], None).unwrap_err();
        assert!(e.contains("not installed"));
    }

    #[test]
    fn the_override_is_checked_not_trusted() {
        let env = HashMap::from([("PN_PYTHON", r"C:\py\python.exe"), ("PN_CORE", r"C:\core")]);
        assert!(run(env.clone(), &[], None).unwrap_err().contains("PN_PYTHON"));
        assert!(run(env.clone(), &[r"C:\py\python.exe"], None).unwrap_err().contains("PN_CORE"));
        let ok = run(env, &[r"C:\py\python.exe", r"C:\core\recorder\src\asr_choice.py"], None).unwrap();
        assert_eq!(ok.source, "override");
    }

    /// The real core of this repo, when its Windows venv is there (skipped otherwise): the shell's command line runs
    /// and the answer is the JSON the Settings screen reads.
    #[test]
    fn the_repo_core_answers_show_with_its_choice() {
        let repo = dev_repo().unwrap();
        let py = repo.join("win").join("spike").join(".venv").join("Scripts").join("python.exe");
        if !py.exists() {
            eprintln!("skipped: no win/spike/.venv");
            return;
        }
        let core = Core { python: py, root: repo, source: "repo" };
        let data = std::env::temp_dir().join(format!("pn-w4-{}", std::process::id()));
        std::fs::create_dir_all(&data).unwrap();
        let out = asr_choice(&core, &data, "show").output().unwrap();
        let _ = std::fs::remove_dir_all(&data);
        assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
        let v: serde_json::Value = serde_json::from_slice(&out.stdout).unwrap();
        assert_eq!(v["model"], "Systran/faster-whisper-small");
        assert_eq!(v["source"], "default");
    }

    #[test]
    fn a_core_step_gets_utf8_the_line_folder_and_its_model_cache() {
        let core = Core { python: PathBuf::from(REPO_PY), root: PathBuf::from(r"C:\repo"), source: "repo" };
        let data = Path::new(r"C:\Data\LiveTips-dev");
        let c = asr_choice(&core, data, "show");
        let args: Vec<_> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(args, [REPO_CORE, "show", "--root", r"C:\Data\LiveTips-dev", "--hub", r"C:\Data\LiveTips-dev\models"]);
        let env: HashMap<_, _> = c
            .get_envs()
            .map(|(k, v)| (k.to_string_lossy().into_owned(), v.map(|v| v.to_string_lossy().into_owned())))
            .collect();
        assert_eq!(env["PYTHONUTF8"].as_deref(), Some("1"));
        assert_eq!(env["LT_SUPPORT_DIR"].as_deref(), Some(r"C:\Data\LiveTips-dev"));
        assert_eq!(env["PACENOTE_WHISPER_HUB"].as_deref(), Some(r"C:\Data\LiveTips-dev\models"));
    }
}
