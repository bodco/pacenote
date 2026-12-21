//! W4 step 2b: the speech engine component, the counterpart of setup.sh's python and packages steps on the Mac.
//! The installer carries the core (resources/core, staged by scripts/stage-core.mjs) with two pins:
//!   core/python.json  Pacenote's own Python (python-build-standalone: URL, SHA-256, size)
//!   core/core.lock    the core's packages (exact versions with SHA-256 hashes, wheels only)
//! On first start the shell installs them into the line's folder, nothing needs admin rights:
//!   <data>\python         the unpacked Python (swapped in only after it starts; the old one stays on any failure)
//!   <data>\venv           a venv of it, packages from core.lock with --require-hashes
//!   <data>\src, bin, config.json  the recorder, copied from the installer's core as on the Mac (CallEngine.verifyCore):
//!                         its control, state and logs then live next to it in the line's folder, and a file changed
//!                         outside the app is put back before a call
//!   <data>\component.json what was installed (Python version, SHA-256 of the lock), so a new build with new pins
//!                         brings every PC in line by itself, as ComponentRefresher on the Mac.

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

#[derive(Debug, Clone, Deserialize, PartialEq)]
pub struct Pin {
    pub version: String,
    pub url: String,
    pub sha256: String,
    pub size: u64,
    /// What the page calls it ("the voice model"); empty for Python.
    #[serde(default)]
    pub name: String,
    /// W12: the file name in <data>/models (the voice model only).
    #[serde(default)]
    pub file: String,
}

impl Pin {
    fn label(&self) -> &str {
        if self.name.is_empty() {
            "Python"
        } else {
            &self.name
        }
    }
}

/// W12 (parity A13): the voice model's pin (win/component/voices.json), when this build carries one.
pub fn read_voices_pin(core: &Path) -> Option<Pin> {
    let t = fs::read_to_string(core.join("voices.json")).ok()?;
    serde_json::from_str::<Pin>(&t).ok().filter(|p| !p.file.is_empty() && !p.file.contains(['\\', '/', ':']))
}

/// W15 (parity B16, F5): the Local AI model's pin (win/component/localai.json): bge-m3 int8, three files.
#[derive(Debug, Clone, Deserialize, PartialEq)]
pub struct LocalAiPin {
    pub name: String,
    pub dir: String,
    pub files: Vec<Pin>,
}

pub fn read_localai_pin(core: &Path) -> Option<LocalAiPin> {
    let t = fs::read_to_string(core.join("localai.json")).ok()?;
    let p = serde_json::from_str::<LocalAiPin>(&t).ok()?;
    let plain = |s: &str| !s.is_empty() && !s.contains(['\\', '/', ':']) && s != "..";
    (plain(&p.dir) && !p.files.is_empty() && p.files.iter().all(|f| plain(&f.file))).then_some(p)
}

/// Where the core's local_ai and embed_server look for it: <data>/models/<dir> (local_ai.EMBED_DIR).
pub fn localai_dir(data: &Path, pin: &LocalAiPin) -> PathBuf {
    data.join("models").join(&pin.dir)
}

pub fn localai_installed(data: &Path, pin: &LocalAiPin) -> bool {
    let d = localai_dir(data, pin);
    pin.files.iter().all(|f| fs::metadata(d.join(&f.file)).map(|m| m.len() == f.size).unwrap_or(false))
}

/// Downloads the files not there yet into a staging folder, each checked against its size and SHA-256, then moves
/// them into the model folder (setup.sh install:localai). A failed or refused file leaves the others as they were.
pub fn install_localai(data: &Path, pin: &LocalAiPin, say: Say) -> Result<(), String> {
    let dir = localai_dir(data, pin);
    let stage = data.join("stage").join("localai");
    fs::create_dir_all(&stage).map_err(|e| format!("{}: {e}", stage.display()))?;
    fs::create_dir_all(&dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    for f in &pin.files {
        let out = dir.join(&f.file);
        if fs::metadata(&out).map(|m| m.len() == f.size).unwrap_or(false) {
            continue;
        }
        say(format!("Downloading {}...", f.file));
        let part = stage.join(&f.file);
        download(f, &part, say)?;
        fs::rename(&part, &out).or_else(|_| fs::copy(&part, &out).map(|_| ())).map_err(|e| format!("{}: {e}", out.display()))?;
        let _ = fs::remove_file(&part);
    }
    say(format!("{} is installed", pin.name));
    Ok(())
}

/// Where the recorder looks for the voice model: <data>/models/<file> (transcriber.py DEFAULTS speaker_model, ROOT =
/// the line's folder on Windows).
pub fn voice_model(data: &Path, pin: &Pin) -> PathBuf {
    data.join("models").join(&pin.file)
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct Installed {
    pub python: String,
    pub lock: String,
}

#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct Status {
    pub ready: bool,
    /// What an install would do now, for the page ("Python 3.13.18, about 22 MB, and 42 packages").
    pub todo: Vec<String>,
    /// W12: what an install would add that calls do not need (the voice model for speaker names).
    pub extras: Vec<String>,
}

pub fn python_exe(data: &Path) -> PathBuf {
    data.join("python").join("python.exe")
}

pub fn venv_python(data: &Path) -> PathBuf {
    data.join("venv").join("Scripts").join("python.exe")
}

pub fn read_pin(core: &Path) -> Result<Pin, String> {
    let p = core.join("python.json");
    let t = fs::read_to_string(&p).map_err(|e| format!("{}: {e}", p.display()))?;
    serde_json::from_str(&t).map_err(|e| format!("{}: {e}", p.display()))
}

pub fn sha256_hex(bytes: &[u8]) -> String {
    let mut h = Sha256::new();
    h.update(bytes);
    hex(&h.finalize())
}

fn hex(b: &[u8]) -> String {
    b.iter().map(|x| format!("{x:02x}")).collect()
}

/// The pinned packages of a lock file ("name==version" lines).
pub fn lock_pins(lock: &str) -> Vec<String> {
    lock.lines()
        .filter(|l| l.chars().next().is_some_and(|c| c.is_ascii_alphanumeric()))
        .filter_map(|l| l.split_whitespace().next())
        .filter(|p| p.contains("=="))
        .map(String::from)
        .collect()
}

fn read_installed(data: &Path) -> Installed {
    fs::read_to_string(data.join("component.json"))
        .ok()
        .and_then(|t| serde_json::from_str(&t).ok())
        .unwrap_or_default()
}

/// What is missing, without starting anything (a check changes nothing on disk).
pub fn status(data: &Path, core: &Path) -> Result<Status, String> {
    let pin = read_pin(core)?;
    let lock = fs::read(core.join("core.lock")).map_err(|e| format!("core.lock: {e}"))?;
    let have = read_installed(data);
    let mut todo = vec![];
    if have.python != pin.version || !python_exe(data).exists() {
        todo.push(format!("Python {}, about {} MB", pin.version, pin.size / 1_000_000));
    }
    if have.lock != sha256_hex(&lock) || !venv_python(data).exists() {
        todo.push(format!("{} packages", lock_pins(&String::from_utf8_lossy(&lock)).len()));
    }
    let capture = Path::new("bin").join("audiocap.exe");   // W4 step 4: an installer that carries it, a folder without it
    let media = Path::new("bin").join("pnmedia.exe");      // W14: the call recording helper (win/media), the same way
    if !data.join("src").join("transcriber.py").exists()
        || (core.join("recorder").join(&capture).exists() && !data.join(&capture).exists())
        || (core.join("recorder").join(&media).exists() && !data.join(&media).exists())
    {
        todo.push("the recorder".into());
    }
    let mut extras = vec![];
    if let Some(v) = read_voices_pin(core) {
        if !voice_model(data, &v).exists() {
            extras.push(format!("{}, about {} MB", v.label(), v.size / 1_000_000));
        }
    }
    Ok(Status { ready: todo.is_empty(), todo, extras })
}

/// One line of progress for the page: plain text, or "PROGRESS <done> <total> <B|pkg>" as setup.sh prints.
pub type Say<'a> = &'a mut dyn FnMut(String);

/// Copies `r` into `out`, hashing on the way; refuses a size or SHA-256 other than the pin's (a changed file on the
/// server is never unpacked).
pub fn fetch_verified(mut r: impl Read, out: &Path, pin: &Pin, say: Say) -> Result<(), String> {
    let mut f = fs::File::create(out).map_err(|e| format!("{}: {e}", out.display()))?;
    let (mut h, mut done, mut buf, mut last) = (Sha256::new(), 0u64, vec![0u8; 1 << 16], Instant::now());
    loop {
        let n = r.read(&mut buf).map_err(|e| format!("download: {e}"))?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
        f.write_all(&buf[..n]).map_err(|e| e.to_string())?;
        done += n as u64;
        if done > pin.size {
            return Err(format!("the {} download is larger than expected: refused", pin.label()));
        }
        if last.elapsed() > Duration::from_millis(500) {
            say(format!("PROGRESS {done} {} B", pin.size));
            last = Instant::now();
        }
    }
    say(format!("PROGRESS {done} {} B", pin.size));
    if done != pin.size || hex(&h.finalize()) != pin.sha256 {
        return Err(format!("checksum mismatch for {}: refused (the file on the server changed)", pin.label()));
    }
    Ok(())
}

/// Moves `new` into `target`; the old `target` is kept as `<target>.old` until the move worked, then removed.
pub fn swap_in(new: &Path, target: &Path) -> Result<(), String> {
    let old = target.with_extension("old");
    let _ = fs::remove_dir_all(&old);
    if target.exists() {
        fs::rename(target, &old).map_err(|e| format!("{} is in use: {e}", target.display()))?;
    }
    if let Err(e) = fs::rename(new, target) {
        if old.exists() {
            let _ = fs::rename(&old, target);
        }
        return Err(format!("{}: {e}", target.display()));
    }
    let _ = fs::remove_dir_all(&old);
    Ok(())
}

fn quiet(c: &mut Command) -> &mut Command {
    c.env("PYTHONUTF8", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .env("PIP_DISABLE_PIP_VERSION_CHECK", "1")
        .env_remove("PYTHONPATH")
        .env_remove("PYTHONHOME")
        .stdin(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    c
}

/// Runs a step, its output line by line to `on_line`; the error is the last lines it printed.
fn run_lines(c: &mut Command, on_line: &mut dyn FnMut(&str)) -> Result<(), String> {
    let mut child = quiet(c).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().map_err(|e| e.to_string())?;
    let _ = crate::job::adopt(&child);
    let err = child.stderr.take().unwrap();
    let errs = std::thread::spawn(move || BufReader::new(err).lines().map_while(Result::ok).collect::<Vec<_>>());
    let mut tail = vec![];
    for l in BufReader::new(child.stdout.take().unwrap()).lines().map_while(Result::ok) {
        on_line(&l);
        tail.push(l);
        if tail.len() > 8 {
            tail.remove(0);
        }
    }
    let st = child.wait().map_err(|e| e.to_string())?;
    let errs = errs.join().unwrap_or_default();
    if st.success() {
        return Ok(());
    }
    let mut why: Vec<_> = errs.iter().filter(|l| l.contains("ERROR") || l.contains("Error")).cloned().collect();
    if why.is_empty() {
        why = errs.iter().rev().take(4).rev().cloned().collect();
    }
    if why.is_empty() {
        why = tail;
    }
    Err(why.join("\n"))
}

fn download(pin: &Pin, out: &Path, say: Say) -> Result<(), String> {
    let agent = ureq::AgentBuilder::new().timeout_connect(Duration::from_secs(20)).timeout_read(Duration::from_secs(60)).build();
    let mut last = String::new();
    for _ in 0..3 {
        match agent.get(&pin.url).call() {
            Ok(r) => return fetch_verified(r.into_reader(), out, pin, say),
            Err(e) => last = e.to_string(),
        }
        std::thread::sleep(Duration::from_secs(2));
    }
    Err(format!("{} could not be downloaded: {last}", pin.label()))
}

fn install_python(data: &Path, pin: &Pin, stage: &Path, say: Say) -> Result<(), String> {
    say(format!("Downloading Python {}...", pin.version));
    let tgz = stage.join("python.tar.gz");
    download(pin, &tgz, say)?;
    say("Unpacking Python...".into());
    let unpacked = stage.join("unpacked");
    let f = fs::File::open(&tgz).map_err(|e| e.to_string())?;
    // tar's unpack refuses entries outside the folder (absolute paths, ..).
    tar::Archive::new(flate2::read::GzDecoder::new(f)).unpack(&unpacked).map_err(|e| format!("unpack: {e}"))?;
    let new = unpacked.join("python");
    let mut v = String::new();
    run_lines(Command::new(new.join("python.exe")).args(["-c", "import platform, venv, ssl; print(platform.python_version())"]), &mut |l| {
        v = l.trim().to_string()
    })
    .map_err(|e| format!("the new Python does not start: {e}"))?;
    if v != pin.version {
        return Err(format!("the new Python says {v}, pinned {}", pin.version));
    }
    // The venv belongs to the Python it was made from: a new Python gets a new venv.
    let _ = fs::remove_dir_all(data.join("venv"));
    swap_in(&new, &data.join("python"))?;
    say(format!("Python {v} is installed"));
    Ok(())
}

fn install_packages(data: &Path, lock_path: &Path, say: Say) -> Result<(), String> {
    if !venv_python(data).exists() {
        say("Making the Python environment...".into());
        let _ = fs::remove_dir_all(data.join("venv"));
        run_lines(Command::new(python_exe(data)).args(["-m", "venv"]).arg(data.join("venv")), &mut |_| {})
            .map_err(|e| format!("venv: {e}"))?;
    }
    let total = lock_pins(&fs::read_to_string(lock_path).map_err(|e| e.to_string())?).len();
    say(format!("Installing {total} packages..."));
    let mut n = 0;
    run_lines(
        Command::new(venv_python(data))
            .args(["-m", "pip", "install", "--progress-bar", "off", "--require-hashes", "--no-deps", "--only-binary", ":all:", "-r"])
            .arg(lock_path),
        &mut |l| {
            if l.starts_with("Collecting") || l.starts_with("Requirement already satisfied") {
                n += 1;
                say(format!("PROGRESS {n} {total} pkg"));
                say(l.to_string());
            } else if l.starts_with("Installing") || l.starts_with("Successfully") {
                say(l.to_string());
            }
        },
    )
    .map_err(|e| format!("packages: {e}"))
}

/// Brings the component in line with the pins: Python first, then the packages; each step only when needed.
pub fn install(data: &Path, core: &Path, say: Say) -> Result<(), String> {
    let pin = read_pin(core)?;
    let lock_path = core.join("core.lock");
    let lock = sha256_hex(&fs::read(&lock_path).map_err(|e| format!("core.lock: {e}"))?);
    fs::create_dir_all(data).map_err(|e| e.to_string())?;
    let mut have = read_installed(data);
    let stage = data.join(format!(".install-{}", std::process::id()));
    let _ = fs::remove_dir_all(&stage);
    fs::create_dir_all(&stage).map_err(|e| e.to_string())?;
    let r = (|| {
        if have.python != pin.version || !python_exe(data).exists() {
            install_python(data, &pin, &stage, say)?;
            have = Installed { python: pin.version.clone(), lock: String::new() };
            write_installed(data, &have)?;
        }
        if have.lock != lock || !venv_python(data).exists() {
            install_packages(data, &lock_path, say)?;
            have.lock = lock.clone();
            write_installed(data, &have)?;
        }
        // W12: the voice model for speaker names (optional: a failed download leaves the call working without names)
        if let Some(v) = read_voices_pin(core) {
            let model = voice_model(data, &v);
            if !model.exists() {
                say(format!("Downloading {}...", v.label()));
                let part = stage.join(&v.file);
                let got = download(&v, &part, say).and_then(|_| {
                    fs::create_dir_all(model.parent().unwrap_or(data)).map_err(|e| e.to_string())?;
                    fs::rename(&part, &model).or_else(|_| fs::copy(&part, &model).map(|_| ())).map_err(|e| format!("{}: {e}", model.display()))
                });
                match got {
                    Ok(()) => say(format!("{} is installed", v.label())),
                    Err(e) => say(format!("{e}. Calls work without speaker names; Install again later.")),
                }
            }
        }
        let put = verify_core(core, data)?;
        if !put.is_empty() {
            say(format!("Recorder files placed: {}", put.len()));
        }
        say("The speech engine is ready".into());
        Ok(())
    })();
    let _ = fs::remove_dir_all(&stage);
    r
}

/// status, after putting the recorder in step when that is the only thing missing: an update that brings a new helper
/// (bin/pnmedia.exe) or module while Python and the packages stay as they were needs no install step from the person,
/// the same byte copy Start call does (verify_core). Anything else left to do stays for Settings.
pub fn refreshed(data: &Path, core: &Path) -> Result<Status, String> {
    let st = status(data, core)?;
    if st.todo.len() == 1 && st.todo[0] == "the recorder" && python_exe(data).exists() && venv_python(data).exists() {
        verify_core(core, data)?;
        return status(data, core);
    }
    Ok(st)
}

/// The recorder files the line's folder runs from (the Mac's verifyCore list, plus the Windows speech backend). Every
/// other module the installer carries in recorder/src is copied too (recorder_files), so a new import of the
/// transcriber (PB-255 heard_variants) never misses on Windows.
pub const RECORDER_FILES: &[&str] = &[
    "src/transcriber.py", "src/semantic.py", "src/fromfile.py", "src/fetchlink.py", "src/call_layout.py",
    "src/rehearsal_memory.py", "src/translate.py", "src/asr_choice.py", "src/whisper_fw.py", "src/prompter.html",
    "bin/read_delta.py", "bin/audiocap.exe", "bin/pnmedia.exe", "bin/lt",
];

/// RECORDER_FILES plus every .py and .html file in <rec>/src, sorted, each once.
pub fn recorder_files(rec: &Path) -> Vec<String> {
    let mut v: Vec<String> = RECORDER_FILES.iter().map(|f| f.to_string()).collect();
    if let Ok(rd) = fs::read_dir(rec.join("src")) {
        for e in rd.flatten() {
            let name = e.file_name().to_string_lossy().into_owned();
            let ok = e.file_type().map(|t| t.is_file()).unwrap_or(false) && (name.ends_with(".py") || name.ends_with(".html"));
            let rel = format!("src/{name}");
            if ok && !v.contains(&rel) {
                v.push(rel);
            }
        }
    }
    v.sort();
    v
}

/// Copies every recorder file whose bytes differ from the installer's copy (core/recorder/<rel>) into <data>/<rel>,
/// through a temporary file, and config.json when the folder has none (it is the person's settings after that).
/// -> the files it put. A file missing from the installer is skipped (an older build).
pub fn verify_core(core: &Path, data: &Path) -> Result<Vec<String>, String> {
    let rec = core.join("recorder");
    let mut put = vec![];
    let mut files: Vec<(String, bool)> = recorder_files(&rec).into_iter().map(|f| (f, true)).collect();
    files.push(("config.json".into(), false));
    for (rel, keep_in_step) in files {
        let rel = rel.as_str();
        let src = rec.join(rel);
        let Ok(want) = fs::read(&src) else { continue };
        let dst = data.join(rel);
        match fs::read(&dst) {
            Ok(have) if have == want || !keep_in_step => continue,
            _ => {}
        }
        if let Some(dir) = dst.parent() {
            fs::create_dir_all(dir).map_err(|e| format!("{}: {e}", dir.display()))?;
        }
        let tmp = dst.with_extension("new");
        fs::write(&tmp, &want).map_err(|e| format!("{}: {e}", tmp.display()))?;
        fs::rename(&tmp, &dst).map_err(|e| format!("{}: {e}", dst.display()))?;
        put.push(rel.to_string());
    }
    Ok(put)
}

fn write_installed(data: &Path, have: &Installed) -> Result<(), String> {
    let t = serde_json::to_string_pretty(have).map_err(|e| e.to_string())?;
    fs::write(data.join("component.json"), t + "\n").map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-setup-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    fn pin_of(bytes: &[u8]) -> Pin {
        Pin { version: "3.13.18".into(), url: "x".into(), sha256: sha256_hex(bytes), size: bytes.len() as u64, name: String::new(), file: String::new() }
    }

    #[test]
    fn the_repo_pins_parse_and_the_lock_has_hashes_for_every_package() {
        let comp = Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("component");
        let pin = read_pin(&comp).unwrap();
        assert!(pin.url.starts_with("https://github.com/astral-sh/python-build-standalone/releases/download/"));
        assert!(pin.url.contains(&pin.version.to_string()) && pin.url.contains("x86_64-pc-windows-msvc"));
        assert_eq!(pin.sha256.len(), 64);
        let lock = fs::read_to_string(comp.join("core.lock")).unwrap();
        let pins = lock_pins(&lock);
        assert!(pins.iter().any(|p| p.starts_with("faster-whisper==")), "{pins:?}");
        assert!(!pins.iter().any(|p| p.starts_with("mlx")), "no Mac-only packages");
        // every pinned package is followed by at least one hash (pip --require-hashes refuses otherwise)
        assert_eq!(lock.matches("==").count(), pins.len());
        assert!(lock.matches("--hash=sha256:").count() >= pins.len());
    }

    #[test]
    fn the_local_ai_model_is_the_macs_pinned_files_in_the_core_s_folder() {
        let comp = Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("component");
        let p = read_localai_pin(&comp).unwrap();
        // the same files and hashes as the Mac's setup.sh install:localai, the folder the core's local_ai reads
        let sh = fs::read_to_string(comp.join("..").join("..").join("app").join("Resources").join("setup.sh")).unwrap();
        for f in &p.files {
            assert!(sh.contains(&format!("{}:{}", f.url.trim_start_matches("https://huggingface.co/Xenova/bge-m3/resolve/main/"), f.sha256)), "{}", f.file);
        }
        let la = fs::read_to_string(comp.join("..").join("..").join("spikes").join("m0").join("livetips_m0").join("local_ai.py")).unwrap();
        assert!(la.contains(&format!("Path(\"models\") / \"{}\"", p.dir)));
        let data = tmp("la-data");
        assert!(!localai_installed(&data, &p));
        fs::create_dir_all(localai_dir(&data, &p)).unwrap();
        for f in &p.files {
            fs::write(localai_dir(&data, &p).join(&f.file), "short").unwrap();
        }
        assert!(!localai_installed(&data, &p), "a file of another size is not the model");
        let core = tmp("la-core");
        fs::write(core.join("localai.json"), r#"{"name":"x","dir":"..","files":[{"version":"v","url":"u","sha256":"s","size":1,"file":"a"}]}"#).unwrap();
        assert!(read_localai_pin(&core).is_none(), "the folder stays inside models");
    }

    #[test]
    fn the_voice_model_is_pinned_and_asked_for_until_it_is_in_the_models_folder() {
        let comp = Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("component");
        let v = read_voices_pin(&comp).unwrap();
        assert!(v.url.starts_with("https://github.com/k2-fsa/sherpa-onnx/releases/download/") && v.url.ends_with(&v.file));
        assert_eq!((v.sha256.len(), v.label()), (64, "the voice model"));
        // the same file name the recorder looks for (transcriber.py DEFAULTS speaker_model)
        let tr = fs::read_to_string(comp.join("..").join("..").join("recorder").join("src").join("transcriber.py")).unwrap();
        assert!(tr.contains(&format!("\"speaker_model\": \"models/{}\"", v.file)));
        let (data, core) = (tmp("vm-data"), tmp("vm-core"));
        fs::copy(comp.join("voices.json"), core.join("voices.json")).unwrap();
        fs::write(core.join("python.json"), r#"{"version":"3.13.18","url":"u","sha256":"s","size":22000000}"#).unwrap();
        fs::write(core.join("core.lock"), "").unwrap();
        let st = status(&data, &core).unwrap();
        assert_eq!(st.extras, ["the voice model, about 26 MB"]);
        assert!(!st.todo.iter().any(|t| t.contains("voice")), "calls never wait for the voice model");
        fs::create_dir_all(data.join("models")).unwrap();
        fs::write(voice_model(&data, &v), "patched in place by the recorder").unwrap();
        assert!(status(&data, &core).unwrap().extras.is_empty());
        let mut bad = v.clone();
        bad.sha256 = "0".repeat(64);
        bad.size = 4;
        let e = fetch_verified(&b"abcd"[..], &data.join("x"), &bad, &mut |_| {}).unwrap_err();
        assert!(e.contains("the voice model"), "{e}");
        let _ = (fs::remove_dir_all(&data), fs::remove_dir_all(&core));
    }

    #[test]
    fn a_download_is_unpacked_only_with_the_pinned_size_and_checksum() {
        let d = tmp("fetch");
        let body = b"python-build-standalone".to_vec();
        let mut lines = vec![];
        fetch_verified(&body[..], &d.join("ok"), &pin_of(&body), &mut |l| lines.push(l)).unwrap();
        assert_eq!(lines.last().unwrap(), &format!("PROGRESS {0} {0} B", body.len()));
        let mut changed = body.clone();
        changed[0] ^= 1;
        let e = fetch_verified(&changed[..], &d.join("bad"), &pin_of(&body), &mut |_| {}).unwrap_err();
        assert!(e.contains("checksum mismatch"), "{e}");
        let e = fetch_verified(&[&body[..], b"more"].concat()[..], &d.join("big"), &pin_of(&body), &mut |_| {}).unwrap_err();
        assert!(e.contains("larger"), "{e}");
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn a_swap_replaces_the_old_folder_and_leaves_no_old_copy() {
        let d = tmp("swap");
        fs::create_dir_all(d.join("python")).unwrap();
        fs::write(d.join("python").join("v"), "old").unwrap();
        fs::create_dir_all(d.join("new")).unwrap();
        fs::write(d.join("new").join("v"), "new").unwrap();
        swap_in(&d.join("new"), &d.join("python")).unwrap();
        assert_eq!(fs::read_to_string(d.join("python").join("v")).unwrap(), "new");
        assert!(!d.join("python.old").exists() && !d.join("new").exists());
        // a missing new folder keeps the old one
        assert!(swap_in(&d.join("gone"), &d.join("python")).is_err());
        assert_eq!(fs::read_to_string(d.join("python").join("v")).unwrap(), "new");
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn the_recorder_is_copied_into_the_line_folder_and_a_changed_file_is_put_back() {
        let (data, core) = (tmp("vc-data"), tmp("vc-core"));
        let rec = core.join("recorder");
        fs::create_dir_all(rec.join("src")).unwrap();
        fs::create_dir_all(rec.join("bin")).unwrap();
        fs::write(rec.join("src").join("transcriber.py"), "v1").unwrap();
        fs::write(rec.join("src").join("heard_variants.py"), "hv").unwrap(); // a module no list names (PB-255)
        fs::write(rec.join("src").join("audiocap.swift"), "mac").unwrap(); // not Python: stays out
        fs::write(rec.join("bin").join("read_delta.py"), "rd").unwrap();
        fs::write(rec.join("config.json"), "{}").unwrap();
        let mut put = verify_core(&core, &data).unwrap();
        put.sort();
        assert_eq!(put, ["bin/read_delta.py", "config.json", "src/heard_variants.py", "src/transcriber.py"]);
        assert!(!data.join("src").join("audiocap.swift").exists());
        assert!(verify_core(&core, &data).unwrap().is_empty(), "nothing to do the second time");
        // a file changed outside the app comes back; the person's config.json stays
        fs::write(data.join("src").join("transcriber.py"), "changed").unwrap();
        fs::write(data.join("config.json"), r#"{"me_lang":"en"}"#).unwrap();
        assert_eq!(verify_core(&core, &data).unwrap(), ["src/transcriber.py"]);
        assert_eq!(fs::read_to_string(data.join("src").join("transcriber.py")).unwrap(), "v1");
        assert_eq!(fs::read_to_string(data.join("config.json")).unwrap(), r#"{"me_lang":"en"}"#);
        let _ = (fs::remove_dir_all(&data), fs::remove_dir_all(&core));
    }

    #[test]
    fn the_status_follows_the_pins_so_a_new_build_updates_every_pc() {
        let (data, core) = (tmp("st-data"), tmp("st-core"));
        fs::write(core.join("python.json"), r#"{"version":"3.13.18","url":"u","sha256":"s","size":22000000}"#).unwrap();
        fs::write(core.join("core.lock"), "numpy==2.5.4 \\\n    --hash=sha256:aa\n").unwrap();
        let s = status(&data, &core).unwrap();
        assert!(!s.ready);
        assert_eq!(s.todo, ["Python 3.13.18, about 22 MB", "1 packages", "the recorder"]);
        fs::create_dir_all(data.join("python")).unwrap();
        fs::write(python_exe(&data), "").unwrap();
        fs::create_dir_all(data.join("venv").join("Scripts")).unwrap();
        fs::write(venv_python(&data), "").unwrap();
        let lock = sha256_hex(&fs::read(core.join("core.lock")).unwrap());
        write_installed(&data, &Installed { python: "3.13.18".into(), lock }).unwrap();
        fs::create_dir_all(data.join("src")).unwrap();
        fs::write(data.join("src").join("transcriber.py"), "").unwrap();
        assert!(status(&data, &core).unwrap().ready);
        // a new lock in a new build: the packages step comes back, Python stays
        fs::write(core.join("core.lock"), "numpy==2.5.5 \\\n    --hash=sha256:bb\n").unwrap();
        assert_eq!(status(&data, &core).unwrap().todo, ["1 packages"]);
        // an installer that carries audiocap.exe: a folder without it needs the recorder step
        fs::write(core.join("core.lock"), "numpy==2.5.4 \\\n    --hash=sha256:aa\n").unwrap();
        fs::create_dir_all(core.join("recorder").join("bin")).unwrap();
        fs::write(core.join("recorder").join("bin").join("audiocap.exe"), [0x4d, 0x5a, 0, 0xff]).unwrap();
        assert_eq!(status(&data, &core).unwrap().todo, ["the recorder"]);
        // QA 20.12: an update that brings a new helper (bin/pnmedia.exe) with Python and the packages as they were
        // must not block Start call: the recorder is brought in step on the spot, no reinstall
        fs::write(core.join("recorder").join("bin").join("pnmedia.exe"), [0x4d, 0x5a, 1]).unwrap();
        let s = refreshed(&data, &core).unwrap();
        assert!(s.ready, "still to do: {:?}", s.todo);
        assert_eq!(fs::read(data.join("bin").join("pnmedia.exe")).unwrap(), [0x4d, 0x5a, 1]);
        let _ = fs::remove_file(data.join("bin").join("audiocap.exe"));
        fs::write(core.join("core.lock"), "numpy==2.5.6 \\\n    --hash=sha256:cc\n").unwrap();
        let s = refreshed(&data, &core).unwrap();
        assert!(!s.ready && s.todo == ["1 packages", "the recorder"], "a packages step is still the person's: {:?}", s.todo);
        assert!(!data.join("bin").join("audiocap.exe").exists(), "nothing copied while the engine itself needs work");
        fs::write(core.join("core.lock"), "numpy==2.5.4 \\\n    --hash=sha256:aa\n").unwrap();
        assert_eq!(verify_core(&core, &data).unwrap(), ["bin/audiocap.exe"]);
        assert_eq!(fs::read(data.join("bin").join("audiocap.exe")).unwrap(), [0x4d, 0x5a, 0, 0xff]);
        assert!(status(&data, &core).unwrap().ready);
        let _ = (fs::remove_dir_all(&data), fs::remove_dir_all(&core));
    }
}

/// The real install against a real line folder, run by hand only:
/// `PN_REAL_DATA=<data> PN_REAL_CORE=<core> cargo test real_install -- --ignored --nocapture`
#[cfg(test)]
mod real {
    #[test]
    #[ignore]
    fn real_install() {
        let (Some(data), Some(core)) = (std::env::var_os("PN_REAL_DATA"), std::env::var_os("PN_REAL_CORE")) else {
            panic!("set PN_REAL_DATA and PN_REAL_CORE");
        };
        let (data, core) = (std::path::PathBuf::from(data), std::path::PathBuf::from(core));
        println!("before: {:?}", super::status(&data, &core).unwrap());
        super::install(&data, &core, &mut |l| println!("{l}")).unwrap();
        let s = super::status(&data, &core).unwrap();
        println!("after: {s:?}");
        assert!(s.ready);
    }
}
