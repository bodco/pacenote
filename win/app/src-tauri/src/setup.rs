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

/// W15 (parity A17): the optional Link downloader's pin (win/component/ytdlp.json): yt-dlp's own Windows build.
pub const LINKDL_PIN: &str = "ytdlp.json";

pub fn read_linkdl_pin(core: &Path) -> Option<Pin> {
    let t = fs::read_to_string(core.join(LINKDL_PIN)).ok()?;
    serde_json::from_str::<Pin>(&t).ok().filter(|p| !p.file.is_empty() && !p.file.contains(['\\', '/', ':']) && p.sha256.len() == 64)
}

pub fn linkdl_exe(data: &Path, pin: &Pin) -> PathBuf {
    data.join("linkdl").join(&pin.file)
}

/// "missing", "installed" (the pinned file, byte for byte) or "old" (another file: this build pins a newer one).
pub fn linkdl_state(data: &Path, pin: &Pin) -> &'static str {
    let exe = linkdl_exe(data, pin);
    match fs::metadata(&exe) {
        Err(_) => "missing",
        Ok(m) if m.len() != pin.size => "old",
        Ok(_) => match fs::read(&exe) {
            Ok(b) if sha256_hex(&b) == pin.sha256 => "installed",
            _ => "old",
        },
    }
}

/// Downloads the pinned file into a staging folder, checks its size and SHA-256, then puts it in place. A failed or
/// refused download leaves what is installed as it was.
pub fn install_linkdl(data: &Path, pin: &Pin, say: Say) -> Result<(), String> {
    if linkdl_state(data, pin) == "installed" {
        return Ok(());
    }
    let stage = data.join("stage").join("linkdl");
    fs::create_dir_all(&stage).map_err(|e| format!("{}: {e}", stage.display()))?;
    let part = stage.join(&pin.file);
    let r = download(pin, &part, say).and_then(|_| {
        let exe = linkdl_exe(data, pin);
        fs::create_dir_all(data.join("linkdl")).map_err(|e| e.to_string())?;
        rename_retry(&part, &exe).map_err(|e| format!("{}: {e}", exe.display()))
    });
    let _ = fs::remove_dir_all(&stage);
    r
}

pub fn remove_linkdl(data: &Path) -> Result<(), String> {
    let d = data.join("linkdl");
    if d.exists() { fs::remove_dir_all(&d).map_err(|e| format!("{}: {e}", d.display())) } else { Ok(()) }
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

/// A rename that tries again a few times: a virus scanner may hold a freshly written tree for a moment.
fn rename_retry(from: &Path, to: &Path) -> std::io::Result<()> {
    let mut last = None;
    for i in 0..4 {
        match fs::rename(from, to) {
            Ok(()) => return Ok(()),
            Err(e) => last = Some(e),
        }
        std::thread::sleep(Duration::from_millis(150 * (i + 1)));
    }
    Err(last.unwrap())
}

/// Moves `new` into `target`; the old `target` is kept as `<target>.old` and its path is returned, so the caller can
/// put it back (`restore_kept`) or drop it. On a failed move the old folder is already back.
pub fn swap_keep(new: &Path, target: &Path) -> Result<Option<PathBuf>, String> {
    let old = target.with_extension("old");
    let _ = fs::remove_dir_all(&old);
    let had = target.exists();
    if had {
        rename_retry(target, &old).map_err(|e| format!("{} is in use: {e}", target.display()))?;
    }
    if let Err(e) = rename_retry(new, target) {
        if had {
            let _ = fs::rename(&old, target);
        }
        return Err(format!("{}: {e}", target.display()));
    }
    Ok(had.then_some(old))
}

/// Undoes `swap_keep`: the kept old folder takes the place of `target` again.
pub fn restore_kept(target: &Path, old: Option<&Path>) -> Result<(), String> {
    let _ = fs::remove_dir_all(target);
    match old {
        Some(o) => rename_retry(o, target).map_err(|e| format!("{}: {e}", target.display())),
        None => Ok(()),
    }
}

/// `swap_keep`, and the old folder is removed once the move worked.
pub fn swap_in(new: &Path, target: &Path) -> Result<(), String> {
    if let Some(old) = swap_keep(new, target)? {
        let _ = fs::remove_dir_all(old);
    }
    Ok(())
}

/// The venv is rebuilt from the lock in a stage folder and then swapped in whole, so a package that the new lock no
/// longer names is gone with the old venv. The old venv is kept as `venv.old` until the update is committed
/// (`update_engine`). When `build` fails the old venv is not touched.
pub fn replace_venv(data: &Path, stage_venv: &Path, build: &mut dyn FnMut(&Path) -> Result<(), String>) -> Result<(), String> {
    let _ = fs::remove_dir_all(stage_venv);
    if let Some(dir) = stage_venv.parent() {
        fs::create_dir_all(dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    }
    if let Err(e) = build(stage_venv) {
        let _ = fs::remove_dir_all(stage_venv);
        return Err(e);
    }
    swap_keep(stage_venv, &data.join("venv")).map(|_| ())
}

/// The folders an update moves aside as `<name>.old` until it is committed.
const SWAPPED: [&str; 2] = ["python", "venv"];

/// The stage folders of an install or a removal (`.install-<pid>`, `.remove-<pid>`).
fn is_stage(name: &str) -> bool {
    name.starts_with(".install-") || name.starts_with(".remove-")
}

/// Puts every `.old` folder of an update that did not finish back over its folder, so the Python and the venv that
/// component.json describes are a pair again. A restore that fails now (a file in use) is tried again by the next
/// install, because the `.old` folder stays.
pub fn rollback(data: &Path) -> Result<(), String> {
    let mut errs = vec![];
    for name in SWAPPED {
        let target = data.join(name);
        let old = target.with_extension("old");
        if old.exists() {
            if let Err(e) = restore_kept(&target, Some(&old)) {
                errs.push(e);
            }
        }
    }
    if errs.is_empty() {
        return Ok(());
    }
    Err(format!("The speech engine that worked before is not back in place yet, the next try puts it back ({})", errs.join("; ")))
}

/// The pins an update is bringing in, written before its first swap: what settles its `.old` folders later, even when
/// a newer or an older build does it.
const NEXT: &str = "component.next.json";

/// What a killed update left behind: component.json is the commit record. When it names the pins of that update
/// (component.next.json; `want` when there is none) the update was committed and the `.old` folders go; otherwise the
/// update did not finish and they come back. The marker goes once no `.old` folder is left.
pub fn settle_swaps(data: &Path, want: &Installed) -> Result<(), String> {
    let next = fs::read_to_string(data.join(NEXT)).ok().and_then(|t| serde_json::from_str::<Installed>(&t).ok());
    if read_installed(data) == next.unwrap_or_else(|| want.clone()) {
        for name in SWAPPED {
            let _ = fs::remove_dir_all(data.join(name).with_extension("old"));
        }
    } else {
        rollback(data)?;
    }
    if SWAPPED.iter().all(|n| !data.join(n).with_extension("old").exists()) {
        let _ = fs::remove_file(data.join(NEXT));
    }
    Ok(())
}

/// The swap of an update, its steps passed in so a test can fail each one. The new Python (when there is one) and a
/// venv built in `stage_venv` replace the old ones, which stay as `.old` until the swapped venv starts and
/// component.json names `want`. Any failure puts both old folders back and leaves component.json as it was.
pub fn update_engine(
    data: &Path,
    want: &Installed,
    new_python: Option<&Path>,
    stage_venv: &Path,
    build: &mut dyn FnMut(&Path) -> Result<(), String>,
    starts: &mut dyn FnMut(&Path) -> Result<(), String>,
) -> Result<(), String> {
    write_record(&data.join(NEXT), want)?;
    let mut steps = || -> Result<(), String> {
        if let Some(new) = new_python {
            swap_keep(new, &data.join("python"))?;
        }
        replace_venv(data, stage_venv, &mut *build)?;
        // the venv is tried where it will run, after the move
        (*starts)(&venv_python(data)).map_err(|e| format!("the new environment does not start: {e}"))?;
        write_installed(data, want)
    };
    match steps() {
        Ok(()) => settle_swaps(data, want),
        Err(e) => match rollback(data) {
            Ok(()) => {
                let _ = fs::remove_file(data.join(NEXT));
                Err(e)
            }
            // the marker stays: the next install finishes the restore
            Err(r) => Err(format!("{e} {r}")),
        },
    }
}

/// Leftovers of an install or a removal that was killed: the stage folders go. The `.old` folders of an update are
/// settled by `install` (`settle_swaps`), which knows the pins.
pub fn sweep_leftovers(data: &Path) {
    let Ok(rd) = fs::read_dir(data) else { return };
    for e in rd.flatten() {
        if is_stage(&e.file_name().to_string_lossy()) {
            let _ = fs::remove_dir_all(e.path());
        }
    }
}

// ---- the network: proxy, plain errors ------------------------------------------------------------------------------

/// "host:port" or "http://host:port" -> "http://host:port".
fn with_scheme(p: &str) -> String {
    let p = p.trim();
    if p.contains("://") { p.to_string() } else { format!("http://{p}") }
}

/// The proxy for HTTPS downloads: HTTPS_PROXY, https_proxy, HTTP_PROXY, http_proxy (an empty one counts as unset),
/// then the Windows setting. A PAC script is not read (the person sets HTTPS_PROXY then).
pub fn proxy_from(env: &dyn Fn(&str) -> Option<String>, system: Option<String>) -> Option<String> {
    for k in ["HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"] {
        if let Some(v) = env(k).filter(|v| !v.trim().is_empty()) {
            return Some(with_scheme(&v));
        }
    }
    system
}

/// The ProxyServer value of Windows ("host:port", or "http=h:p;https=h:p;ftp=h:p") -> a proxy URL; https wins.
pub fn parse_proxy_server(v: &str) -> Option<String> {
    let v = v.trim();
    if v.is_empty() {
        return None;
    }
    if !v.contains('=') {
        return Some(with_scheme(v));
    }
    let pick = |kind: &str| {
        v.split(';').find_map(|part| {
            let (k, val) = part.split_once('=')?;
            (k.trim().eq_ignore_ascii_case(kind) && !val.trim().is_empty()).then(|| with_scheme(val))
        })
    };
    pick("https").or_else(|| pick("http"))
}

/// One value out of `reg query` output ("    Name    REG_SZ    value").
pub fn reg_value(out: &str, name: &str) -> Option<String> {
    out.lines().find_map(|l| {
        let mut it = l.split_whitespace();
        if it.next()? != name {
            return None;
        }
        it.next()?;
        let rest: Vec<&str> = it.collect();
        (!rest.is_empty()).then(|| rest.join(" "))
    })
}

/// The proxy Windows has set for the person (Internet Options), when it is on.
fn system_proxy() -> Option<String> {
    #[cfg(windows)]
    {
        const KEY: &str = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Internet Settings";
        let q = |v: &str| {
            let mut c = Command::new("reg");
            quiet(&mut c).args(["query", KEY, "/v", v]).stdout(Stdio::piped()).stderr(Stdio::null());
            c.output().ok().map(|o| String::from_utf8_lossy(&o.stdout).into_owned())
        };
        if reg_value(&q("ProxyEnable")?, "ProxyEnable")? != "0x1" {
            return None;
        }
        parse_proxy_server(&reg_value(&q("ProxyServer")?, "ProxyServer")?)
    }
    #[cfg(not(windows))]
    {
        None
    }
}

/// The proxy the downloads use now.
pub fn resolve_proxy() -> Option<String> {
    proxy_from(&|k| std::env::var(k).ok(), system_proxy())
}

/// "host" or "host:port" of a URL, without a user name or password. The login ends at the last '@', as ureq's
/// Proxy::new reads it, so a password with a '/' in it is never shown in part.
fn host_of(url: &str) -> String {
    let rest = url.split("://").last().unwrap_or(url);
    let host = rest.rsplit('@').next().unwrap_or(rest);
    host.split('/').next().unwrap_or(host).to_string()
}

/// One sentence for a download that did not work: the host, and where to look. No trace, no proxy password.
pub fn plain_net_error(host: &str, proxy: Option<&str>) -> String {
    match proxy {
        Some(p) => format!("Cannot reach {host} through the proxy {}: check the connection or the proxy.", host_of(p)),
        None => format!("Cannot reach {host}: check the connection or the proxy."),
    }
}

/// pip's own failure text -> the plain sentence when it is a network problem; None for anything else (a hash
/// mismatch, a missing wheel keep pip's words).
pub fn plain_pip_error(raw: &str, proxy: Option<&str>) -> Option<String> {
    let low = raw.to_lowercase();
    // pip's and urllib3's own phrases only: a bare "ssl" or "proxy" also matches package names (pyopenssl)
    let net = [
        "max retries exceeded",
        "proxyerror",
        "cannot connect to proxy",
        "tunnel connection failed",
        "proxy authentication required",
        "newconnectionerror",
        "connection broken",
        "connection refused",
        "connection reset",
        "connection aborted",
        "connecttimeout",
        "readtimeout",
        "timed out",
        "could not fetch url",
        "name resolution",
        "getaddrinfo",
        "sslerror",
        "certificate verify failed",
    ];
    if !net.iter().any(|k| low.contains(k)) || low.contains("do not match the hashes") {
        return None;
    }
    let host = raw
        .split("host='")
        .nth(1)
        .and_then(|r| r.split('\'').next())
        .filter(|h| !h.is_empty() && h.len() < 80 && !h.contains(' '))
        .unwrap_or("files.pythonhosted.org");
    Some(plain_net_error(host, proxy))
}

/// Text with every "scheme://user:password@" turned into "scheme://": pip's own words are shown as they are, a
/// proxy password never is. A raw "/" in a password ("http://mike:s3/cret@proxy.corp") is caught when the text
/// before the "/" looks like "user:password"; the proxy's own credentials are cut word for word by shown_pip_text.
pub fn strip_userinfo(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    let mut rest = s;
    while let Some(i) = rest.find("://") {
        let (head, tail) = rest.split_at(i + 3);
        out.push_str(head);
        let seg_end = tail.find(|c: char| c.is_whitespace() || matches!(c, '\'' | '"' | ')' | '>')).unwrap_or(tail.len());
        let seg = &tail[..seg_end];
        let start = userinfo_end(seg).map_or(0, |at| at + 1);
        let auth_end = seg[start..].find('/').map_or(seg.len(), |j| start + j);
        out.push_str(&seg[start..auth_end]);
        rest = &tail[auth_end..];
    }
    out.push_str(rest);
    out
}

/// Where the "user:password@" of one URL ends (the index of its "@"), or None when the URL has none. A "@" before
/// the first "/" ends it; past that "/" only when the text before the "/" is "user:password" (after the last ":"
/// something that is not a port number), so "https://pypi.org/simple/x@1" keeps its host.
fn userinfo_end(seg: &str) -> Option<usize> {
    let slash = seg.find('/').unwrap_or(seg.len());
    let pre = &seg[..slash];
    if let Some(at) = pre.rfind('@') {
        return Some(at);
    }
    let after_colon = &pre[pre.rfind(':')? + 1..];
    if after_colon.is_empty() || after_colon.ends_with(']') || after_colon.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    let first_at = slash + seg[slash..].find('@')?;
    let host_end = seg[first_at + 1..].find('/').map_or(seg.len(), |j| first_at + 1 + j);
    seg[..host_end].rfind('@')
}

// ---- disk ----------------------------------------------------------------------------------------------------------

/// What the packages of the lock need on disk at the most: the new venv is built while the old one is still there.
pub const PACKAGES_MB: u64 = 1500;

/// MB an install needs: the download and its unpacked copy (about 4 times the archive) and the new venv.
pub fn needed_mb(pin: &Pin, python: bool, packages: bool) -> u64 {
    (if python { pin.size * 4 / 1_000_000 } else { 0 }) + (if packages { PACKAGES_MB } else { 0 })
}

pub fn disk_check(needed: u64, free: u64) -> Result<(), String> {
    if free >= needed {
        return Ok(());
    }
    Err(format!(
        "Not enough disk space for the speech engine: it needs about {needed} MB, {free} MB are free. Free some space and try again."
    ))
}

/// Free MB on the drive of `path` (None when it cannot be told: the check is then skipped).
pub fn free_mb(path: &Path) -> Option<u64> {
    #[cfg(windows)]
    {
        use std::os::windows::ffi::OsStrExt;
        let mut p = path;
        while !p.exists() {
            p = p.parent()?;
        }
        let w: Vec<u16> = p.as_os_str().encode_wide().chain(Some(0)).collect();
        let mut free = 0u64;
        let ok = unsafe {
            windows_sys::Win32::Storage::FileSystem::GetDiskFreeSpaceExW(w.as_ptr(), &mut free, std::ptr::null_mut(), std::ptr::null_mut())
        };
        (ok != 0).then_some(free / 1_000_000)
    }
    #[cfg(not(windows))]
    {
        let _ = path;
        None
    }
}

// ---- info and remove -----------------------------------------------------------------------------------------------

/// What the page shows under "Speech engine": the installed Python, the lock it was built from, the disk it takes
/// and the downloaded speech models ("Systran/faster-whisper-small").
#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct EngineInfo {
    pub python: String,
    pub lock: String,
    pub size_mb: u64,
    pub models: Vec<String>,
    /// The words main's Settings card reads (win/app/src/flow.ts engineInfo): Python and the venv are both there.
    pub installed: bool,
    /// The same as `python`, under the name the Settings card reads.
    pub version: String,
}

fn dir_bytes(p: &Path) -> u64 {
    let Ok(md) = fs::symlink_metadata(p) else { return 0 };
    if md.is_dir() {
        fs::read_dir(p).map(|rd| rd.flatten().map(|e| dir_bytes(&e.path())).sum()).unwrap_or(0)
    } else {
        md.len()
    }
}

/// The engine's folders: what `remove` takes and what `sizeMb` counts.
fn engine_paths(data: &Path) -> Vec<PathBuf> {
    let mut v: Vec<PathBuf> = ["python", "venv", "models", "python.old", "venv.old"].iter().map(|n| data.join(n)).collect();
    if let Ok(rd) = fs::read_dir(data) {
        for e in rd.flatten() {
            if is_stage(&e.file_name().to_string_lossy()) {
                v.push(e.path());
            }
        }
    }
    v
}

pub fn engine_info(data: &Path) -> EngineInfo {
    let have = read_installed(data);
    let size: u64 = engine_paths(data).iter().map(|p| dir_bytes(p)).sum();
    let mut models: Vec<String> = fs::read_dir(data.join("models"))
        .map(|rd| {
            rd.flatten()
                // the Hugging Face cache layout: models--<org>--<name> (a .locks folder sits beside them); a file is a
                // pinned model of its own (W12 voice model)
                .filter_map(|e| {
                    let n = e.file_name().to_string_lossy().into_owned();
                    if e.path().is_dir() {
                        n.strip_prefix("models--").map(|r| r.replace("--", "/"))
                    } else {
                        n.ends_with(".onnx").then_some(n)
                    }
                })
                .collect()
        })
        .unwrap_or_default();
    models.sort();
    let installed = !have.python.is_empty() && python_exe(data).exists() && venv_python(data).exists();
    EngineInfo { version: have.python.clone(), python: have.python, lock: have.lock, size_mb: size.div_ceil(1_000_000), models, installed }
}

/// Why the engine cannot be removed or updated now (a call, a speed test or a preparation runs its Python), or None.
pub fn engine_busy(call: bool, speed_test: bool, prep: bool) -> Option<&'static str> {
    if call {
        Some("End the call first")
    } else if speed_test {
        Some("Wait for the speed test to finish")
    } else if prep {
        Some("Wait for the preparation to finish")
    } else {
        None
    }
}

/// Removes the speech engine: Python, the venv and the downloaded models, and the install record. The person's
/// config.json, asr_model.json, calls and logs stay. Every folder is moved aside first, so a file in use refuses the
/// whole removal and leaves the engine as it was.
pub fn remove(data: &Path, call_running: bool) -> Result<(), String> {
    if call_running {
        return Err("End the call first".into());
    }
    let trash = data.join(format!(".remove-{}", std::process::id()));
    let _ = fs::remove_dir_all(&trash);
    fs::create_dir_all(&trash).map_err(|e| e.to_string())?;
    let mut moved: Vec<(PathBuf, PathBuf)> = vec![];
    for (i, from) in engine_paths(data).into_iter().filter(|p| p.exists() && *p != trash).enumerate() {
        let to = trash.join(i.to_string());
        if let Err(e) = rename_retry(&from, &to) {
            for (f, t) in moved.iter().rev() {
                let _ = fs::rename(t, f);
            }
            let _ = fs::remove_dir_all(&trash);
            return Err(format!("{} is in use, end what uses it and try again ({e})", from.display()));
        }
        moved.push((from, to));
    }
    let _ = fs::remove_file(data.join("component.json"));
    let _ = fs::remove_file(data.join(NEXT));
    let _ = fs::remove_dir_all(&trash);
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
pub(crate) fn run_lines(c: &mut Command, on_line: &mut dyn FnMut(&str)) -> Result<(), String> {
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

/// The download agent: the system or environment proxy (ureq does not read Windows' own setting), timeouts on
/// connect, read and write so a dead network ends in a message and never hangs. A proxy setting it cannot use is
/// refused with a plain sentence, never skipped in silence.
fn agent(proxy: Option<&str>) -> Result<ureq::Agent, String> {
    let mut b = ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(20))
        .timeout_read(Duration::from_secs(60))
        .timeout_write(Duration::from_secs(30));
    if let Some(p) = proxy {
        let px = ureq::Proxy::new(p).map_err(|_| {
            format!("The proxy setting {} cannot be used (write it as http://host:port): check the connection or the proxy.", host_of(p))
        })?;
        b = b.proxy(px);
    }
    Ok(b.build())
}

/// The sentence for a pinned download that did not arrive: what it was (pin.label(), "Python" or "the voice model"),
/// the host and where to look. One sentence, no trace, no proxy password.
pub fn download_failed(label: &str, host: &str, proxy: Option<&str>) -> String {
    let why = plain_net_error(host, proxy);
    let why = why.strip_prefix("Cannot").map(|r| format!("cannot{r}")).unwrap_or(why);
    let mut s = format!("{label} could not be downloaded: {why}");
    if let Some(c) = s.get(..1) {
        s = c.to_uppercase() + &s[1..];
    }
    s
}

fn download(pin: &Pin, out: &Path, say: Say) -> Result<(), String> {
    let proxy = resolve_proxy();
    let agent = agent(proxy.as_deref())?;
    let host = host_of(&pin.url);
    for attempt in 0..3 {
        match agent.get(&pin.url).call() {
            Ok(r) => {
                return fetch_verified(r.into_reader(), out, pin, say).map_err(|e| {
                    // a read that broke half way is a network problem; a size or checksum refusal keeps its words
                    if e.starts_with("download:") { download_failed(pin.label(), &host, proxy.as_deref()) } else { e }
                });
            }
            // a server that answered (404, 403) is not a connection problem
            Err(ureq::Error::Status(code, _)) if code != 407 && code < 500 => {
                return Err(format!("{host} answered {code} when downloading {}: its pin in this build may be out of date.", pin.label()));
            }
            Err(ureq::Error::Status(407, _)) => {
                return Err(format!("The proxy asked for a login (407) when reaching {host} for {}: check the connection or the proxy.", pin.label()));
            }
            Err(_) if attempt < 2 => std::thread::sleep(Duration::from_secs(2)),
            Err(_) => {}
        }
    }
    Err(download_failed(pin.label(), &host, proxy.as_deref()))
}

/// Downloads, unpacks and tries the pinned Python in the stage folder; -> the unpacked python folder.
fn prepare_python(pin: &Pin, stage: &Path, say: Say) -> Result<PathBuf, String> {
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
    Ok(new)
}

/// Builds a fresh venv at `venv` (from the Python in `data`) with exactly the packages of the lock.
fn build_venv(data: &Path, venv: &Path, lock_path: &Path, say: Say) -> Result<(), String> {
    say("Making the Python environment...".into());
    run_lines(Command::new(python_exe(data)).args(["-m", "venv"]).arg(venv), &mut |_| {}).map_err(|e| format!("venv: {e}"))?;
    let vpy = venv.join("Scripts").join("python.exe");
    let total = lock_pins(&fs::read_to_string(lock_path).map_err(|e| e.to_string())?).len();
    say(format!("Installing {total} packages..."));
    let mut n = 0;
    let proxy = resolve_proxy();
    let mut cmd = Command::new(&vpy);
    cmd.args(["-m", "pip", "install", "--progress-bar", "off", "--timeout", "30", "--retries", "2"])
        .args(["--require-hashes", "--no-deps", "--only-binary", ":all:", "-r"])
        .arg(lock_path);
    if let Some(p) = &proxy {
        // pip reads these; the Windows setting reaches it this way too
        cmd.env("HTTPS_PROXY", p).env("HTTP_PROXY", p);
    }
    run_lines(
        &mut cmd,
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
    .map_err(|e| plain_pip_error(&e, proxy.as_deref()).unwrap_or_else(|| format!("packages: {}", shown_pip_text(&e, proxy.as_deref()))))
}

/// pip's words as they are shown: first the proxy's own "user:password@" is cut out word for word (whatever it looks
/// like), then any other "scheme://user:password@" goes through strip_userinfo.
pub fn shown_pip_text(raw: &str, proxy: Option<&str>) -> String {
    let mut s = raw.to_string();
    if let Some(p) = proxy {
        let rest = p.split_once("://").map_or(p, |(_, r)| r);
        if let Some(at) = rest.rfind('@') {
            let creds = &rest[..at + 1];
            if creds.len() > 1 {
                s = s.replace(creds, "");
            }
        }
    }
    strip_userinfo(&s)
}

/// The venv's Python starts and imports nothing but itself (run after the swap, where it will run).
fn venv_starts(vpy: &Path) -> Result<(), String> {
    run_lines(Command::new(vpy).args(["-c", "import sys; print(sys.version_info[0])"]), &mut |_| {})
}

/// Brings the component in line with the pins. A new Python or a new lock rebuilds the venv in a stage folder from
/// the lock alone (so a package the lock dropped is gone) and swaps it in whole; when any step fails, the Python and
/// the venv that worked before are back and `component.json` still describes them (also after a killed install: the
/// next one settles its `.old` folders first).
pub fn install(data: &Path, core: &Path, say: Say) -> Result<(), String> {
    let pin = read_pin(core)?;
    let lock_path = core.join("core.lock");
    let lock = sha256_hex(&fs::read(&lock_path).map_err(|e| format!("core.lock: {e}"))?);
    let want = Installed { python: pin.version.clone(), lock: lock.clone() };
    fs::create_dir_all(data).map_err(|e| e.to_string())?;
    sweep_leftovers(data);
    settle_swaps(data, &want)?;
    let have = read_installed(data);
    let need_py = have.python != pin.version || !python_exe(data).exists();
    let need_pk = need_py || have.lock != lock || !venv_python(data).exists();
    let stage = data.join(format!(".install-{}", std::process::id()));
    let _ = fs::remove_dir_all(&stage);
    fs::create_dir_all(&stage).map_err(|e| e.to_string())?;
    let r = (|| {
        if need_py || need_pk {
            if let Some(free) = free_mb(data) {
                disk_check(needed_mb(&pin, need_py, need_pk), free)?;
            }
            let new_python = if need_py { Some(prepare_python(&pin, &stage, say)?) } else { None };
            update_engine(
                data,
                &want,
                new_python.as_deref(),
                &stage.join("venv"),
                &mut |v| build_venv(data, v, &lock_path, say),
                &mut |vpy| venv_starts(vpy),
            )?;
            say(format!("Python {} and {} packages are installed", pin.version, lock_pins(&fs::read_to_string(&lock_path).unwrap_or_default()).len()));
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
                    Err(e) => say(format!("{}. Calls work without speaker names; Install again later.", e.trim_end_matches('.'))),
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
    write_record(&data.join("component.json"), have)
}

/// Writes an install record through a temporary file, so a killed write never leaves half a record.
fn write_record(p: &Path, have: &Installed) -> Result<(), String> {
    let t = serde_json::to_string_pretty(have).map_err(|e| e.to_string())?;
    let tmp = p.with_extension("tmp");
    fs::write(&tmp, t + "\n").map_err(|e| format!("{}: {e}", tmp.display()))?;
    fs::rename(&tmp, p).map_err(|e| format!("{}: {e}", p.display()))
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
    fn the_link_downloader_is_pinned_and_only_the_pinned_file_counts_as_installed() {
        let core = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../component");
        let pin = read_linkdl_pin(&core).expect("win/component/ytdlp.json");
        assert!(pin.url.starts_with("https://github.com/yt-dlp/yt-dlp/releases/download/") && pin.url.contains(&pin.version));
        let d = tmp("linkdl");
        let pin = Pin { file: "yt-dlp.exe".into(), ..pin_of(b"the downloader") };
        assert_eq!(linkdl_state(&d, &pin), "missing");
        fs::create_dir_all(d.join("linkdl")).unwrap();
        fs::write(linkdl_exe(&d, &pin), b"the downloadeR").unwrap(); // the same size, another file
        assert_eq!(linkdl_state(&d, &pin), "old");
        fs::write(linkdl_exe(&d, &pin), b"the downloader").unwrap();
        assert_eq!(linkdl_state(&d, &pin), "installed");
        install_linkdl(&d, &pin, &mut |_| panic!("nothing to download")).unwrap();
        remove_linkdl(&d).unwrap();
        remove_linkdl(&d).unwrap();
        assert_eq!(linkdl_state(&d, &pin), "missing");
        let _ = fs::remove_dir_all(&d);
    }

    /// A small web server for one answer; the pin's url points at it.
    fn served(body: &'static [u8], pin: &mut Pin) -> std::thread::JoinHandle<()> {
        let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        pin.url = format!("http://{}/yt-dlp.exe", l.local_addr().unwrap());
        std::thread::spawn(move || {
            let (mut s, _) = l.accept().unwrap();
            let mut b = [0u8; 2048];
            let _ = s.read(&mut b);
            let _ = s.write_all(format!("HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", body.len()).as_bytes());
            let _ = s.write_all(body);
        })
    }

    #[test]
    fn a_link_downloader_with_another_checksum_is_refused_and_the_installed_one_stays() {
        let d = tmp("linkdl-bad");
        let mut pin = Pin { file: "yt-dlp.exe".into(), name: "the Link downloader".into(), ..pin_of(b"new downloader") };
        fs::create_dir_all(d.join("linkdl")).unwrap();
        fs::write(linkdl_exe(&d, &pin), b"older one").unwrap();
        let h = served(b"bad downloader", &mut pin);
        let e = install_linkdl(&d, &pin, &mut |_| {}).unwrap_err();
        h.join().unwrap();
        assert!(e.contains("checksum mismatch for the Link downloader"), "{e}");
        assert_eq!(fs::read(linkdl_exe(&d, &pin)).unwrap(), b"older one");
        assert!(!d.join("stage").join("linkdl").exists(), "the refused file is gone");
        let h = served(b"new downloader", &mut pin);
        install_linkdl(&d, &pin, &mut |_| {}).unwrap();
        h.join().unwrap();
        assert_eq!(linkdl_state(&d, &pin), "installed", "an older one is replaced");
        let _ = fs::remove_dir_all(&d);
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

/// PB-291 (W6-B): the lifecycle of the engine: a rebuilt venv, the proxy, the disk check, info and remove.
#[cfg(test)]
mod lifecycle {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-life-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    fn put(p: &Path, text: &str) {
        fs::create_dir_all(p.parent().unwrap()).unwrap();
        fs::write(p, text).unwrap();
    }

    fn rec(python: &str, lock: &str) -> Installed {
        Installed { python: python.into(), lock: lock.into() }
    }

    /// An engine that works: Python and a venv with one old and one kept package, described by component.json.
    fn old_engine(d: &Path) {
        put(&d.join("python").join("v"), "old");
        put(&venv_python(d), "old");
        put(&d.join("venv").join("Lib").join("site-packages").join("old_pkg").join("a.py"), "x");
        put(&d.join("venv").join("Lib").join("site-packages").join("kept").join("a.py"), "x");
        write_installed(d, &rec("3.13.17", "lock1")).unwrap();
    }

    fn read(p: &Path) -> String {
        fs::read_to_string(p).unwrap()
    }

    #[test]
    fn a_rebuilt_venv_leaves_no_package_that_the_new_lock_dropped() {
        let d = tmp("prune");
        old_engine(&d);
        put(&d.join(".stage").join("python").join("v"), "new");
        update_engine(
            &d,
            &rec("3.13.18", "lock2"),
            Some(&d.join(".stage").join("python")),
            &d.join(".stage").join("venv"),
            &mut |v| {
                put(&v.join("Scripts").join("python.exe"), "new");
                put(&v.join("Lib").join("site-packages").join("kept").join("a.py"), "x2");
                Ok(())
            },
            &mut |vpy| if read(vpy) == "new" { Ok(()) } else { Err("not the new venv".into()) },
        )
        .unwrap();
        let sp = d.join("venv").join("Lib").join("site-packages");
        assert!(!sp.join("old_pkg").exists(), "a package that is not in the new lock is gone");
        assert_eq!(read(&sp.join("kept").join("a.py")), "x2");
        assert_eq!(read(&d.join("python").join("v")), "new");
        assert_eq!(read_installed(&d), rec("3.13.18", "lock2"));
        assert!(!d.join("venv.old").exists() && !d.join("python.old").exists(), "committed: no old copy is left");
        assert!(!d.join(NEXT).exists());
        let _ = fs::remove_dir_all(&d);
    }

    /// After any failed step: the old Python and the old venv are back as a pair and component.json is unchanged.
    fn assert_old_engine_back(d: &Path) {
        assert_eq!(read(&d.join("python").join("v")), "old");
        assert_eq!(read(&venv_python(d)), "old");
        assert!(d.join("venv").join("Lib").join("site-packages").join("old_pkg").exists());
        assert_eq!(read_installed(d), rec("3.13.17", "lock1"));
        assert!(!d.join("venv.old").exists() && !d.join("python.old").exists());
    }

    #[test]
    fn a_failed_build_puts_the_old_python_and_venv_back() {
        let d = tmp("keep");
        old_engine(&d);
        put(&d.join(".stage").join("python").join("v"), "new");
        let e = update_engine(
            &d,
            &rec("3.13.18", "lock2"),
            Some(&d.join(".stage").join("python")),
            &d.join(".stage").join("venv"),
            &mut |v| {
                put(&v.join("half"), "x");
                Err("pip failed".into())
            },
            &mut |_| Ok(()),
        )
        .unwrap_err();
        assert_eq!(e, "pip failed");
        assert_old_engine_back(&d);
        assert!(!d.join("venv").join("half").exists());
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn a_swapped_venv_that_does_not_start_is_rolled_back() {
        let d = tmp("nostart");
        old_engine(&d);
        put(&d.join(".stage").join("python").join("v"), "new");
        let e = update_engine(
            &d,
            &rec("3.13.18", "lock2"),
            Some(&d.join(".stage").join("python")),
            &d.join(".stage").join("venv"),
            &mut |v| {
                put(&v.join("Scripts").join("python.exe"), "new");
                Ok(())
            },
            &mut |vpy| {
                // it is tried at its final place, after the move
                assert_eq!(vpy, venv_python(&d).as_path());
                Err("no module named encodings".into())
            },
        )
        .unwrap_err();
        assert!(e.contains("does not start"), "{e}");
        assert_old_engine_back(&d);
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn an_install_killed_at_pip_gets_the_old_python_back_on_the_next_try() {
        // killed after the new Python was swapped in, before the venv: python is new, python.old is the only way back
        let d = tmp("killpip");
        old_engine(&d);
        fs::rename(d.join("python"), d.join("python.old")).unwrap();
        put(&d.join("python").join("v"), "new");
        settle_swaps(&d, &rec("3.13.18", "lock2")).unwrap();
        assert_old_engine_back(&d);
        // a second interrupted try finds nothing to undo and loses nothing
        settle_swaps(&d, &rec("3.13.18", "lock2")).unwrap();
        assert_old_engine_back(&d);
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn an_install_killed_after_the_venv_swap_gets_both_old_folders_back() {
        let d = tmp("killvenv");
        old_engine(&d);
        fs::rename(d.join("python"), d.join("python.old")).unwrap();
        fs::rename(d.join("venv"), d.join("venv.old")).unwrap();
        put(&d.join("python").join("v"), "new");
        put(&venv_python(&d), "new");
        settle_swaps(&d, &rec("3.13.18", "lock2")).unwrap();
        assert_old_engine_back(&d);
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn an_install_killed_after_the_commit_keeps_the_new_engine() {
        let d = tmp("killcommit");
        old_engine(&d);
        fs::rename(d.join("python"), d.join("python.old")).unwrap();
        fs::rename(d.join("venv"), d.join("venv.old")).unwrap();
        put(&d.join("python").join("v"), "new");
        put(&venv_python(&d), "new");
        write_installed(&d, &rec("3.13.18", "lock2")).unwrap();
        settle_swaps(&d, &rec("3.13.18", "lock2")).unwrap();
        assert_eq!(read(&d.join("python").join("v")), "new");
        assert_eq!(read(&venv_python(&d)), "new");
        assert!(!d.join("venv.old").exists() && !d.join("python.old").exists());
        let _ = fs::remove_dir_all(&d);
    }

    /// The state of an update to `to` that was killed with both folders swapped (`committed`: after component.json).
    fn killed_update(d: &Path, to: &Installed, committed: bool) {
        old_engine(d);
        fs::rename(d.join("python"), d.join("python.old")).unwrap();
        fs::rename(d.join("venv"), d.join("venv.old")).unwrap();
        put(&d.join("python").join("v"), "new");
        put(&venv_python(d), "new");
        write_record(&d.join(NEXT), to).unwrap();
        if committed {
            write_installed(d, to).unwrap();
        }
    }

    #[test]
    fn a_committed_update_is_kept_when_a_newer_build_settles_it() {
        let d = tmp("settle-newer");
        killed_update(&d, &rec("3.13.18", "lock2"), true);
        settle_swaps(&d, &rec("3.13.19", "lock3")).unwrap();
        assert_eq!(read(&d.join("python").join("v")), "new");
        assert_eq!(read(&venv_python(&d)), "new");
        assert!(!d.join("venv.old").exists() && !d.join("python.old").exists() && !d.join(NEXT).exists());
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn an_unfinished_update_is_undone_even_by_a_build_with_the_old_pins() {
        let d = tmp("settle-older");
        killed_update(&d, &rec("3.13.18", "lock2"), false);
        settle_swaps(&d, &rec("3.13.17", "lock1")).unwrap();
        assert_old_engine_back(&d);
        assert!(!d.join(NEXT).exists());
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn a_failed_update_leaves_the_engine_not_ready_with_the_old_files_on_disk() {
        // a call needs the update to finish (pn_call_start checks status); the old engine is intact for the next try
        let d = tmp("failstatus");
        let core = tmp("failstatus-core");
        old_engine(&d);
        put(&d.join("src").join("transcriber.py"), "");
        put(&core.join("python.json"), r#"{"version":"3.13.18","url":"u","sha256":"s","size":22000000}"#);
        put(&core.join("core.lock"), "numpy==2.5.4 \\\n    --hash=sha256:aa\n");
        let want = rec("3.13.18", &sha256_hex(&fs::read(core.join("core.lock")).unwrap()));
        put(&d.join(".stage").join("python").join("v"), "new");
        let r = update_engine(&d, &want, Some(&d.join(".stage").join("python")), &d.join(".stage").join("venv"), &mut |_| {
            Err("Cannot reach files.pythonhosted.org: check the connection or the proxy.".into())
        }, &mut |_| Ok(()));
        assert!(r.is_err());
        assert!(!status(&d, &core).unwrap().ready);
        assert_old_engine_back(&d);
        let _ = (fs::remove_dir_all(&d), fs::remove_dir_all(&core));
    }

    #[test]
    fn a_proxy_setting_that_cannot_be_used_is_a_plain_sentence() {
        assert!(agent(Some("http://proxy.corp:3128")).is_ok());
        assert!(agent(None).is_ok());
        let e = agent(Some("ftp://user:pw@proxy.corp:21")).err().unwrap();
        assert!(e.contains("proxy.corp:21") && e.contains("check the connection or the proxy") && !e.contains("pw"), "{e}");
    }

    #[test]
    fn a_python_swap_can_be_rolled_back() {
        let d = tmp("pyback");
        put(&d.join("python").join("v"), "old");
        put(&d.join("new").join("v"), "new");
        let old = swap_keep(&d.join("new"), &d.join("python")).unwrap();
        assert_eq!(fs::read_to_string(d.join("python").join("v")).unwrap(), "new");
        restore_kept(&d.join("python"), old.as_deref()).unwrap();
        assert_eq!(fs::read_to_string(d.join("python").join("v")).unwrap(), "old");
        assert!(!d.join("python.old").exists());
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn the_proxy_comes_from_the_environment_first_then_from_windows() {
        let env = |k: &str| match k {
            "HTTPS_PROXY" => Some("proxy.corp:3128".to_string()),
            _ => None,
        };
        assert_eq!(proxy_from(&env, Some("http://sys:8080".into())).as_deref(), Some("http://proxy.corp:3128"));
        let none = |_: &str| None;
        assert_eq!(proxy_from(&none, Some("http://sys:8080".into())).as_deref(), Some("http://sys:8080"));
        assert_eq!(proxy_from(&none, None), None);
        let lower = |k: &str| (k == "http_proxy").then(|| "http://user:pw@p.example:80".to_string());
        assert_eq!(proxy_from(&lower, None).as_deref(), Some("http://user:pw@p.example:80"));
        let empty = |k: &str| (k == "HTTPS_PROXY").then(String::new);
        assert_eq!(proxy_from(&empty, None), None, "an empty variable is no proxy");
    }

    #[test]
    fn the_windows_proxy_setting_is_read_in_both_forms() {
        assert_eq!(parse_proxy_server("proxy.corp:8080").as_deref(), Some("http://proxy.corp:8080"));
        assert_eq!(
            parse_proxy_server("http=a:80;https=b:443;ftp=c:21").as_deref(),
            Some("http://b:443"),
            "the https entry wins"
        );
        assert_eq!(parse_proxy_server("http=a:80;ftp=c:21").as_deref(), Some("http://a:80"));
        assert_eq!(parse_proxy_server("socks=s:1080"), None);
        assert_eq!(parse_proxy_server("  "), None);
        let out = "\r\nHKEY_CURRENT_USER\\Software\\X\r\n    ProxyEnable    REG_DWORD    0x1\r\n    ProxyServer    REG_SZ    p.corp:8080\r\n";
        assert_eq!(reg_value(out, "ProxyEnable").as_deref(), Some("0x1"));
        assert_eq!(reg_value(out, "ProxyServer").as_deref(), Some("p.corp:8080"));
        assert_eq!(reg_value(out, "Nope"), None);
    }

    #[test]
    fn a_failed_download_names_what_it_was_the_host_and_where_to_look() {
        // main (W12) named the pin in the error; the proxy-aware download keeps that (merge of PB-291 with main)
        let s = download_failed("the voice model", "github.com", Some("http://mike:s3/cret@proxy.corp:3128"));
        assert!(s.starts_with("The voice model could not be downloaded: cannot reach github.com"), "{s}");
        assert!(s.contains("check the connection or the proxy") && !s.contains("s3") && !s.contains("mike"), "{s}");
        assert!(!s.contains('\n') && !s.contains(".."), "{s}");
        let p = download_failed("Python", "github.com", None);
        assert_eq!(p, "Python could not be downloaded: cannot reach github.com: check the connection or the proxy.");
    }

    #[test]
    fn a_network_failure_is_one_plain_sentence_with_the_host_and_never_a_trace() {
        let s = plain_net_error("github.com", Some("http://user:pw@proxy.corp:3128"));
        assert!(s.contains("github.com") && s.contains("check the connection or the proxy"), "{s}");
        assert!(s.contains("proxy.corp") && !s.contains("pw") && !s.contains("user"), "{s}");
        assert!(!s.contains('\n'));
        // a password with a slash: ureq takes everything up to the last '@' as the login, so the message does too
        let s = plain_net_error("github.com", Some("http://mike:s3/cret@proxy.corp:3128"));
        assert!(s.contains("proxy proxy.corp:3128:") && !s.contains("s3") && !s.contains("mike"), "{s}");
        let pip = "WARNING: Retrying (Retry(total=1)) after connection broken by 'ProxyError('Cannot connect to proxy.', \
                   NewConnectionError(\"HTTPSConnection(host='files.pythonhosted.org', port=443): Failed\"))'\n\
                   ERROR: Could not install packages due to an OSError: HTTPSConnectionPool(host='files.pythonhosted.org', port=443): Max retries exceeded";
        let p = plain_pip_error(pip, None).unwrap();
        assert!(p.contains("files.pythonhosted.org") && p.contains("check the connection or the proxy") && !p.contains('\n'), "{p}");
        assert!(!p.contains("Traceback") && !p.contains("NewConnectionError"));
        // a hash mismatch is not a network problem: it keeps pip's own words
        assert_eq!(plain_pip_error("ERROR: THESE PACKAGES DO NOT MATCH THE HASHES", None), None);
        // a package name or a word that only looks like the network is not a network problem
        assert_eq!(plain_pip_error("ERROR: No matching distribution found for pyopenssl==24.0", None), None);
        assert_eq!(plain_pip_error("ERROR: Could not find a version that satisfies the requirement proxy-tools", None), None);
        assert!(plain_pip_error("ERROR: Could not fetch URL https://pypi.org/simple/: connection refused", None).is_some());
    }

    #[test]
    fn pip_text_that_is_shown_as_it_is_never_carries_a_proxy_password() {
        let s = strip_userinfo("ERROR: bad proxy http://mike:s3cret@proxy.corp:3128/x and https://emily@ü.corp ok");
        assert!(!s.contains("s3cret") && !s.contains("mike") && !s.contains("emily@"), "{s}");
        assert!(s.contains("http://proxy.corp:3128/x") && s.contains("https://ü.corp ok"), "{s}");
        assert_eq!(strip_userinfo("no url, a@b here"), "no url, a@b here");
        assert_eq!(strip_userinfo("https://pypi.org/simple/x@1"), "https://pypi.org/simple/x@1");
        // a raw "/" in a "user:password" (round 4)
        let s = strip_userinfo("ProxyError('http://mike:s3/cret@proxy.corp:3128/x') then https://emily:a/b/c@p.corp ok");
        assert!(!s.contains("s3") && !s.contains("cret") && !s.contains("mike") && !s.contains("a/b"), "{s}");
        assert_eq!(s, "ProxyError('http://proxy.corp:3128/x') then https://p.corp ok");
        assert_eq!(strip_userinfo("https://pypi.org:443/simple/x@1"), "https://pypi.org:443/simple/x@1");
        assert_eq!(strip_userinfo("http://[::1]:8080/x@1"), "http://[::1]:8080/x@1");
    }

    #[test]
    fn the_proxys_own_password_is_cut_from_pip_text_whatever_it_looks_like() {
        let proxy = "http://mike:12/34@proxy.corp:3128";
        let s = shown_pip_text("ERROR: weird failure via http://mike:12/34@proxy.corp:3128/simple", Some(proxy));
        assert!(!s.contains("mike") && !s.contains("12/34"), "{s}");
        assert_eq!(s, "ERROR: weird failure via http://proxy.corp:3128/simple");
        let s = shown_pip_text("echo token/ab@ seen", Some("http://token/ab@proxy.corp"));
        assert!(!s.contains("token/ab"), "{s}");
        assert_eq!(shown_pip_text("plain text", Some("http://proxy.corp:3128")), "plain text");
        assert_eq!(shown_pip_text("plain text", None), "plain text");
    }

    #[test]
    fn the_disk_check_names_what_is_needed_and_what_is_free() {
        assert!(disk_check(1500, 4000).is_ok());
        let e = disk_check(1500, 900).unwrap_err();
        assert!(e.contains("1500 MB") && e.contains("900 MB"), "{e}");
        let pin = Pin { version: "3.13.18".into(), url: "u".into(), sha256: "s".into(), size: 22_000_000, name: String::new(), file: String::new() };
        assert_eq!(needed_mb(&pin, true, false), 88);
        assert_eq!(needed_mb(&pin, false, true), PACKAGES_MB);
        assert_eq!(needed_mb(&pin, false, false), 0);
        assert!(free_mb(&std::env::temp_dir()).is_some_and(|m| m > 0), "the real free space of the temp drive");
    }

    fn installed_engine(d: &Path) {
        put(&python_exe(d), "py");
        put(&venv_python(d), "py");
        put(&d.join("venv").join("Lib").join("a.py"), "12345678");
        put(&d.join("models").join("models--Systran--faster-whisper-small").join("blobs").join("m"), "model");
        put(&d.join("models").join(".locks").join("models--Systran--faster-whisper-small").join("l"), "");
        put(&d.join("component.json"), r#"{"python":"3.13.18","lock":"abc123"}"#);
        put(&d.join("config.json"), "{}");
        put(&d.join("asr_model.json"), "{}");
        put(&d.join("logs").join("call.log"), "log");
        put(&d.join("calls").join("c1").join("transcript.md"), "t");
    }

    #[test]
    fn the_engine_info_says_what_is_installed_and_how_big() {
        let d = tmp("info");
        let none = EngineInfo { python: String::new(), lock: String::new(), size_mb: 0, models: vec![], installed: false, version: String::new() };
        assert_eq!(engine_info(&d), none);
        installed_engine(&d);
        // W12: the pinned voice model is a file in models/, listed by its name; a half download is not
        put(&d.join("models").join("voice.onnx"), "v");
        put(&d.join("models").join("voice.onnx.part"), "v");
        let i = engine_info(&d);
        assert_eq!((i.python.as_str(), i.lock.as_str()), ("3.13.18", "abc123"));
        assert_eq!(i.models, ["Systran/faster-whisper-small", "voice.onnx"]);
        let v = serde_json::to_value(&i).unwrap();
        assert!(v.get("sizeMb").is_some() && v.get("models").unwrap().is_array());
        // main's Settings card (flow.ts engineInfo) reads "installed" and "version"; without them it says installed always
        assert_eq!((v["installed"].as_bool(), v["version"].as_str()), (Some(true), Some("3.13.18")));
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn the_engine_is_not_changed_while_something_runs_on_it() {
        // a call, a speed test and (from main) a preparation all run the engine's Python
        assert_eq!(engine_busy(true, true, true), Some("End the call first"));
        assert_eq!(engine_busy(false, true, true), Some("Wait for the speed test to finish"));
        assert_eq!(engine_busy(false, false, true), Some("Wait for the preparation to finish"));
        assert_eq!(engine_busy(false, false, false), None);
    }

    #[test]
    fn remove_takes_the_engine_and_the_models_but_keeps_the_persons_files() {
        let d = tmp("remove");
        installed_engine(&d);
        put(&d.join(".install-9").join("junk"), "x");
        assert_eq!(remove(&d, true).unwrap_err(), "End the call first");
        assert!(python_exe(&d).exists(), "refused: nothing was touched");
        remove(&d, false).unwrap();
        for gone in ["python", "venv", "models", "component.json", ".install-9"] {
            assert!(!d.join(gone).exists(), "{gone}");
        }
        for kept in ["config.json", "asr_model.json", "logs/call.log", "calls/c1/transcript.md"] {
            assert!(d.join(kept).exists(), "{kept}");
        }
        assert!(remove(&d, false).is_ok(), "removing twice is fine");
        assert!(!engine_info(&d).installed, "the Settings card says not installed");
        // the page then sees an engine that is not ready
        let core = tmp("remove-core");
        put(&core.join("python.json"), r#"{"version":"3.13.18","url":"u","sha256":"s","size":22000000}"#);
        put(&core.join("core.lock"), "numpy==2.5.4 \\\n    --hash=sha256:aa\n");
        put(&core.join("voices.json"), r#"{"version":"1","url":"u/voice.onnx","sha256":"s","size":26000000,"name":"the voice model","file":"voice.onnx"}"#);
        let st = status(&d, &core).unwrap();
        assert!(!st.ready);
        assert_eq!(st.extras, ["the voice model, about 26 MB"], "the removed voice model is offered again");
        let _ = (fs::remove_dir_all(&d), fs::remove_dir_all(&core));
    }

    #[test]
    fn a_leftover_of_a_crashed_install_is_swept() {
        let d = tmp("sweep");
        put(&d.join(".install-1").join("x"), "x");
        put(&d.join(".remove-2").join("x"), "x");
        put(&d.join("python.old").join("x"), "x");
        put(&d.join("venv").join("keep"), "x");
        sweep_leftovers(&d);
        assert!(!d.join(".install-1").exists() && !d.join(".remove-2").exists());
        assert!(d.join("venv").join("keep").exists());
        assert!(d.join("python.old").join("x").exists(), "an .old folder is settled by install, which knows the pins");
        let _ = fs::remove_dir_all(&d);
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
