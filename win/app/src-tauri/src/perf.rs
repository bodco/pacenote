//! PB-380 (parity H14b, PB-344 on Windows): what a support look needs to rank the causes of a slow call by numbers.
//!  1. `hardware_line`: the PC's model, CPU, memory, cores and Battery Saver, one line in versions.txt of the export.
//!  2. `Sampler` and `watch`: `logs/perf.jsonl`, one line every 5 s while a call runs, the Mac's line shape
//!     (`app/Sources/LiveTipsCore/PerfSampler.swift`): CPU and memory per role, load, power source, memory pressure.
//!     Only fixed role names and numbers: never a process name, a path or an argument. Rotated like the Mac's file
//!     (1 MB, 3 copies).
//!  3. `call_line`: the call's CPU time as one `app.log` line at the end of the call (Windows has no energy counter).
//!
//! Sources: `GetProcessTimes` (CPU), `GetProcessMemoryInfo` (PROCESS_MEMORY_COUNTERS_EX2.PrivateWorkingSetSize, the
//! private working set, the Mac's physical footprint stand-in), `GlobalMemoryStatusEx` (memory load), `GetSystemTimes`
//! and `GetSystemPowerStatus`. A process is read only when its program name is one of ours or an interpreter; its command
//! line (`NtQueryInformationProcess`, class 60, one read per process start) is matched against the role rules and then
//! dropped. Windows differences from the Mac, all on purpose:
//!  - `thermal` and `swap_used_mb` are null (no source chosen);
//!  - `load1` is a one-minute smoothed average of the busy cores (the Mac's load average is a run-queue count);
//!  - `mem_pressure` is the memory load: normal under 80%, warn from 80%, critical from 90%;
//!  - `low_power_mode` is Battery Saver; the Windows UI renderer (WebView2) is no role, its memory is not counted.
//! The file is not written while no call runs. Everything is plain std plus a few `extern "system"` declarations.

use serde_json::{json, Value};
use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

pub const INTERVAL: Duration = Duration::from_secs(5);
pub const FILE_NAME: &str = "perf.jsonl";
pub const MAX_BYTES: u64 = 1_000_000;
pub const KEEP: usize = 3;
/// The Mac's `PerfRole.names`: the only strings a role can be.
pub const ROLE_NAMES: [&str; 11] = [
    "app", "recorder", "tips_engine", "embed_server", "index", "evidence", "sx3_worker", "audiocap", "media", "translate", "other_core",
];
/// A call shorter than this has no CPU line worth reading (the Mac's energy line has the same floor).
const MIN_CALL_SECS: u64 = 30;

// ---- roles ----------------------------------------------------------------------------------------------------------

/// "C:\x\Python.exe" -> "python": the file name without folders, lower case, without ".exe".
pub fn base_name(path: &str) -> String {
    let p = path.replace('\\', "/");
    let b = p.rsplit('/').next().unwrap_or("").to_lowercase();
    b.strip_suffix(".exe").map(str::to_string).unwrap_or(b)
}

/// Whether the program is worth reading the command line of (an interpreter, a shell, or one of our helpers).
pub fn is_candidate(path: &str) -> bool {
    let b = base_name(path);
    b.starts_with("python") || matches!(b.as_str(), "audiocap" | "pnmedia" | "lt" | "bash" | "sh" | "cmd" | "powershell" | "pwsh")
}

/// Windows command-line rules, simplified: spaces separate, a double quote groups. Nothing is kept or logged.
pub fn split_command_line(s: &str) -> Vec<String> {
    let (mut out, mut cur, mut quoted, mut any) = (Vec::new(), String::new(), false, false);
    for c in s.chars() {
        match c {
            '"' => {
                quoted = !quoted;
                any = true;
            }
            c if c.is_whitespace() && !quoted => {
                if any {
                    out.push(std::mem::take(&mut cur));
                    any = false;
                }
            }
            c => {
                cur.push(c);
                any = true;
            }
        }
    }
    if any {
        out.push(cur);
    }
    out
}

/// The role of a program by its file and its arguments (the Mac's `PerfRole.classify`). Only a fixed name leaves.
pub fn classify(path: &str, args: &[String]) -> Option<&'static str> {
    let base = base_name(path);
    if base == "audiocap" {
        return Some("audiocap");
    }
    if base == "pnmedia" {
        return Some("media");
    }
    let tokens: Vec<String> = args.iter().map(|a| a.to_lowercase().replace('\\', "/")).collect();
    let module = |m: &str| tokens.iter().any(|t| t == m || t.starts_with(&format!("{m}.")));
    let file = |f: &str| tokens.iter().any(|t| t == f || t.ends_with(&format!("/{f}")));
    if file("transcriber.py") {
        return Some("recorder");
    }
    if module("livetips_m0.live") || module("livetips_m0.engine") {
        return Some("tips_engine");
    }
    if module("livetips_m0.embed_server") {
        return Some("embed_server");
    }
    if module("livetips_m0.evidence") {
        return Some("evidence");
    }
    if module("livetips_m0.sx3") || tokens.iter().any(|t| t.starts_with("livetips_m0.sx3_")) {
        return Some("sx3_worker");
    }
    if module("livetips_m0.translate_text") || module("livetips_m0.translate") || file("translate.py") {
        return Some("translate");
    }
    let lt = base == "lt" || tokens.iter().any(|t| t.ends_with("/bin/lt") || t.ends_with("/bin/lt.exe") || t.ends_with("/bin/lt.py"));
    if module("livetips_m0.index") || module("livetips_m0.semantic_index") || (lt && tokens.iter().any(|t| t == "index")) {
        return Some("index");
    }
    if tokens.iter().any(|t| t.starts_with("livetips_m0.")) {
        return Some("other_core");
    }
    None
}

// ---- the line -------------------------------------------------------------------------------------------------------

/// One process of a role, as the platform reader gives it.
#[derive(Clone, Debug)]
pub struct Proc {
    pub pid: u32,
    /// The parent's pid: a venv's `python.exe` is a launcher that starts the real interpreter as its child.
    pub parent: u32,
    /// Creation time (FILETIME ticks): with the pid it tells a new process from a reused pid.
    pub created: u64,
    pub role: &'static str,
    /// Kernel plus user time, in 100 ns ticks.
    pub cpu_100ns: u64,
    pub mem_bytes: u64,
}

#[derive(Clone, Debug, Default)]
pub struct Machine {
    pub cores: u32,
    pub battery: bool,
    pub battery_saver: bool,
    /// GlobalMemoryStatusEx.dwMemoryLoad, percent.
    pub mem_load: u32,
}

/// What one reading of the machine gives; the sampler folds it into a line.
pub struct Reading {
    pub procs: Vec<Proc>,
    pub machine: Machine,
    /// (idle, total) of GetSystemTimes, 100 ns ticks.
    pub sys: Option<(u64, u64)>,
}

pub trait Source {
    fn read(&mut self) -> Reading;
}

pub fn round1(v: f64) -> f64 {
    (v * 10.0).round() / 10.0
}

pub fn pressure_word(load: u32) -> &'static str {
    match load {
        0 => "unknown",
        1..=79 => "normal",
        80..=89 => "warn",
        _ => "critical",
    }
}

/// "2026-12-24T10:00:00Z" from Unix seconds (UTC, the way ISO8601DateFormatter writes the Mac's `at`).
pub fn iso(unix: i64) -> String {
    let days = unix.div_euclid(86_400);
    let s = unix.rem_euclid(86_400);
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + if m <= 2 { 1 } else { 0 };
    format!("{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}Z", s / 3600, s % 3600 / 60, s % 60)
}

pub fn unix_now() -> i64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0)
}

#[derive(Default)]
pub struct Sampler {
    prev: HashMap<u32, (u64, u64)>,
    last: Option<Instant>,
    sys_prev: Option<(u64, u64)>,
    load1: Option<f64>,
    /// CPU time of the whole call per role, in ns, summed from every tick (a recorder gone by the end still counts).
    pub cpu_ns: BTreeMap<&'static str, u64>,
    pub battery: bool,
}

impl Sampler {
    /// One reading. The first one only sets the baseline and returns None (the Mac does the same).
    pub fn sample(&mut self, src: &mut dyn Source, now: Instant, at_unix: i64) -> Option<String> {
        let began = Instant::now();
        let r = src.read();
        let elapsed = self.last.map(|l| now.saturating_duration_since(l).as_secs_f64());
        self.last = Some(now);
        let ms = began.elapsed().as_millis() as u64;
        self.fold(&r, elapsed, at_unix, ms)
    }

    /// The pure part: `elapsed` is None for the baseline.
    pub fn fold(&mut self, r: &Reading, elapsed: Option<f64>, at_unix: i64, sampler_ms: u64) -> Option<String> {
        let mut roles: BTreeMap<&'static str, (u64, u64, u64)> = BTreeMap::new();
        let mut next = HashMap::new();
        for p in &r.procs {
            let e = roles.entry(p.role).or_default();
            e.0 += 1;
            e.2 += p.mem_bytes;
            if let Some((created, cpu)) = self.prev.get(&p.pid) {
                if *created == p.created && p.cpu_100ns >= *cpu {
                    let d = (p.cpu_100ns - *cpu) * 100;
                    e.1 += d;
                    *self.cpu_ns.entry(p.role).or_default() += d;
                }
            }
            next.insert(p.pid, (p.created, p.cpu_100ns));
        }
        self.prev = next;
        if let (Some((idle, total)), Some((pi, pt))) = (r.sys, self.sys_prev) {
            let dt = total.saturating_sub(pt);
            if dt > 0 {
                let busy = (1.0 - idle.saturating_sub(pi) as f64 / dt as f64).clamp(0.0, 1.0) * r.machine.cores as f64;
                let a = 1.0 - (-elapsed.unwrap_or(5.0) / 60.0).exp();
                self.load1 = Some(match self.load1 {
                    Some(l) => l + a * (busy - l),
                    None => busy,
                });
            }
        }
        if r.sys.is_some() {
            self.sys_prev = r.sys;
        }
        self.battery = r.machine.battery;
        let el = elapsed.filter(|e| *e > 0.5)?;
        let mut rv: BTreeMap<String, BTreeMap<&str, Value>> = BTreeMap::new();
        for (role, (n, cpu, mem)) in roles {
            let mut o = BTreeMap::new();
            o.insert("n", json!(n));
            o.insert("cpu_pct", json!(round1(cpu as f64 / (el * 1e9) * 100.0)));
            o.insert("mem_mb", json!(mem / 1_048_576));
            rv.insert(role.to_string(), o);
        }
        let mut o: BTreeMap<&str, Value> = BTreeMap::new();
        o.insert("at", json!(iso(at_unix)));
        o.insert("cores", json!(r.machine.cores));
        o.insert("load1", json!(self.load1.map(round1)));
        o.insert("low_power_mode", json!(r.machine.battery_saver));
        o.insert("mem_pressure", json!(pressure_word(r.machine.mem_load)));
        o.insert("power", json!(if r.machine.battery { "battery" } else { "ac" }));
        o.insert("roles", json!(rv));
        o.insert("sampler_ms", json!(sampler_ms));
        o.insert("swap_used_mb", Value::Null);
        o.insert("thermal", Value::Null);
        serde_json::to_string(&o).ok()
    }
}

/// A process whose child has the same role is a launcher (the venv's `python.exe`): only the child is counted, or every
/// Python role would show twice.
pub fn drop_launchers(procs: Vec<Proc>) -> Vec<Proc> {
    let role_of: HashMap<u32, &'static str> = procs.iter().map(|p| (p.pid, p.role)).collect();
    let launchers: std::collections::HashSet<u32> =
        procs.iter().filter(|p| p.parent != p.pid && role_of.get(&p.parent) == Some(&p.role)).map(|p| p.parent).collect();
    procs.into_iter().filter(|p| !launchers.contains(&p.pid)).collect()
}

/// The app.log line of the call's CPU time (the Mac writes the call's energy here).
pub fn call_line(secs: u64, cpu_ns: &BTreeMap<&'static str, u64>, battery: bool) -> String {
    let power = if battery { "battery" } else { "ac" };
    if secs < MIN_CALL_SECS {
        return format!("call: cpu time not measured (under {MIN_CALL_SECS} s), power {power}");
    }
    let s = |r: &str| cpu_ns.get(r).copied().unwrap_or(0) as f64 / 1e9;
    let total: f64 = cpu_ns.values().map(|v| *v as f64 / 1e9).sum();
    let avg = round1(total / secs as f64 * 100.0);
    format!(
        "call: cpu time {} s over {secs} s, {avg}% of a core on average (app {} s, recorder {} s, tips engine {} s, other {} s), power {power}",
        round1(total),
        round1(s("app")),
        round1(s("recorder")),
        round1(s("tips_engine")),
        round1(total - s("app") - s("recorder") - s("tips_engine"))
    )
}

// ---- the file -------------------------------------------------------------------------------------------------------

fn rotated(path: &Path, i: usize) -> PathBuf {
    if i == 0 {
        return path.to_path_buf();
    }
    let mut s = path.as_os_str().to_os_string();
    s.push(format!(".{i}"));
    PathBuf::from(s)
}

/// LogFile.append: over `max_bytes` the file becomes `.1` (older ones move up, `.keep` goes), then the line is added.
pub fn append_rotating(path: &Path, line: &str, max_bytes: u64, keep: usize) {
    use std::io::Write;
    if let Some(dir) = path.parent() {
        let _ = std::fs::create_dir_all(dir);
    }
    if std::fs::metadata(path).map(|m| m.len() > max_bytes).unwrap_or(false) {
        let _ = std::fs::remove_file(rotated(path, keep));
        for i in (0..keep).rev() {
            if rotated(path, i).exists() {
                let _ = std::fs::rename(rotated(path, i), rotated(path, i + 1));
            }
        }
    }
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
        let _ = f.write_all(format!("{}\n", line.trim_end()).as_bytes());
    }
}

// ---- the call's clock -----------------------------------------------------------------------------------------------

/// The state of the watch between ticks: no sampler while no call runs.
pub struct Drive {
    sampler: Option<Sampler>,
    started: Option<Instant>,
    next: Option<Instant>,
}

impl Drive {
    pub fn new() -> Drive {
        Drive { sampler: None, started: None, next: None }
    }

    /// One tick of the watch (once a second in `watch`). A call that starts takes the baseline; a running call gets a
    /// line every `INTERVAL`; a call that ends writes its CPU line to app.log.
    pub fn tick(&mut self, data: &Path, running: bool, now: Instant, src: &mut dyn Source, at_unix: i64) {
        if running {
            if self.sampler.is_none() {
                let mut fresh = Sampler::default();
                let _ = fresh.sample(src, now, at_unix);
                self.sampler = Some(fresh);
                self.started = Some(now);
                self.next = Some(now + INTERVAL);
                return;
            }
            let Some(s) = self.sampler.as_mut() else { return };
            if self.next.map(|n| now >= n).unwrap_or(true) {
                self.next = Some(now + INTERVAL);
                if let Some(line) = s.sample(src, now, at_unix) {
                    append_rotating(&data.join("logs").join(FILE_NAME), &line, MAX_BYTES, KEEP);
                }
            }
        } else if let Some(s) = self.sampler.take() {
            let secs = self.started.take().map(|t| now.saturating_duration_since(t).as_secs()).unwrap_or(0);
            crate::stall::write(data, &call_line(secs, &s.cpu_ns, s.battery));
            self.next = None;
        }
    }
}

/// The watch thread: once a second it asks whether a call runs. Cost while no call runs: one lock and a sleep.
pub fn watch<R>(data: PathBuf, running: R)
where
    R: Fn() -> bool + Send + 'static,
{
    std::thread::spawn(move || {
        let mut d = Drive::new();
        let mut src = os::OsSource::default();
        loop {
            std::thread::sleep(Duration::from_secs(1));
            d.tick(&data, running(), Instant::now(), &mut src, unix_now());
        }
    });
}

// ---- hardware -------------------------------------------------------------------------------------------------------

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Facts {
    pub model: String,
    pub chip: String,
    pub memory_gb: u64,
    pub cores: u32,
    pub low_power_mode: bool,
}

fn clean(s: &str) -> String {
    let t: String = s.chars().filter(|c| !c.is_control()).collect::<String>().split_whitespace().collect::<Vec<_>>().join(" ");
    t.chars().take(80).collect()
}

/// "hardware: model=LENOVO 21HD chip=Intel(R) Core(TM) i7 memory=32 GB cores=14 low_power_mode=off" (the Mac's line).
pub fn line(f: &Facts) -> String {
    let w = |s: &str| if s.is_empty() { "?".to_string() } else { clean(s) };
    format!(
        "hardware: model={} chip={} memory={} GB cores={} low_power_mode={}",
        w(&f.model),
        w(&f.chip),
        f.memory_gb,
        f.cores,
        if f.low_power_mode { "on" } else { "off" }
    )
}

pub fn hardware_line() -> String {
    line(&os::facts())
}

// ---- the platform ---------------------------------------------------------------------------------------------------

#[cfg(windows)]
mod os {
    use super::*;
    use std::ffi::c_void;

    type Handle = *mut c_void;

    #[repr(C)]
    #[derive(Clone, Copy, Default)]
    struct FileTime {
        low: u32,
        high: u32,
    }
    impl FileTime {
        fn ticks(&self) -> u64 {
            ((self.high as u64) << 32) | self.low as u64
        }
    }

    #[repr(C)]
    struct ProcessEntry32W {
        size: u32,
        usage: u32,
        pid: u32,
        heap_id: usize,
        module_id: u32,
        threads: u32,
        parent: u32,
        pri_class: i32,
        flags: u32,
        exe: [u16; 260],
    }

    /// PROCESS_MEMORY_COUNTERS_EX2.
    #[repr(C)]
    #[derive(Default)]
    struct MemCounters {
        cb: u32,
        page_faults: u32,
        peak_ws: usize,
        ws: usize,
        quota: [usize; 4],
        pagefile: usize,
        peak_pagefile: usize,
        private_usage: usize,
        private_ws: usize,
        shared_commit: u64,
    }

    #[repr(C)]
    struct MemStatus {
        length: u32,
        load: u32,
        total_phys: u64,
        avail_phys: u64,
        total_page: u64,
        avail_page: u64,
        total_virtual: u64,
        avail_virtual: u64,
        avail_ext: u64,
    }

    #[repr(C)]
    struct PowerStatus {
        ac_line: u8,
        battery_flag: u8,
        battery_percent: u8,
        /// 1 while Battery Saver is on.
        system_status_flag: u8,
        life_time: u32,
        full_life_time: u32,
    }

    #[repr(C)]
    struct UnicodeString {
        length: u16,
        maximum: u16,
        buffer: *const u16,
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn CreateToolhelp32Snapshot(flags: u32, pid: u32) -> Handle;
        fn Process32FirstW(snapshot: Handle, entry: *mut ProcessEntry32W) -> i32;
        fn Process32NextW(snapshot: Handle, entry: *mut ProcessEntry32W) -> i32;
        fn OpenProcess(access: u32, inherit: i32, pid: u32) -> Handle;
        fn CloseHandle(h: Handle) -> i32;
        fn GetProcessTimes(h: Handle, created: *mut FileTime, exited: *mut FileTime, kernel: *mut FileTime, user: *mut FileTime) -> i32;
        fn K32GetProcessMemoryInfo(h: Handle, counters: *mut MemCounters, cb: u32) -> i32;
        fn GlobalMemoryStatusEx(s: *mut MemStatus) -> i32;
        fn GetSystemTimes(idle: *mut FileTime, kernel: *mut FileTime, user: *mut FileTime) -> i32;
        fn GetSystemPowerStatus(s: *mut PowerStatus) -> i32;
        fn GetCurrentProcessId() -> u32;
        #[cfg(test)]
        fn GetCurrentProcess() -> Handle;
    }

    #[link(name = "ntdll")]
    extern "system" {
        fn NtQueryInformationProcess(h: Handle, class: i32, info: *mut c_void, len: u32, ret: *mut u32) -> i32;
        fn NtQuerySystemInformation(class: i32, info: *mut c_void, len: u32, ret: *mut u32) -> i32;
    }

    #[link(name = "advapi32")]
    extern "system" {
        fn RegGetValueW(key: isize, sub: *const u16, value: *const u16, flags: u32, kind: *mut u32, data: *mut c_void, size: *mut u32) -> i32;
    }

    const TH32CS_SNAPPROCESS: u32 = 2;
    const PROCESS_QUERY_LIMITED_INFORMATION: u32 = 0x1000;
    /// ProcessCommandLineInformation: needs only PROCESS_QUERY_LIMITED_INFORMATION (Windows 8.1 and later).
    const PROCESS_COMMAND_LINE_INFORMATION: i32 = 60;
    /// SystemProcessInformation and the status for a buffer that is too small.
    const SYSTEM_PROCESS_INFORMATION: i32 = 5;
    const STATUS_INFO_LENGTH_MISMATCH: i32 = 0xC000_0004u32 as i32;
    const HKEY_LOCAL_MACHINE: isize = 0x8000_0002u32 as i32 as isize;
    const RRF_RT_REG_SZ: u32 = 2;

    fn wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    fn reg_string(sub: &str, value: &str) -> String {
        let (sub, value) = (wide(sub), wide(value));
        let mut buf = vec![0u16; 256];
        let mut size = (buf.len() * 2) as u32;
        let rc = unsafe { RegGetValueW(HKEY_LOCAL_MACHINE, sub.as_ptr(), value.as_ptr(), RRF_RT_REG_SZ, std::ptr::null_mut(), buf.as_mut_ptr() as *mut c_void, &mut size) };
        if rc != 0 {
            return String::new();
        }
        let n = buf.iter().position(|c| *c == 0).unwrap_or(buf.len());
        String::from_utf16_lossy(&buf[..n])
    }

    fn power() -> (bool, bool) {
        let mut s = PowerStatus { ac_line: 255, battery_flag: 0, battery_percent: 0, system_status_flag: 0, life_time: 0, full_life_time: 0 };
        if unsafe { GetSystemPowerStatus(&mut s) } == 0 {
            return (false, false);
        }
        (crate::power::battery_of(s.ac_line), s.system_status_flag == 1)
    }

    fn memory_status() -> Option<MemStatus> {
        let mut m = MemStatus { length: std::mem::size_of::<MemStatus>() as u32, load: 0, total_phys: 0, avail_phys: 0, total_page: 0, avail_page: 0, total_virtual: 0, avail_virtual: 0, avail_ext: 0 };
        (unsafe { GlobalMemoryStatusEx(&mut m) } != 0).then_some(m)
    }

    fn cores() -> u32 {
        std::thread::available_parallelism().map(|n| n.get() as u32).unwrap_or(1)
    }

    pub fn facts() -> Facts {
        let bios = "HARDWARE\\DESCRIPTION\\System\\BIOS";
        let maker = reg_string(bios, "SystemManufacturer");
        let product = reg_string(bios, "SystemProductName");
        Facts {
            model: format!("{maker} {product}").trim().to_string(),
            chip: reg_string("HARDWARE\\DESCRIPTION\\System\\CentralProcessor\\0", "ProcessorNameString"),
            memory_gb: memory_status().map(|m| (m.total_phys as f64 / 1_073_741_824.0).round() as u64).unwrap_or(0),
            cores: cores(),
            low_power_mode: power().1,
        }
    }

    /// The command line of a process, read once to name its role; never stored beyond the call.
    fn command_line(h: Handle) -> Option<String> {
        let mut buf = vec![0u64; 4096]; // 32 KB, aligned for the UNICODE_STRING header
        let mut ret = 0u32;
        let st = unsafe { NtQueryInformationProcess(h, PROCESS_COMMAND_LINE_INFORMATION, buf.as_mut_ptr() as *mut c_void, (buf.len() * 8) as u32, &mut ret) };
        if st < 0 {
            return None;
        }
        let us = unsafe { &*(buf.as_ptr() as *const UnicodeString) };
        let (base, end) = (buf.as_ptr() as usize, buf.as_ptr() as usize + buf.len() * 8);
        let (p, bytes) = (us.buffer as usize, us.length as usize);
        if p < base + std::mem::size_of::<UnicodeString>() || p % 2 != 0 || p + bytes > end {
            return None;
        }
        let units = unsafe { std::slice::from_raw_parts(p as *const u16, bytes / 2) };
        Some(String::from_utf16_lossy(units))
    }

    /// One row of the process list: what the system gives without opening the process.
    pub struct Entry {
        pub pid: u32,
        pub parent: u32,
        pub name: String,
        /// Creation time (FILETIME ticks, the same clock as `GetProcessTimes`); only the system walk has it.
        pub created: Option<u64>,
    }

    /// The process list through the Toolhelp snapshot (no creation times): the fallback of `system_processes`.
    fn toolhelp_processes() -> Vec<Entry> {
        let mut out = Vec::new();
        let snap = unsafe { CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0) };
        if snap.is_null() || snap as isize == -1 {
            return out;
        }
        let mut e: ProcessEntry32W = unsafe { std::mem::zeroed() };
        e.size = std::mem::size_of::<ProcessEntry32W>() as u32;
        let mut ok = unsafe { Process32FirstW(snap, &mut e) } != 0;
        while ok {
            let name_len = e.exe.iter().position(|c| *c == 0).unwrap_or(e.exe.len());
            out.push(Entry { pid: e.pid, parent: e.parent, name: String::from_utf16_lossy(&e.exe[..name_len]), created: None });
            ok = unsafe { Process32NextW(snap, &mut e) } != 0;
        }
        unsafe { CloseHandle(snap) };
        out
    }

    /// The process list in one call without opening any process (PB-424): SYSTEM_PROCESS_INFORMATION has the pid, the
    /// parent, the image name and the creation time of every process. The creation time is what tells a process we
    /// know is not ours from a new one that got the same pid, so a known one needs no OpenProcess. None when the call
    /// or the layout cannot be trusted (then the Toolhelp list is used, as before).
    fn system_processes(buf: &mut Vec<u64>) -> Option<Vec<Entry>> {
        // Offsets of the 64-bit layout.
        const CREATE_TIME: usize = 32;
        const IMAGE_NAME: usize = 56; // UNICODE_STRING: length u16, maximum u16, the pointer at +8
        const PID: usize = 80;
        const PARENT: usize = 88;
        const MIN_ENTRY: usize = 96;
        if std::mem::size_of::<usize>() != 8 {
            return None;
        }
        if buf.len() < 1 << 17 {
            buf.resize(1 << 17, 0); // 1 MB, kept between readings
        }
        let mut ret = 0u32;
        let mut tries = 0;
        loop {
            let st = unsafe { NtQuerySystemInformation(SYSTEM_PROCESS_INFORMATION, buf.as_mut_ptr() as *mut c_void, (buf.len() * 8) as u32, &mut ret) };
            if st == STATUS_INFO_LENGTH_MISMATCH && tries < 4 {
                tries += 1;
                buf.resize((ret as usize + 65_536) / 8 + 1, 0);
                continue;
            }
            if st < 0 {
                return None;
            }
            break;
        }
        let total = buf.len() * 8;
        let base = buf.as_ptr() as *const u8;
        let base_addr = base as usize;
        let mut out = Vec::with_capacity(512);
        let mut off = 0usize;
        while off + MIN_ENTRY <= total {
            let at = |o: usize| unsafe { base.add(off + o) };
            let next = unsafe { (at(0) as *const u32).read_unaligned() } as usize;
            let created = unsafe { (at(CREATE_TIME) as *const i64).read_unaligned() };
            let name_bytes = unsafe { (at(IMAGE_NAME) as *const u16).read_unaligned() } as usize;
            let name_ptr = unsafe { (at(IMAGE_NAME + 8) as *const usize).read_unaligned() };
            let pid = unsafe { (at(PID) as *const usize).read_unaligned() } as u32;
            let parent = unsafe { (at(PARENT) as *const usize).read_unaligned() } as u32;
            let name = if name_bytes > 0 && name_ptr % 2 == 0 && name_ptr >= base_addr && name_ptr + name_bytes <= base_addr + total {
                let units = unsafe { std::slice::from_raw_parts(name_ptr as *const u16, name_bytes / 2) };
                String::from_utf16_lossy(units)
            } else {
                String::new()
            };
            out.push(Entry { pid, parent, name, created: (created > 0).then_some(created as u64) });
            if next == 0 {
                break;
            }
            off += next;
        }
        (!out.is_empty()).then_some(out)
    }

    #[derive(Default)]
    pub struct OsSource {
        /// pid -> (creation time, role): the command line is read once per process start. A process that is not ours
        /// (role None) is not opened again while the system list shows the same creation time for its pid (PB-424).
        cache: HashMap<u32, (u64, Option<&'static str>)>,
        /// The system list's buffer, kept between readings.
        list_buf: Vec<u64>,
        /// Test only (PB-424): how many times a process already known not to be ours was opened again.
        #[cfg(test)]
        pub not_ours_opens: usize,
    }

    impl Source for OsSource {
        fn read(&mut self) -> Reading {
            let mut procs = Vec::new();
            let mut seen = std::collections::HashSet::new();
            let me = unsafe { GetCurrentProcessId() };
            let list = system_processes(&mut self.list_buf).unwrap_or_else(toolhelp_processes);
            for e in &list {
                let is_me = e.pid == me;
                if !is_me && !is_candidate(&e.name) {
                    continue;
                }
                seen.insert(e.pid);
                if !is_me {
                    if let (Some(created), Some((cached, None))) = (e.created, self.cache.get(&e.pid)) {
                        if *cached == created {
                            continue; // the same process, known not to be ours: nothing to open
                        }
                    }
                }
                if let Some(p) = self.proc(e.pid, e.parent, &e.name, is_me, e.created) {
                    procs.push(p);
                }
            }
            self.cache.retain(|pid, _| seen.contains(pid));
            let procs = drop_launchers(procs);
            let m = memory_status();
            let (battery, battery_saver) = power();
            let (mut idle, mut kernel, mut user) = (FileTime::default(), FileTime::default(), FileTime::default());
            let sys = (unsafe { GetSystemTimes(&mut idle, &mut kernel, &mut user) } != 0).then(|| (idle.ticks(), kernel.ticks() + user.ticks()));
            Reading { procs, machine: Machine { cores: cores(), battery, battery_saver, mem_load: m.map(|m| m.load).unwrap_or(0) }, sys }
        }
    }

    /// Test only (PB-424): the system list's row of this process and the Toolhelp row of it, with this process's
    /// creation time by `GetProcessTimes`, to prove the system list reads the layout right.
    #[cfg(test)]
    pub fn own_rows() -> (Option<Entry>, Option<Entry>, u64) {
        let me = unsafe { GetCurrentProcessId() };
        let mut buf = Vec::new();
        let sys = system_processes(&mut buf).and_then(|l| l.into_iter().find(|e| e.pid == me));
        let tool = toolhelp_processes().into_iter().find(|e| e.pid == me);
        let (mut c, mut x, mut k, mut u) = (FileTime::default(), FileTime::default(), FileTime::default(), FileTime::default());
        let ok = unsafe { GetProcessTimes(GetCurrentProcess(), &mut c, &mut x, &mut k, &mut u) };
        assert!(ok != 0, "GetProcessTimes failed");
        (sys, tool, c.ticks())
    }

    /// Test only (PB-423): every process the snapshot walks and how many of them are candidates (each one costs an
    /// OpenProcess per reading). The cost of a reading grows with both, so a red timing test says what the machine held.
    #[cfg(test)]
    pub fn process_population() -> (usize, usize) {
        let (mut all, mut candidates) = (0, 0);
        let snap = unsafe { CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0) };
        if snap.is_null() || snap as isize == -1 {
            return (0, 0);
        }
        let mut e: ProcessEntry32W = unsafe { std::mem::zeroed() };
        e.size = std::mem::size_of::<ProcessEntry32W>() as u32;
        let mut ok = unsafe { Process32FirstW(snap, &mut e) } != 0;
        while ok {
            let n = e.exe.iter().position(|c| *c == 0).unwrap_or(e.exe.len());
            all += 1;
            if is_candidate(&String::from_utf16_lossy(&e.exe[..n])) {
                candidates += 1;
            }
            ok = unsafe { Process32NextW(snap, &mut e) } != 0;
        }
        unsafe { CloseHandle(snap) };
        (all, candidates)
    }

    impl OsSource {
        fn proc(&mut self, pid: u32, parent: u32, name: &str, is_me: bool, listed_created: Option<u64>) -> Option<Proc> {
            #[cfg(test)]
            if matches!(self.cache.get(&pid), Some((_, None))) {
                self.not_ours_opens += 1;
            }
            let h = unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid) };
            if h.is_null() {
                // Access denied or gone: silently skipped. A denied process is not ours either (ours run as this user),
                // so with its creation time from the list it is not asked again while it is the same process.
                if let Some(created) = listed_created {
                    if !matches!(self.cache.get(&pid), Some((c, _)) if *c == created) {
                        self.cache.insert(pid, (created, None));
                    }
                }
                return None;
            }
            let out = (|| {
                let (mut c, mut x, mut k, mut u) = (FileTime::default(), FileTime::default(), FileTime::default(), FileTime::default());
                if unsafe { GetProcessTimes(h, &mut c, &mut x, &mut k, &mut u) } == 0 {
                    return None;
                }
                let created = c.ticks();
                let cached = self.cache.get(&pid).copied();
                let role = match cached {
                    Some((cr, role)) if cr == created => role,
                    _ => {
                        let role = if is_me {
                            Some("app")
                        } else {
                            command_line(h).and_then(|l| classify(name, &split_command_line(&l)))
                        };
                        self.cache.insert(pid, (created, role));
                        role
                    }
                }?;
                let mut mc = MemCounters::default();
                mc.cb = std::mem::size_of::<MemCounters>() as u32;
                // PrivateWorkingSetSize is the EX2 layout; if the call refuses it, the EX layout (cb 80) gives the private
                // commit (PrivateUsage), which is never below the private working set.
                let mem = if unsafe { K32GetProcessMemoryInfo(h, &mut mc, mc.cb) } != 0 {
                    mc.private_ws as u64
                } else {
                    let mut ex = MemCounters::default();
                    ex.cb = (std::mem::size_of::<MemCounters>() - 16) as u32;
                    if unsafe { K32GetProcessMemoryInfo(h, &mut ex, ex.cb) } != 0 { ex.private_usage as u64 } else { 0 }
                };
                Some(Proc { pid, parent, created, role, cpu_100ns: k.ticks() + u.ticks(), mem_bytes: mem })
            })();
            unsafe { CloseHandle(h) };
            out
        }
    }
}

#[cfg(not(windows))]
mod os {
    use super::*;

    #[derive(Default)]
    pub struct OsSource;

    impl Source for OsSource {
        fn read(&mut self) -> Reading {
            Reading { procs: Vec::new(), machine: Machine::default(), sys: None }
        }
    }

    pub fn facts() -> Facts {
        Facts::default()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(s: &str) -> Vec<String> {
        split_command_line(s)
    }

    const PY: &str = "C:\\Users\\Mike\\AppData\\Roaming\\Pacenote\\core\\python\\python.exe";

    #[test]
    fn the_hardware_line_is_the_macs_line() {
        let f = Facts { model: "LENOVO 21HD".into(), chip: "Intel(R) Core(TM) i7-1370P".into(), memory_gb: 32, cores: 20, low_power_mode: false };
        assert_eq!(line(&f), "hardware: model=LENOVO 21HD chip=Intel(R) Core(TM) i7-1370P memory=32 GB cores=20 low_power_mode=off");
        let g = Facts { low_power_mode: true, ..Facts::default() };
        assert_eq!(line(&g), "hardware: model=? chip=? memory=0 GB cores=0 low_power_mode=on");
        let messy = Facts { model: "A\u{0}B\n  C".into(), ..Facts::default() };
        assert!(line(&messy).starts_with("hardware: model=AB C chip=?"));
        assert!(!hardware_line().contains('\n'));
    }

    #[test]
    fn the_role_names_are_the_macs_role_names() {
        let swift = include_str!("../../../../app/Sources/LiveTipsCore/PerfSampler.swift");
        let start = swift.find("public static let names = [").expect("PerfRole.names");
        let list = &swift[start..swift[start..].find(']').unwrap() + start];
        let mac: Vec<&str> = list.split('"').skip(1).step_by(2).collect();
        assert_eq!(mac, ROLE_NAMES);
    }

    #[test]
    fn a_role_comes_from_the_program_and_its_arguments_only() {
        let c = |p: &str, a: &str| classify(p, &args(a));
        assert_eq!(c(PY, &format!("\"{PY}\" \"C:\\Users\\Mike\\AppData\\Roaming\\Pacenote\\recorder\\src\\transcriber.py\" --call Emily")), Some("recorder"));
        assert_eq!(c(PY, "python.exe -m livetips_m0.live"), Some("tips_engine"));
        assert_eq!(c(PY, "python.exe -u -m livetips_m0.engine"), Some("tips_engine"));
        assert_eq!(c(PY, "python.exe -m livetips_m0.embed_server"), Some("embed_server"));
        assert_eq!(c(PY, "python.exe -m livetips_m0.evidence.app"), Some("evidence"));
        assert_eq!(c(PY, "python.exe -m livetips_m0.sx3.worker"), Some("sx3_worker"));
        assert_eq!(c(PY, "python.exe -m livetips_m0.sx3_drive plan"), Some("sx3_worker"), "the Windows shell's module name (sx3.rs)");
        assert_eq!(c(PY, &format!("\"{PY}\" -m livetips_m0.live --config C:\\data\\config.json --md C:\\x\\call.md --from-start")), Some("tips_engine"));
        assert_eq!(c(PY, "python.exe -m livetips_m0.embed_server --model-dir C:\\m --port 11435 --idle-exit 600"), Some("embed_server"));
        assert_eq!(c(PY, "python.exe C:\\data\\src\\transcriber.py --from-control"), Some("recorder"));
        assert_eq!(c(PY, "python.exe -m livetips_m0.callnotes --md C:\\x\\call.md"), Some("other_core"));
        assert_eq!(c(PY, "python.exe C:\\data\\bin\\lt index C:\\Users\\Mike\\Projects"), Some("index"));
        assert_eq!(c(PY, "python.exe -m livetips_m0.project_index"), Some("other_core"));
        assert_eq!(c(PY, "python.exe C:\\x\\src\\translate.py"), Some("translate"));
        assert_eq!(c(PY, "python.exe -m livetips_m0.sheetcall prepare"), Some("other_core"));
        assert_eq!(c("C:\\x\\bin\\AudioCap.exe", "audiocap.exe sessions"), Some("audiocap"));
        assert_eq!(c("C:\\x\\bin\\pnmedia.exe", ""), Some("media"));
        assert_eq!(c(PY, "python.exe -m http.server"), None);
        assert_eq!(c("C:\\Windows\\System32\\cmd.exe", "cmd.exe /c dir"), None);
        assert!(is_candidate(PY) && is_candidate("C:\\x\\PythonW.exe") && is_candidate("pnmedia.exe") && is_candidate("lt.exe"));
        assert!(!is_candidate("C:\\Program Files\\Google\\Chrome\\chrome.exe") && !is_candidate("notepad.exe"));
        assert_eq!(base_name("C:\\x\\Python.EXE"), "python");
    }

    #[test]
    fn a_command_line_splits_like_windows_does() {
        assert_eq!(split_command_line("\"C:\\Program Files\\py\\python.exe\" -m  livetips_m0.live \"\" x"), ["C:\\Program Files\\py\\python.exe", "-m", "livetips_m0.live", "", "x"]);
        assert!(split_command_line("   ").is_empty());
    }

    struct Fake(Vec<Reading>);
    impl Source for Fake {
        fn read(&mut self) -> Reading {
            if self.0.len() > 1 { self.0.remove(0) } else { self.0[0].clone_reading() }
        }
    }
    impl Reading {
        fn clone_reading(&self) -> Reading {
            Reading { procs: self.procs.clone(), machine: self.machine.clone(), sys: self.sys }
        }
    }

    fn proc(pid: u32, role: &'static str, cpu_s: f64, mb: u64) -> Proc {
        Proc { pid, parent: 0, created: 1000 + pid as u64, role, cpu_100ns: (cpu_s * 1e7) as u64, mem_bytes: mb * 1_048_576 }
    }

    fn machine() -> Machine {
        Machine { cores: 8, battery: false, battery_saver: false, mem_load: 55 }
    }

    const TOP_KEYS: [&str; 10] = ["at", "cores", "load1", "low_power_mode", "mem_pressure", "power", "roles", "sampler_ms", "swap_used_mb", "thermal"];

    #[test]
    fn a_line_has_the_macs_keys_roles_and_numbers_only() {
        let mut s = Sampler::default();
        let first = Reading { procs: vec![proc(10, "app", 100.0, 300), proc(20, "recorder", 50.0, 900)], machine: machine(), sys: Some((1_000, 2_000)) };
        assert!(s.fold(&first, None, 0, 1).is_none(), "the first reading is the baseline");
        let second = Reading {
            procs: vec![proc(10, "app", 102.5, 310), proc(20, "recorder", 55.0, 910), proc(21, "recorder", 1.0, 100), proc(30, "audiocap", 1.0, 20)],
            machine: machine(),
            sys: Some((1_000 + 5_000_000, 2_000 + 10_000_000)),
        };
        let line = s.fold(&second, Some(5.0), 1_766_570_400, 2).expect("the second reading is a line");
        assert!(!line.contains('\n'));
        let v: Value = serde_json::from_str(&line).unwrap();
        let keys: Vec<&str> = v.as_object().unwrap().keys().map(|k| k.as_str()).collect();
        assert_eq!(keys, TOP_KEYS, "the Mac's keys, sorted");
        assert_eq!(v["at"], "2025-12-24T10:00:00Z");
        assert_eq!(v["roles"]["app"], json!({"n": 1, "cpu_pct": 50.0, "mem_mb": 310}));
        assert_eq!(v["roles"]["recorder"]["n"], 2);
        assert_eq!(v["roles"]["recorder"]["cpu_pct"], 100.0, "a process that is new in this tick adds no CPU, the old one 5 s");
        assert_eq!(v["roles"]["recorder"]["mem_mb"], 1010);
        assert!(v["thermal"].is_null() && v["swap_used_mb"].is_null());
        assert_eq!(v["power"], "ac");
        assert_eq!(v["mem_pressure"], "normal");
        assert_eq!(v["load1"], 4.0, "half of 8 cores busy");
        for r in v["roles"].as_object().unwrap().keys() {
            assert!(ROLE_NAMES.contains(&r.as_str()), "{r}");
        }
        assert_eq!(pressure_word(80), "warn");
        assert_eq!(pressure_word(95), "critical");
        assert_eq!(pressure_word(0), "unknown");
        assert_eq!(s.cpu_ns["app"], 2_500_000_000);
    }

    #[test]
    fn a_launcher_and_its_interpreter_are_one_process() {
        let mut launcher = proc(40, "recorder", 0.1, 5);
        let mut real = proc(41, "recorder", 9.0, 800);
        launcher.parent = 7;
        real.parent = 40;
        let mut other = proc(42, "tips_engine", 1.0, 100);
        other.parent = 40; // another role under the same parent is not a launcher pair
        let kept = drop_launchers(vec![launcher, real, other]);
        let pids: Vec<u32> = kept.iter().map(|p| p.pid).collect();
        assert_eq!(pids, [41, 42]);
    }

    #[test]
    fn a_reused_pid_is_not_a_cpu_jump() {
        let mut s = Sampler::default();
        let a = Reading { procs: vec![proc(10, "app", 100.0, 1)], machine: machine(), sys: None };
        s.fold(&a, None, 0, 0);
        let mut p = proc(10, "recorder", 0.5, 1);
        p.created += 1; // another process, the same pid
        let b = Reading { procs: vec![p], machine: machine(), sys: None };
        let v: Value = serde_json::from_str(&s.fold(&b, Some(5.0), 0, 0).unwrap()).unwrap();
        assert_eq!(v["roles"]["recorder"]["cpu_pct"], 0.0);
    }

    #[test]
    fn nothing_but_numbers_and_fixed_words_is_in_a_line() {
        let mut s = Sampler::default();
        let r = Reading { procs: vec![proc(1, "app", 1.0, 1)], machine: machine(), sys: None };
        s.fold(&r, None, 0, 0);
        let line = s.fold(&r, Some(5.0), 0, 0).unwrap();
        let home = std::env::var("USERPROFILE").or_else(|_| std::env::var("HOME")).unwrap_or_else(|_| "C:\\Users\\Mike".into());
        assert!(!line.contains(&home) && !line.contains("python") && !line.to_lowercase().contains(".exe") && !line.contains('\\'));
    }

    #[test]
    fn the_time_reads_as_iso_utc() {
        assert_eq!(iso(0), "1970-01-01T00:00:00Z");
        assert_eq!(iso(951_782_400), "2000-02-29T00:00:00Z");
        assert_eq!(iso(1_766_570_400), "2025-12-24T10:00:00Z");
    }

    fn temp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-perf-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        d
    }

    fn read_of(cpu: f64) -> Reading {
        Reading { procs: vec![proc(10, "app", cpu, 300), proc(20, "recorder", cpu * 2.0, 900)], machine: machine(), sys: None }
    }

    #[test]
    fn lines_come_every_five_seconds_only_while_a_call_runs() {
        let d = temp("drive");
        let log = d.join("logs").join(FILE_NAME);
        let t0 = Instant::now();
        let mut src = Fake((0..40).map(|i| read_of(i as f64)).collect());
        let mut drive = Drive::new();
        for s in 0..=3 {
            drive.tick(&d, false, t0 + Duration::from_secs(s), &mut src, 1_766_570_400);
        }
        assert!(!log.exists(), "no call, no file");
        for s in 4..=20 {
            drive.tick(&d, true, t0 + Duration::from_secs(s), &mut src, 1_766_570_400 + s as i64);
        }
        let text = std::fs::read_to_string(&log).unwrap();
        assert_eq!(text.lines().count(), 3, "a baseline at 4 s, lines at 9, 14 and 19 s: {text}");
        assert!(text.lines().all(|l| serde_json::from_str::<Value>(l).is_ok()));
        for s in 21..=40 {
            drive.tick(&d, false, t0 + Duration::from_secs(s), &mut src, 0);
        }
        assert_eq!(std::fs::read_to_string(&log).unwrap().lines().count(), 3, "the call ended: no more lines");
        let applog = std::fs::read_to_string(d.join("logs").join("app.log")).unwrap();
        assert_eq!(applog.lines().filter(|l| l.contains("call: cpu time not measured (under 30 s)")).count(), 1, "{applog}");
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn the_call_line_gives_cpu_seconds_and_survives_a_recorder_that_is_gone() {
        let mut m = BTreeMap::new();
        m.insert("app", 20_000_000_000u64);
        m.insert("recorder", 60_000_000_000);
        m.insert("tips_engine", 10_000_000_000);
        m.insert("audiocap", 10_000_000_000);
        assert_eq!(
            call_line(100, &m, false),
            "call: cpu time 100 s over 100 s, 100% of a core on average (app 20 s, recorder 60 s, tips engine 10 s, other 10 s), power ac"
        );
        assert_eq!(call_line(12, &m, true), "call: cpu time not measured (under 30 s), power battery");
        let mut s = Sampler::default();
        s.fold(&read_of(0.0), None, 0, 0);
        s.fold(&read_of(5.0), Some(5.0), 0, 0);
        let gone = Reading { procs: vec![proc(10, "app", 6.0, 300)], machine: machine(), sys: None };
        s.fold(&gone, Some(5.0), 0, 0);
        assert_eq!(s.cpu_ns["recorder"], 10_000_000_000, "the recorder's CPU stays in the call's total after it exits");
    }

    #[test]
    fn perf_jsonl_rotates_by_size_and_keeps_three() {
        let d = temp("rot");
        let f = d.join("logs").join(FILE_NAME);
        for i in 0..8 {
            append_rotating(&f, &format!("{i}{}", "x".repeat(300)), 200, KEEP);
        }
        assert!(f.exists() && rotated(&f, 1).exists() && rotated(&f, 2).exists() && rotated(&f, 3).exists());
        assert!(!rotated(&f, 4).exists(), "only three copies are kept");
        assert!(MAX_BYTES <= 2_000_000 && INTERVAL == Duration::from_secs(5));
        let _ = std::fs::remove_dir_all(&d);
    }

    #[cfg(windows)]
    #[test]
    fn this_machine_gives_this_process_with_real_numbers() {
        let mut src = os::OsSource::default();
        let mut s = Sampler::default();
        let t0 = Instant::now();
        assert!(s.sample(&mut src, t0, 0).is_none());
        let busy = Instant::now();
        let mut x = 1.0f64;
        while busy.elapsed() < Duration::from_millis(700) {
            x = (x + 1.0).sqrt();
        }
        assert!(x > 0.0);
        let line = s.sample(&mut src, t0 + Duration::from_secs(1), unix_now()).expect("a line");
        let v: Value = serde_json::from_str(&line).unwrap();
        let app = &v["roles"]["app"];
        assert_eq!(app["n"], 1);
        assert!(app["cpu_pct"].as_f64().unwrap() > 30.0, "{line}");
        assert!(app["mem_mb"].as_u64().unwrap() > 0, "{line}");
        assert!(v["cores"].as_u64().unwrap() > 0);
        let facts = os::facts();
        assert!(facts.memory_gb > 0 && facts.cores > 0, "{facts:?}");
    }

    /// The calling thread's CPU time by the scheduler's clock tick (GetThreadTimes, about 15.6 ms steps: a thread is
    /// charged a whole tick when it runs at the tick). Too coarse and too noisy for the reading check: under load the
    /// same work read 13.6 to 31.2 ms per batch on it, while the cycle clock below read 20.8 to 24.5 ms (PB-423,
    /// round 6). Kept only as the independent clock the slow-reading proof burns by.
    #[cfg(windows)]
    fn tick_thread_cpu_us() -> u64 {
        use windows_sys::Win32::Foundation::FILETIME;
        use windows_sys::Win32::System::Threading::{GetCurrentThread, GetThreadTimes};
        let z = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
        let (mut c, mut x, mut k, mut u) = (z, z, z, z);
        let ok = unsafe { GetThreadTimes(GetCurrentThread(), &mut c, &mut x, &mut k, &mut u) };
        assert!(ok != 0, "GetThreadTimes failed");
        let t = |f: FILETIME| (((f.dwHighDateTime as u64) << 32) | f.dwLowDateTime as u64) / 10; // 100 ns units
        t(k) + t(u)
    }

    /// One TSC reading taken next to an Instant; a pair split by a preemption is read again (one clock reading, not a
    /// test retry).
    #[cfg(all(windows, target_arch = "x86_64"))]
    fn tsc_at_instant() -> (Instant, u64) {
        loop {
            let a = unsafe { core::arch::x86_64::_rdtsc() };
            let t = Instant::now();
            let b = unsafe { core::arch::x86_64::_rdtsc() };
            if b - a < 100_000 {
                return (t, a + (b - a) / 2);
            }
        }
    }

    /// TSC cycles per second. The TSC runs at a constant rate whatever the load, so a wall-time calibration holds on
    /// a busy machine too.
    #[cfg(all(windows, target_arch = "x86_64"))]
    fn tsc_hz() -> f64 {
        static HZ: std::sync::OnceLock<f64> = std::sync::OnceLock::new();
        *HZ.get_or_init(|| {
            let (t0, c0) = tsc_at_instant();
            std::thread::sleep(Duration::from_millis(200));
            let (t1, c1) = tsc_at_instant();
            (c1 - c0) as f64 / t1.duration_since(t0).as_secs_f64()
        })
    }

    /// The calling thread's own CPU time (kernel plus user) in microseconds, precise to well under a microsecond:
    /// QueryThreadCycleTime counts the TSC cycles the thread really ran, so it neither counts the time the thread
    /// waits for a core (wall time does) nor charges whole scheduler ticks (GetThreadTimes does) (PB-423).
    #[cfg(all(windows, target_arch = "x86_64"))]
    fn thread_cpu_us() -> u64 {
        #[link(name = "kernel32")]
        extern "system" {
            fn QueryThreadCycleTime(thread: *mut core::ffi::c_void, cycles: *mut u64) -> i32;
        }
        let mut cycles = 0u64;
        let ok = unsafe { QueryThreadCycleTime(windows_sys::Win32::System::Threading::GetCurrentThread(), &mut cycles) };
        assert!(ok != 0, "QueryThreadCycleTime failed");
        (cycles as f64 / tsc_hz() * 1e6) as u64
    }

    /// Without a TSC (not x86_64) only the tick clock is reachable.
    #[cfg(all(windows, not(target_arch = "x86_64")))]
    fn thread_cpu_us() -> u64 {
        tick_thread_cpu_us()
    }

    /// Average CPU time per call of `f` over `n` calls, in microseconds.
    #[cfg(windows)]
    fn cpu_us_per_call(n: u64, mut f: impl FnMut()) -> u64 {
        let t0 = thread_cpu_us();
        for _ in 0..n {
            f();
        }
        (thread_cpu_us() - t0) / n
    }

    #[cfg(windows)]
    const READING_CPU_LIMIT_US: u64 = 10_000;

    /// How many candidate processes (`is_candidate`) a quiet PC runs: 28 to 31 were counted in PB-423.
    #[cfg(windows)]
    const REFERENCE_CANDIDATES: u64 = 30;

    /// The CPU allowance of one reading, in microseconds. One reading costs about 0.51 to 0.58 ms of CPU for every
    /// candidate process (python, bash, sh, cmd, powershell, pwsh and our helpers). A quiet PC has about 30 of them
    /// (15 to 17 ms per reading); this PC with the agent pipelines and the load job running has 42 to 49 (22 to 27 ms). So a fixed
    /// limit tested how many shells the machine runs, not the code (PB-423). Up to `REFERENCE_CANDIDATES` the limit is
    /// `READING_CPU_LIMIT_US` as before; above it each extra candidate adds `READING_CPU_LIMIT_US / REFERENCE_CANDIDATES`
    /// (about 333 us). Since PB-424 a known process that is not ours is not opened again, so a reading costs about 5 ms at 60
    /// candidates (12 ms before) and the limit is 10 ms (it was 25 ms).
    #[cfg(windows)]
    fn reading_allowance_us(candidates: usize) -> u64 {
        READING_CPU_LIMIT_US * (candidates as u64).max(REFERENCE_CANDIDATES) / REFERENCE_CANDIDATES
    }

    /// Fixed number of measured batches; always all of them, never an early exit (an estimator, not a retry).
    #[cfg(windows)]
    const READING_BATCHES: usize = 5;

    /// The rule both tests go through: 10 ms of CPU per reading (0.2% of a core every 5 s; 25 ms before PB-424) at up to 30 candidate
    /// processes and more above that (`reading_allowance_us` of the larger count taken before and after), measured as the thread's
    /// CPU time per reading, not wall time. The readings run in `READING_BATCHES` batches of `n`, spread over time by a
    /// short sleep (which costs no CPU), and the cheapest batch counts: contention from other tests only adds CPU to a
    /// batch, so the minimum is the cost of the reading itself. A reading that really costs too much is slow in every
    /// batch, so the minimum still fails.
    #[cfg(windows)]
    fn assert_reading_cpu_under_limit(n: u64, mut read: impl FnMut()) {
        let mut batches = Vec::with_capacity(READING_BATCHES);
        let mut wall = Vec::with_capacity(READING_BATCHES);
        thread_cpu_us(); // the clock's one-time calibration stays out of the first batch
        let (_, candidates_before) = os::process_population();
        for i in 0..READING_BATCHES {
            if i > 0 {
                std::thread::sleep(Duration::from_millis(200));
            }
            let w0 = Instant::now();
            batches.push(cpu_us_per_call(n, &mut read));
            wall.push(w0.elapsed().as_micros() as u64 / n);
        }
        let per_call = *batches.iter().min().unwrap();
        let (all, candidates_after) = os::process_population();
        let candidates = candidates_before.max(candidates_after);
        let limit = reading_allowance_us(candidates);
        let facts = format!("limit {limit}, batches {batches:?}, wall per call {wall:?}, processes {all}, candidates {candidates}");
        println!("one reading, CPU microseconds per call: {per_call} (cheapest; {facts})");
        assert!(per_call < limit, "CPU per reading: {per_call} us; {facts}");
    }

    #[cfg(windows)]
    #[test]
    fn a_reading_costs_well_under_half_a_percent_of_a_core() {
        let mut src = os::OsSource::default();
        let warm = src.read();
        println!("processes in one reading: {}", warm.procs.len());
        assert_reading_cpu_under_limit(8, || {
            let r = src.read();
            assert!(r.procs.iter().any(|p| p.role == "app"));
        });
    }

    /// Shells that only wait (PB-424): `cmd /k` on a piped stdin, hidden, no child of its own. They carry a candidate
    /// name, are not ours, and end when the guard goes (also when a test panics).
    #[cfg(windows)]
    struct Waiters(Vec<std::process::Child>);

    #[cfg(windows)]
    impl Waiters {
        fn start(n: usize) -> Waiters {
            use std::os::windows::process::CommandExt;
            use std::process::{Command, Stdio};
            let mut guard = Waiters(Vec::new());
            for _ in 0..n {
                let child = Command::new("cmd")
                    .args(["/d", "/q", "/k"])
                    .stdin(Stdio::piped())
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
                    .spawn()
                    .expect("start a waiting cmd");
                guard.0.push(child);
            }
            guard
        }
    }

    #[cfg(windows)]
    impl Drop for Waiters {
        fn drop(&mut self) {
            for c in &mut self.0 {
                let _ = c.kill();
                let _ = c.wait();
            }
        }
    }

    /// PB-424: the system list reads this process's row like the Toolhelp snapshot and `GetProcessTimes` do (the
    /// creation time is what a known process is told by without being opened).
    #[cfg(windows)]
    #[test]
    fn the_system_list_gives_this_process_the_same_facts_as_the_snapshot() {
        let (sys, tool, created) = os::own_rows();
        let (sys, tool) = (sys.expect("system list has this process"), tool.expect("snapshot has this process"));
        assert_eq!(sys.created, Some(created), "creation time");
        assert_eq!(sys.parent, tool.parent, "parent");
        assert!(sys.name.eq_ignore_ascii_case(&tool.name) && !sys.name.is_empty(), "name {:?} vs {:?}", sys.name, tool.name);
    }

    /// PB-424: once a reading has seen a candidate that is not ours, the next readings do not open it again.
    #[cfg(windows)]
    #[test]
    fn a_process_known_not_to_be_ours_is_not_opened_again() {
        let (_, have) = os::process_population();
        let _waiters = Waiters::start(60usize.saturating_sub(have).max(10));
        let mut src = os::OsSource::default();
        src.read(); // first sight: the command line is read once
        let before = src.not_ours_opens;
        for _ in 0..3 {
            let r = src.read();
            assert!(r.procs.iter().any(|p| p.role == "app"));
        }
        let again = src.not_ours_opens - before;
        println!("opens of a known not-ours process in 3 readings: {again}");
        assert_eq!(again, 0, "{again} opens of processes already known not to be ours in 3 readings");
    }

    /// PB-424: with 60 candidate processes a reading costs at most 10 ms of thread CPU (one reading cost 0.51 to 0.58 ms
    /// for every candidate by the PB-423 estimate; measured in PB-424: 12.3 ms at 60 candidates before, about 5 ms after).
    #[cfg(windows)]
    #[test]
    fn a_reading_with_sixty_candidates_costs_at_most_ten_milliseconds() {
        let _waiters = Waiters::start(60); // its own 60: another test's waiters may end while this one measures
        let mut src = os::OsSource::default();
        src.read(); // the command lines are read once, in the first reading
        thread_cpu_us(); // the clock's one-time calibration stays out of the batches
        let mut batches = Vec::new();
        for i in 0..READING_BATCHES {
            if i > 0 {
                std::thread::sleep(Duration::from_millis(200));
            }
            batches.push(cpu_us_per_call(8, || {
                src.read();
            }));
        }
        let per_call = *batches.iter().min().unwrap();
        let (all, candidates) = os::process_population();
        let facts = format!("batches {batches:?}, processes {all}, candidates {candidates}");
        assert!(candidates >= 60, "fewer than 60 candidates ran: {facts}");
        println!("PB-424 one reading, CPU microseconds per call: {per_call} ({facts})");
        assert!(per_call <= 10_000, "CPU per reading: {per_call} us; {facts}");
    }

    #[cfg(windows)]
    #[test]
    fn the_allowance_follows_the_candidate_count_above_the_reference() {
        assert_eq!(reading_allowance_us(0), 10_000);
        assert_eq!(reading_allowance_us(30), 10_000);
        assert_eq!(reading_allowance_us(45), 15_000);
        assert_eq!(reading_allowance_us(60), 20_000);
    }

    #[cfg(windows)]
    #[test]
    #[should_panic(expected = "CPU per reading")]
    fn the_cpu_measure_catches_a_reading_that_really_costs_too_much() {
        // A deliberately slow reading: each call burns 4 times the allowance of the current population (so a small
        // shift in the count cannot bring it under 3 times) of the thread's CPU by the independent tick clock, so the
        // same check (every batch, hence also the cheapest one) must fail at any load. A cycle clock that read too low would let
        // this reading pass and so fail this proof.
        let burn_us = 4 * reading_allowance_us(os::process_population().1);
        assert_reading_cpu_under_limit(2, || {
            let t = tick_thread_cpu_us();
            while tick_thread_cpu_us() - t < burn_us {
                std::hint::black_box(0u64);
            }
        });
    }

    #[cfg(all(windows, target_arch = "x86_64"))]
    #[test]
    fn the_cpu_clock_reads_a_short_burn_above_zero_and_within_its_wall_time() {
        // A 2 ms busy loop: its CPU time is above zero and never above its wall time (plus 5% and 100 us for the
        // calibration). The tick clock fails this: it reads such a burn as 0 or as a whole 15.6 ms tick.
        let (w0, c0) = (Instant::now(), thread_cpu_us());
        while w0.elapsed() < Duration::from_millis(2) {
            std::hint::black_box(0u64);
        }
        let (cpu, wall) = (thread_cpu_us() - c0, w0.elapsed().as_micros() as u64);
        // A conversion that read too high fails here; one that read too low fails the slow-reading proof above.
        assert!(cpu > 0 && cpu <= wall * 105 / 100 + 100, "cpu {cpu} us, wall {wall} us");
    }
}
