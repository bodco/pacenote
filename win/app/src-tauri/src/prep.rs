//! The adoption of a call's preparation (W8, parity D3/D6): at the call's start `prepcall adopt` copies the chosen
//! preparation next to the transcript, where the recorder and the tips engine read it (CallEngine.adoptPrep), and the
//! checks on what the window hands back (a prep-* base and its .brief.md under the project's live folder). The
//! preparation itself runs through `sheet.rs` (the Meeting Sheet, from W13) on the AI route the client picks
//! (`tips::ai_route`: the Claude API key, or Claude Code without one); the old path here that forced the key
//! (`prepcall prepare` with LT_AI_ROUTE=api) had no caller and is gone.

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

/// `python -m livetips_m0.prepcall adopt --base <base> --transcript <md>`: the core copies the files, never over the call's own.
/// G8 (M2): `root` is the project's own folder of a call recorded in the temporary workspace (its preparation is there).
pub fn adopt_command(python: &Path, core: &Path, data: &Path, base: &str, md: &Path, root: Option<&str>) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.prepcall", "adopt", "--base", base, "--transcript"]).arg(md)
        .current_dir(core.join("spikes").join("m0"));
    if let Some(r) = root.filter(|r| !r.is_empty()) {
        c.args(["--root", r]);
    }
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").env("PYTHONDONTWRITEBYTECODE", "1");
    c.stdout(Stdio::null()).stderr(Stdio::null());
    c
}

fn inside(p: &Path, dir: &Path) -> bool {
    match (p.canonicalize(), dir.canonicalize()) {
        (Ok(p), Ok(d)) => p.starts_with(d),
        _ => false,
    }
}

/// A base the window may hand back to the shell: a prep-* name under the project's live folder.
pub fn valid_base(base: &str, project: &Path) -> bool {
    let b = PathBuf::from(base);
    let named = b.file_name().and_then(|n| n.to_str()).is_some_and(|n| n.starts_with("prep-") && !n.contains(".."));
    named && b.parent().is_some_and(|d| inside(d, &project.join("live")))
}

/// The brief's text from the core's result, only from a .brief.md under the project's live folder.
pub fn read_brief(path: &str, project: &Path) -> Result<String, String> {
    let p = PathBuf::from(path);
    if !path.ends_with(".brief.md") || !inside(&p, &project.join("live")) {
        return Err("The preparation's brief is not in the calls folder".into());
    }
    fs::read_to_string(&p).map_err(|e| format!("{}: {e}", p.display()))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-prep-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn only_a_prep_in_the_projects_live_folder_is_taken() {
        let project = tmp("base");
        let folder = project.join("live").join("2026-12-18-sync");
        fs::create_dir_all(folder.join(".work")).unwrap();
        let base = folder.join("prep-2026-12-18-0905-sync");
        fs::write(folder.join(".work").join("prep-2026-12-18-0905-sync.brief.md"), "# Live Brief: Sync").unwrap();
        let brief = folder.join(".work").join("prep-2026-12-18-0905-sync.brief.md");
        assert!(valid_base(&base.display().to_string(), &project));
        assert!(!valid_base(&folder.join("2026-12-18-0905-sync").display().to_string(), &project));
        let elsewhere = tmp("elsewhere");
        assert!(!valid_base(&elsewhere.join("prep-x").display().to_string(), &project));
        assert_eq!(read_brief(&brief.display().to_string(), &project).unwrap(), "# Live Brief: Sync");
        let outside = elsewhere.join("x.brief.md");
        fs::write(&outside, "secret").unwrap();
        assert!(read_brief(&outside.display().to_string(), &project).is_err());
        assert!(read_brief(&folder.join("x.txt").display().to_string(), &project).is_err());
    }
}
