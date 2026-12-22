//! W15 (parity H10): where this line's data lives, and moving it. The default folder is `%APPDATA%\<dataFolder>`;
//! when the person moves the data, the default folder keeps only `location.json` ({"root": the folder now}) and every
//! part (the shell, the engine and the recorder through LT_SUPPORT_DIR, the core's one-shots) reads the data from
//! `line::data_dir`, which follows it. A move is asked in Settings and runs at the next start, before anything
//! opens a file there, by the Mac's AppFolderMover rules: nothing is overwritten (an item already at the new place
//! stays where it was and is listed; an empty folder there does not count), a folder inside the other is refused,
//! `location.json` itself never moves. At every start the recovery moves the engine parts back to where the data
//! is when they were left in the default folder (AppFolderRecovery.stranded). A folder that is not there (a drive
//! not plugged in) is not used: the data is read from the default folder until it is back.
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};

pub const POINTER: &str = "location.json";
/// The engine parts the recovery carries: Pacenote's own Python, its venv, the models.
const PARTS: [&str; 3] = ["python", "venv", "models"];

#[derive(Debug, Default, PartialEq)]
pub struct Moved {
    pub moved: Vec<String>,
    pub skipped: Vec<String>,
    pub error: Option<String>,
}

fn read(default: &Path) -> Value {
    fs::read_to_string(default.join(POINTER)).ok().and_then(|s| serde_json::from_str(&s).ok()).unwrap_or(Value::Null)
}

fn write(default: &Path, v: &Value) -> Result<(), String> {
    let tmp = default.join(format!("{POINTER}.tmp"));
    fs::create_dir_all(default).map_err(|e| e.to_string())?;
    fs::write(&tmp, serde_json::to_vec_pretty(v).unwrap_or_default()).map_err(|e| e.to_string())?;
    fs::rename(&tmp, default.join(POINTER)).map_err(|e| e.to_string())
}

fn abs(v: &Value) -> Option<PathBuf> {
    let s = v.as_str()?.trim();
    let p = PathBuf::from(s);
    (!s.is_empty() && p.is_absolute()).then_some(p)
}

/// The folder the data is in: the pointer's root when it is an absolute folder that is there, else the default.
pub fn resolve(default: &Path) -> PathBuf {
    match abs(&read(default)["root"]) {
        Some(p) if p.is_dir() => p,
        _ => default.to_path_buf(),
    }
}

fn norm(p: &Path) -> String {
    let s = p.to_string_lossy().replace('/', "\\").trim_end_matches('\\').to_lowercase();
    s
}

fn inside(a: &Path, b: &Path) -> bool {
    let (a, b) = (norm(a), norm(b));
    a.starts_with(&(b.clone() + "\\")) || b.starts_with(&(a + "\\"))
}

fn empty_dir(p: &Path) -> bool {
    p.is_dir() && fs::read_dir(p).map(|mut d| d.next().is_none()).unwrap_or(false)
}

fn copy_tree(src: &Path, dst: &Path) -> std::io::Result<()> {
    if src.is_dir() {
        fs::create_dir_all(dst)?;
        for e in fs::read_dir(src)? {
            let e = e?;
            copy_tree(&e.path(), &dst.join(e.file_name()))?;
        }
        Ok(())
    } else {
        fs::copy(src, dst).map(|_| ())
    }
}

/// One item to its new place: a rename, or across drives a copy and then the old one removed.
fn carry(src: &Path, dst: &Path) -> Result<(), String> {
    if fs::rename(src, dst).is_ok() {
        return Ok(());
    }
    if let Err(e) = copy_tree(src, dst) {
        let _ = if dst.is_dir() { fs::remove_dir_all(dst) } else { fs::remove_file(dst) };
        return Err(e.to_string());
    }
    let gone = if src.is_dir() { fs::remove_dir_all(src) } else { fs::remove_file(src) };
    gone.map_err(|e| format!("copied, the old copy stays: {e}"))
}

/// The venv names its Python by full path (pyvenv.cfg): after a move it names the moved one.
fn fix_venv(old: &Path, new: &Path) {
    let cfg = new.join("venv").join("pyvenv.cfg");
    let Ok(s) = fs::read_to_string(&cfg) else { return };
    let (o, n) = (old.to_string_lossy().to_string(), new.to_string_lossy().to_string());
    let out: String = s
        .split_inclusive('\n')
        .map(|l| {
            let key = l.split('=').next().unwrap_or("").trim();
            if ["home", "executable", "command"].contains(&key) && l.to_lowercase().contains(&o.to_lowercase()) {
                replace_ci(l, &o, &n)
            } else {
                l.to_string()
            }
        })
        .collect();
    if out != s {
        let _ = fs::write(&cfg, out);
    }
}

fn replace_ci(s: &str, from: &str, to: &str) -> String {
    let (ls, lf) = (s.to_lowercase(), from.to_lowercase());
    let mut out = String::new();
    let mut i = 0;
    while let Some(j) = ls[i..].find(&lf) {
        out.push_str(&s[i..i + j]);
        out.push_str(to);
        i += j + from.len();
    }
    out.push_str(&s[i..]);
    out
}

/// AppFolderMover.move: the items of `old` (all, or `only`) into `new`; nothing overwritten.
pub fn move_items(old: &Path, new: &Path, only: Option<&[&str]>) -> Moved {
    let mut r = Moved::default();
    if norm(old) == norm(new) || !old.is_dir() {
        return r;
    }
    if inside(old, new) {
        r.error = Some("inside".into());
        return r;
    }
    if let Err(e) = fs::create_dir_all(new) {
        r.error = Some(format!("cannot create {}: {e}", new.display()));
        return r;
    }
    let mut items: Vec<_> = fs::read_dir(old).map(|d| d.flatten().map(|e| e.file_name().to_string_lossy().to_string()).collect()).unwrap_or_default();
    items.sort();
    for item in items {
        if item == POINTER || item.starts_with(&format!("{POINTER}.")) || only.is_some_and(|o| !o.contains(&item.as_str())) {
            continue;
        }
        let (src, dst) = (old.join(&item), new.join(&item));
        if dst.exists() && !(empty_dir(&dst) && fs::remove_dir(&dst).is_ok()) {
            r.skipped.push(item);
            continue;
        }
        match carry(&src, &dst) {
            Ok(()) => r.moved.push(item),
            Err(e) => r.skipped.push(format!("{item} ({e})")),
        }
    }
    if r.moved.iter().any(|m| m == "venv" || m == "python") {
        fix_venv(old, new);
    }
    r
}

fn parts(root: &Path) -> usize {
    root.join("python").join("python.exe").is_file() as usize + root.join("venv").join("pyvenv.cfg").is_file() as usize
}

/// The running Pacenote of this line holds `location.json.lock` open with no sharing, so a second start (the single
/// instance hands it over) or a restart that comes before the old process ended never moves the data under it.
/// Waits up to `wait_ms` for the old one to end.
pub fn hold(default: &Path, wait_ms: u64) -> Option<fs::File> {
    let path = default.join(format!("{POINTER}.lock"));
    let _ = fs::create_dir_all(default);
    let mut waited = 0;
    loop {
        let mut o = fs::OpenOptions::new();
        o.read(true).write(true).create(true);
        #[cfg(windows)]
        {
            use std::os::windows::fs::OpenOptionsExt;
            o.share_mode(0);
        }
        match o.open(&path) {
            Ok(f) => return Some(f),
            Err(_) if waited < wait_ms => {
                std::thread::sleep(std::time::Duration::from_millis(250));
                waited += 250;
            }
            Err(_) => return None,
        }
    }
}

/// At start, before anything opens a file in the data folder: a move asked in Settings, then the recovery, only
/// while this process holds the lock. Returns what to write to the log.
pub fn at_start(default: &Path) -> Vec<String> {
    static HELD: std::sync::OnceLock<fs::File> = std::sync::OnceLock::new();
    if HELD.get().is_none() {
        match hold(default, 10_000) {
            Some(f) => {
                let _ = HELD.set(f);
            }
            None => return vec!["data folder: another Pacenote runs; nothing moved".into()],
        }
    }
    let mut log = vec![];
    let mut p = read(default);
    if let Some(to) = abs(&p["pending"]) {
        let from = resolve(default);
        let r = move_items(&from, &to, None);
        log.push(format!("data folder: moving {} to {}: moved {:?}, left {:?}, error {:?}", from.display(), to.display(), r.moved, r.skipped, r.error));
        let ok = r.error.is_none();
        let root = if ok { to.clone() } else { from.clone() };
        p = json!({
            "root": if norm(&root) == norm(default) { Value::Null } else { json!(root.display().to_string()) },
            "last": {"from": from.display().to_string(), "to": to.display().to_string(), "moved": r.moved, "skipped": r.skipped, "error": r.error},
        });
        if let Err(e) = write(default, &p) {
            log.push(format!("data folder: location.json not written: {e}"));
        }
    }
    let eff = resolve(default);
    if norm(&eff) != norm(default) && parts(default) > parts(&eff) {
        let r = move_items(default, &eff, Some(&PARTS));
        log.push(format!("data folder: the engine parts were in {}, moved to {}: {:?}, left {:?}", default.display(), eff.display(), r.moved, r.skipped));
    }
    if abs(&p["root"]).is_some_and(|r| !r.is_dir()) {
        log.push(format!("data folder: {} is not there; using {} until it is back", p["root"].as_str().unwrap_or(""), default.display()));
    }
    log
}

/// Settings > Data folder: where the data is, the move waiting for the next start, the last move's result.
pub fn view(default: &Path) -> Value {
    let p = read(default);
    let now = resolve(default);
    json!({
        "current": now.display().to_string(),
        "default": default.display().to_string(),
        "isDefault": norm(&now) == norm(default),
        "missing": abs(&p["root"]).filter(|r| !r.is_dir()).map(|r| r.display().to_string()),
        "pending": abs(&p["pending"]).map(|r| r.display().to_string()),
        "last": p.get("last").cloned().unwrap_or(Value::Null),
    })
}

/// Asks for a move at the next start (`to` empty: back to the default folder). The Mac's rule: typing a path never
/// creates folders, so its parent must be there; a folder inside the data or holding it is refused now.
pub fn ask(default: &Path, to: &str) -> Result<Value, String> {
    let now = resolve(default);
    let target = if to.trim().is_empty() { default.to_path_buf() } else { PathBuf::from(to.trim()) };
    if !target.is_absolute() {
        return Err("not_absolute".into());
    }
    if norm(&target) == norm(&now) {
        return Err("same".into());
    }
    if inside(&now, &target) {
        return Err("inside".into());
    }
    if !target.parent().is_some_and(|p| p.is_dir()) {
        return Err("no_parent".into());
    }
    if target.is_file() {
        return Err("a_file".into());
    }
    let mut p = read(default);
    if !p.is_object() {
        p = json!({});
    }
    p["pending"] = json!(target.display().to_string());
    write(default, &p)?;
    Ok(view(default))
}

/// Drops a move that has not run yet.
pub fn cancel(default: &Path) -> Result<Value, String> {
    let mut p = read(default);
    if let Some(o) = p.as_object_mut() {
        o.remove("pending");
        write(default, &p)?;
    }
    Ok(view(default))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-h10-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn a_second_holder_waits_and_then_gives_up() {
        let base = tmp("hold");
        let first = hold(&base, 0).expect("the first start holds the lock");
        assert!(hold(&base, 500).is_none(), "a second start does not move anything while the first runs");
        drop(first);
        assert!(hold(&base, 0).is_some());
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn the_pointer_names_the_folder_only_when_it_is_there() {
        let base = tmp("resolve");
        let (def, moved) = (base.join("LiveTips-dev"), base.join("Data"));
        fs::create_dir_all(&def).unwrap();
        assert_eq!(resolve(&def), def);
        write(&def, &json!({"root": moved.display().to_string()})).unwrap();
        assert_eq!(resolve(&def), def, "a folder that is not there is not used");
        fs::create_dir_all(&moved).unwrap();
        assert_eq!(resolve(&def), moved);
        write(&def, &json!({"root": "relative\\x"})).unwrap();
        assert_eq!(resolve(&def), def);
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn a_move_carries_everything_but_the_pointer_and_overwrites_nothing() {
        let base = tmp("move");
        let (old, new) = (base.join("old"), base.join("new"));
        for d in ["state", "venv", "python", "logs"] {
            fs::create_dir_all(old.join(d)).unwrap();
        }
        fs::write(old.join("settings.json"), "{}").unwrap();
        fs::write(old.join(POINTER), "{}").unwrap();
        let home = old.join("python");
        fs::write(old.join("venv").join("pyvenv.cfg"), format!("home = {}\r\nversion = 3.13\r\nexecutable = {}\\python.exe\r\n", home.display(), home.display())).unwrap();
        fs::create_dir_all(new.join("logs")).unwrap();                     // empty: does not count
        fs::create_dir_all(new.join("state")).unwrap();
        fs::write(new.join("state").join("x.json"), "keep").unwrap();      // already there: stays, listed
        let r = move_items(&old, &new, None);
        assert_eq!(r.error, None);
        assert_eq!(r.moved, vec!["logs", "python", "settings.json", "venv"]);
        assert_eq!(r.skipped, vec!["state"]);
        assert!(old.join(POINTER).is_file() && old.join("state").is_dir() && !old.join("venv").exists());
        assert_eq!(fs::read_to_string(new.join("state").join("x.json")).unwrap(), "keep");
        let cfg = fs::read_to_string(new.join("venv").join("pyvenv.cfg")).unwrap();
        assert!(cfg.contains(&format!("home = {}", new.join("python").display())) && cfg.contains("version = 3.13"), "{cfg}");
        assert!(!cfg.contains(&old.display().to_string()));
        assert_eq!(move_items(&new, &new.join("sub"), None).error.as_deref(), Some("inside"));
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn a_move_asked_in_settings_runs_at_start_and_the_recovery_brings_the_engine_back() {
        let base = tmp("start");
        let (def, to) = (base.join("LiveTips-dev"), base.join("D").join("Pacenote"));
        fs::create_dir_all(def.join("state")).unwrap();
        fs::create_dir_all(base.join("D")).unwrap();
        assert_eq!(ask(&def, "relative").unwrap_err(), "not_absolute");
        assert_eq!(ask(&def, &def.join("in").display().to_string()).unwrap_err(), "inside");
        assert_eq!(ask(&def, &base.join("no").join("x").display().to_string()).unwrap_err(), "no_parent");
        let v = ask(&def, &to.display().to_string()).unwrap();
        assert_eq!(v["pending"], to.display().to_string());
        assert_eq!(resolve(&def), def, "nothing moves before the next start");
        at_start(&def);
        assert_eq!(resolve(&def), to);
        assert!(to.join("state").is_dir() && !def.join("state").exists() && def.join(POINTER).is_file());
        assert_eq!(view(&def)["last"]["moved"], json!(["state"]));
        assert!(view(&def)["pending"].is_null());
        // an install that ran in the default folder after the move (stranded parts) is carried to the data
        fs::create_dir_all(def.join("python")).unwrap();
        fs::write(def.join("python").join("python.exe"), "").unwrap();
        fs::create_dir_all(def.join("venv")).unwrap();
        fs::write(def.join("venv").join("pyvenv.cfg"), "home = x\n").unwrap();
        fs::create_dir_all(def.join("other")).unwrap();
        at_start(&def);
        assert!(to.join("python").join("python.exe").is_file() && to.join("venv").is_dir() && def.join("other").is_dir());
        // back to the default folder
        ask(&def, "").unwrap();
        at_start(&def);
        assert_eq!(resolve(&def), def);
        assert!(def.join("state").is_dir() && def.join("python").is_dir() && read(&def)["root"].is_null());
        assert!(cancel(&def).unwrap()["pending"].is_null());
        let _ = fs::remove_dir_all(&base);
    }
}
