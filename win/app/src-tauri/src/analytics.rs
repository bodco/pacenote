//! W15 (parity G7): product analytics and telemetry through the core's `livetips_m0.analytics` (the Mac's
//! AnalyticsTracker and Analytics rules, the same catalog `rules/analytics.yaml`). Help improve Pacenote is the
//! Mac's switch (`shareUsage` and `usageLog` in settings.json, on by default, D15); with it off nothing is queued or
//! sent. Only event names and numbers go, never the words of a call. Only `flush` uses the saved session; it asks for
//! its access token over stdin (`session.rs`).
use serde_json::{json, Value};
use std::path::Path;
use std::process::{Command, Stdio};

use crate::{account, session};

/// The page's steps: the switch (consent), one event (track), Show what is sent (preview).
pub const PAGE_OPS: [&str; 3] = ["consent", "track", "preview"];

/// `python -m livetips_m0.analytics <args> --app-version <v> --ui-lang <lang> --line <line> [--signed-in]`.
pub fn command(python: &Path, core: &Path, data: &Path, args: &[String], version: &str, lang: &str, line: &str, signed_in: bool) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.analytics"]);
    c.args(args);
    c.args(["--app-version", version, "--ui-lang", lang, "--line", line]);
    if signed_in {
        c.arg("--signed-in");
    }
    c.current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").env("PYTHONDONTWRITEBYTECODE", "1");
    c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    c
}

/// What `flush` reads on stdin: the saved session when there is one to use (none while Windows Hello keeps it closed).
pub fn flush_request(session: Option<&Value>) -> Value {
    match session {
        Some(s) => json!({ "session": s }),
        None => json!({}),
    }
}

/// The page's request as the core's arguments; anything else is refused before Python starts.
pub fn page_args(op: &str, on: Option<bool>, event: Option<&str>, props: Option<&Value>, scr: Option<&str>) -> Result<Vec<String>, String> {
    let mut a = vec![op.to_string()];
    match op {
        "consent" => a.push(match on { Some(true) => "--on", Some(false) => "--off", None => "--get" }.into()),
        "track" => {
            let e = event.filter(|e| !e.is_empty() && e.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_')).ok_or("bad event")?;
            a.extend(["--event".into(), e.into()]);
            if let Some(p) = props {
                a.extend(["--props".into(), p.to_string()]);
            }
            if let Some(s) = scr.filter(|s| !s.is_empty()) {
                a.extend(["--scr".into(), s.into()]);
            }
        }
        "preview" => {}
        _ => return Err(format!("unknown analytics step {op}")),
    }
    Ok(a)
}

/// W15 (G7): one `action` event (AnalyticsTracker.action) as the core's arguments: the button's name from the catalog
/// and the screen it was on; the core checks both against rules/analytics.yaml and keeps nothing without consent.
pub fn action_args(name: &str, scr: &str) -> Result<Vec<String>, String> {
    page_args("track", None, Some("action"), Some(&json!({ "name": name })), Some(scr))
}

/// The screen of a question's place: the tips window's, or the main window's Home (AnalyticsTracker's two places).
pub fn ask_screen(place: &str) -> &'static str {
    if place == "tips" { "tips_window" } else { "home" }
}

/// The facts `call --ended` takes at the end of a call (CallEndedFacts): its minutes; the core finds the rest (the
/// tips shown, the asks, whether it was recorded) in the call's files. PB-465: `load` is the call's raw load
/// (`CallLoad::facts`); the core turns it into call_ended's buckets (`call_load_params`), the same as the Mac's.
pub fn ended(minutes: u64, load: Value) -> Value {
    json!({ "minutes": minutes, "rated": 0, "load": load })
}

/// PB-465: the load of one call as the shell sees it, from the power signals read every few seconds of the call
/// (`signals_now`): the share on battery, the worst memory load (the Mac's words) and the battery level at
/// the first and the last reading. Windows has no per-process energy counter and no swap figure here: call_ended
/// leaves energy and swap_peak out.
#[derive(Debug, Default, Clone, PartialEq)]
pub struct CallLoad {
    samples: u32,
    battery: u32,
    worst: u8,
    first_pct: Option<u8>,
    last_pct: Option<u8>,
}

impl CallLoad {
    pub fn sample(&mut self, s: &crate::power::Signals) {
        self.samples += 1;
        if s.battery {
            self.battery += 1;
        }
        let rank = match crate::power::memory_word(s.memory_load) {
            "normal" => 1,
            "warn" => 2,
            "critical" => 3,
            _ => 0,
        };
        self.worst = self.worst.max(rank);
        if self.samples == 1 {
            self.first_pct = s.percent;
        }
        self.last_pct = s.percent;
    }

    /// The raw facts for `ended`: these readings, the recorder's numbers from the call's last status (asr_rtf,
    /// queue_peak, load_mode, load_reason, asr_model) and the PC's memory. They stay on this PC; only buckets go.
    pub fn facts(&self, minutes: u64, status: Option<&Value>, mem_bytes: Option<u64>) -> Value {
        let mut f = json!({ "minutes": minutes });
        if self.samples > 0 {
            f["battery_share"] = json!(self.battery as f64 / self.samples as f64);
            f["all_battery"] = json!(self.battery == self.samples);
        }
        if let Some(w) = ["", "normal", "warn", "critical"].get(self.worst as usize).filter(|w| !w.is_empty()) {
            f["mem_pressure"] = json!(w);
        }
        if let (Some(a), Some(b)) = (self.first_pct, self.last_pct) {
            f["batt_start"] = json!(a);
            f["batt_end"] = json!(b);
        }
        if let Some(m) = mem_bytes.filter(|m| *m > 0) {
            f["mem_bytes"] = json!(m);
        }
        if let Some(s) = status {
            for k in ["asr_rtf", "queue_peak"] {
                if let Some(n) = s.get(k).filter(|v| v.is_number()) {
                    f[k] = n.clone();
                }
            }
            if let Some(m) = s.get("load_mode").and_then(|v| v.as_str()) {
                f["load_mode"] = json!(m);
                f["load_reason"] = s.get("load_reason").cloned().unwrap_or(Value::Null);
            }
            if let Some(m) = s.get("asr_model").and_then(|v| v.as_str()) {
                f["asr_model"] = json!(m);
            }
        }
        f
    }
}

#[cfg(windows)]
fn memory_status() -> Option<windows_sys::Win32::System::SystemInformation::MEMORYSTATUSEX> {
    use windows_sys::Win32::System::SystemInformation::{GlobalMemoryStatusEx, MEMORYSTATUSEX};
    let mut m: MEMORYSTATUSEX = unsafe { std::mem::zeroed() };
    m.dwLength = std::mem::size_of::<MEMORYSTATUSEX>() as u32;
    if unsafe { GlobalMemoryStatusEx(&mut m) } == 0 { None } else { Some(m) }
}

/// PB-465: `GetPhysicallyInstalledSystemMemory`'s kilobytes as bytes; 0 or an overflow is unknown.
pub fn installed_bytes(kb: u64) -> Option<u64> {
    if kb == 0 { None } else { kb.checked_mul(1024) }
}

/// PB-465: the memory for mem_class: the installed memory (the Mac's physicalMemory counts it the same way), else
/// what Windows can use (`ullTotalPhys`, less the firmware's and the graphics' share, so a 16 GB PC would read as "8").
/// The larger of the two when both are known (some VMs report a wrong or small installed size).
pub fn memory_for_class(installed: Option<u64>, usable: Option<u64>) -> Option<u64> {
    match (installed, usable.filter(|&u| u > 0)) {
        (Some(i), Some(u)) => Some(i.max(u)),
        (i, u) => i.or(u),
    }
}

/// PB-465: the PC's physical memory in bytes (call_ended's mem_class); None when it cannot be read.
#[cfg(windows)]
pub fn total_memory() -> Option<u64> {
    use windows_sys::Win32::System::SystemInformation::GetPhysicallyInstalledSystemMemory;
    let mut kb: u64 = 0;
    let installed = if unsafe { GetPhysicallyInstalledSystemMemory(&mut kb) } == 0 { None } else { installed_bytes(kb) };
    memory_for_class(installed, memory_status().map(|m| m.ullTotalPhys))
}

#[cfg(not(windows))]
pub fn total_memory() -> Option<u64> {
    None
}

/// PB-465: the power source, the battery level and the memory load now, as `power.rs` reads them for the load mode
/// (`GetSystemPowerStatus`, `GlobalMemoryStatusEx`), for one `CallLoad::sample`.
#[cfg(windows)]
pub fn signals_now() -> crate::power::Signals {
    use windows_sys::Win32::System::Power::{GetSystemPowerStatus, SYSTEM_POWER_STATUS};
    let mut s: SYSTEM_POWER_STATUS = unsafe { std::mem::zeroed() };
    let (battery, percent) = if unsafe { GetSystemPowerStatus(&mut s) } == 0 {
        (false, None)
    } else {
        (crate::power::battery_of(s.ACLineStatus), crate::power::percent_of(s.BatteryLifePercent))
    };
    crate::power::Signals { battery, percent, memory_load: memory_status().map(|m| m.dwMemoryLoad) }
}

#[cfg(not(windows))]
pub fn signals_now() -> crate::power::Signals {
    crate::power::Signals { battery: false, percent: None, memory_load: None }
}

/// G7 (D45, Rights.analyticsPolicy): the organizations' signed `usage_analytics` policies and the default organization,
/// as the last account answer of this run gave them (the core verified the records). None: not known yet.
static POLICY: std::sync::Mutex<Option<(Value, String)>> = std::sync::Mutex::new(None);

/// Keeps the policy of a `rights` answer: only `on` and `member_choice` values of organization ids, the rest dropped.
pub fn remember_policy(rights: &Value) {
    let mut m = serde_json::Map::new();
    if let Some(o) = rights.get("analytics_policy").and_then(|v| v.as_object()) {
        for (k, v) in o {
            let ok_id = !k.is_empty() && k.len() <= 64 && k.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_');
            if ok_id && matches!(v.as_str(), Some("on") | Some("member_choice")) {
                m.insert(k.to_lowercase(), v.clone());
            }
        }
    }
    let dorg = rights.get("default_org").and_then(|v| v.as_str()).unwrap_or("").to_lowercase();
    if let Ok(mut p) = POLICY.lock() {
        *p = Some((Value::Object(m), dorg));
    }
}

fn known_policy() -> Option<(Value, String)> {
    POLICY.lock().ok().and_then(|p| p.clone())
}

/// `--policy '{"<org>": "on"}' --default-org <id>` for the core.
pub fn policy_args(policy: &Value, default_org: &str) -> Vec<String> {
    let mut a = vec!["--policy".to_string(), policy.to_string()];
    if !default_org.is_empty() {
        a.extend(["--default-org".to_string(), default_org.to_string()]);
    }
    a
}

/// G7 (settings_snapshot): what only the shell knows, as yes or no and a count: a Google account, a Notion or HubSpot
/// key in Credential Manager, the ticked calendars (a calendar not listed follows the default: primary on). Never a
/// name, an address or a key.
pub fn snapshot_facts(google: &[crate::gcal::Account], notion: bool, hubspot: bool) -> Value {
    let calendars: usize = google.iter().map(|a| {
        let on = a.calendars.values().filter(|v| **v).count();
        if a.calendars.is_empty() { 1 } else { on }
    }).sum();
    json!({ "google": !google.is_empty(), "notion": notion, "hubspot": hubspot, "calendars": calendars })
}

/// The server for the steps that send: flush (v2) and weekly (schema 1, with the variant's Worker as fallback, G7).
pub fn server_args(args: &[String], line: &crate::line::Line) -> Vec<String> {
    match args.first().map(|s| s.as_str()) {
        Some("flush") => vec!["--api".into(), line.api.clone()],
        Some("weekly") if line.telemetry.starts_with("https://") => vec!["--api".into(), line.api.clone(), "--worker".into(), line.telemetry.clone()],
        Some("weekly") => vec!["--api".into(), line.api.clone()],
        _ => vec![],
    }
}

/// G7 (tipLine): `tips --file <call>.tips.jsonl`, only for a tips file of a call.
pub fn tips_args(tips_file: &str) -> Option<Vec<String>> {
    tips_file.ends_with(".tips.jsonl").then(|| vec!["tips".into(), "--file".into(), tips_file.to_string()])
}

/// Runs one step of the core; only `flush` uses the saved session.
pub fn run(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, lang: &str, args: &[String]) -> Result<Value, String> {
    let ctx = session::Ctx { python, core, data, line, version };
    let (mut step, saved) = session::begin(line)?;
    let signed_in = saved.is_some();
    let flush = args.first().map(|s| s == "flush").unwrap_or(false);
    let mut all = args.to_vec();
    if signed_in && known_policy().is_none() {
        // the cache on this PC, no network: the core checks the signed records and answers the policy
        let _ = account::run(python, core, data, line, version, &json!({ "op": "rights" }));
    }
    if let Some((p, d)) = known_policy().filter(|_| signed_in) {
        all.extend(policy_args(&p, &d));
    }
    all.extend(server_args(args, line));
    let open = !(crate::hello::lock_on(&line.credential_target) && !crate::hello::unlocked());
    let req = if flush && open { flush_request(saved.as_ref()) } else { json!({}) };
    let cmd = command(python, core, data, &all, version, lang, &line.line, signed_in);
    let answer = session::run(&ctx, "analytics", cmd, &req, &mut step, |_| {})?;
    Ok(if flush { session::settle(line, &step, answer) } else { answer })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_action_is_a_track_of_the_catalog_event_with_its_screen() {
        assert_eq!(action_args("end_call", "tips_window").unwrap(), vec!["track", "--event", "action", "--props", r#"{"name":"end_call"}"#, "--scr", "tips_window"]);
        assert_eq!(ask_screen("tips"), "tips_window");
        assert_eq!(ask_screen("window"), "home");
    }

    #[test]
    fn the_page_s_steps_become_the_core_s_arguments() {
        assert_eq!(page_args("consent", None, None, None, None).unwrap(), ["consent", "--get"]);
        assert_eq!(page_args("consent", Some(false), None, None, None).unwrap(), ["consent", "--off"]);
        let p = json!({"name": "open_console"});
        assert_eq!(page_args("track", None, Some("action"), Some(&p), Some("settings")).unwrap(), ["track", "--event", "action", "--props", r#"{"name":"open_console"}"#, "--scr", "settings"]);
        assert!(page_args("track", None, Some("Bad Event; rm"), None, None).is_err());
        assert!(page_args("flush", None, None, None, None).is_err(), "the page never sends");
    }

    #[test]
    fn the_signed_policy_reaches_the_core_with_only_known_values() {
        remember_policy(&json!({ "analytics_policy": { "ORG-1": "on", "o2": "member_choice", "o3": "off", "../x": "on" }, "default_org": "ORG-1" }));
        let (p, d) = known_policy().unwrap();
        assert_eq!(p, json!({ "org-1": "on", "o2": "member_choice" }));
        assert_eq!(d, "org-1");
        assert_eq!(policy_args(&p, &d), ["--policy", r#"{"o2":"member_choice","org-1":"on"}"#, "--default-org", "org-1"]);
        assert_eq!(policy_args(&json!({}), ""), ["--policy", "{}"]);
        remember_policy(&json!({}));
        assert_eq!(known_policy().unwrap(), (json!({}), String::new()));
    }

    #[test]
    fn only_the_sending_steps_get_the_server_and_weekly_the_worker() {
        let mut l = crate::line::current();
        l.api = "https://api.example.com".into();
        l.telemetry = "https://w.example.com/v1/batch".into();
        assert_eq!(server_args(&["flush".into()], &l), ["--api", "https://api.example.com"]);
        assert_eq!(server_args(&["weekly".into()], &l), ["--api", "https://api.example.com", "--worker", "https://w.example.com/v1/batch"]);
        assert!(server_args(&["tips".into()], &l).is_empty() && server_args(&["launch".into()], &l).is_empty());
        l.telemetry = String::new();
        assert_eq!(server_args(&["weekly".into()], &l), ["--api", "https://api.example.com"]);
        assert_eq!(tips_args("C:/p/live/x/.work/a.app.tips.jsonl").unwrap(), ["tips", "--file", "C:/p/live/x/.work/a.app.tips.jsonl"]);
        assert!(tips_args("C:/p/a.app.md").is_none());
    }

    #[test]
    fn the_snapshot_facts_are_yes_no_and_counts_only() {
        let a = |e: &str, c: &[(&str, bool)]| crate::gcal::Account { email: e.into(), scopes: vec![], calendars: c.iter().map(|(k, v)| (k.to_string(), *v)).collect() };
        let f = snapshot_facts(&[a("mike@example.com", &[]), a("emily@example.com", &[("primary", true), ("team", true), ("old", false)])], true, false);
        assert_eq!(f, json!({ "google": true, "notion": true, "hubspot": false, "calendars": 3 }));
        assert!(!f.to_string().contains("example.com"));
        assert_eq!(snapshot_facts(&[], false, false)["calendars"], 0);
    }

    #[test]
    fn flush_carries_the_saved_session_only() {
        assert_eq!(flush_request(Some(&json!({"email": "mike@example.com"})))["session"]["email"], "mike@example.com");
        assert_eq!(flush_request(None), json!({}));
        let c = command(Path::new("py"), Path::new("C:/core"), Path::new("C:/data"), &["launch".into()], "0.1.0", "uk", "dev", true);
        let args: Vec<String> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(args, ["-m", "livetips_m0.analytics", "launch", "--app-version", "0.1.0", "--ui-lang", "uk", "--line", "dev", "--signed-in"]);
        assert_eq!(ended(42, json!({})), json!({"minutes": 42, "rated": 0, "load": {}}));
    }

    #[test]
    fn pb465_the_call_load_is_raw_facts_for_the_core() {
        use crate::power::Signals;
        let mut l = CallLoad::default();
        assert_eq!(l.facts(3, None, None), json!({"minutes": 3}), "nothing read: only the minutes");
        l.sample(&Signals { battery: true, percent: Some(80), memory_load: Some(50) });
        l.sample(&Signals { battery: true, percent: Some(78), memory_load: Some(96) });
        l.sample(&Signals { battery: false, percent: Some(77), memory_load: Some(91) });
        let status = json!({"asr_rtf": 0.62, "queue_peak": 4, "load_mode": "full", "load_reason": null,
                            "asr_model": "Systran/faster-whisper-small", "file": "C:\\calls\\a.md", "lines": 12});
        let f = l.facts(30, Some(&status), Some(17_179_869_184));
        assert_eq!(f, json!({"minutes": 30, "battery_share": 2.0 / 3.0, "all_battery": false, "mem_pressure": "critical",
                             "batt_start": 80, "batt_end": 77, "mem_bytes": 17_179_869_184u64, "asr_rtf": 0.62, "queue_peak": 4,
                             "load_mode": "full", "load_reason": null, "asr_model": "Systran/faster-whisper-small"}));
        assert!(f.get("file").is_none() && f.get("lines").is_none(), "only the load keys of the status");
        let mut quiet = CallLoad::default();
        quiet.sample(&Signals { battery: false, percent: None, memory_load: None });
        let q = quiet.facts(10, Some(&json!({"asr_rtf": "fast"})), None);
        assert_eq!(q, json!({"minutes": 10, "battery_share": 0.0, "all_battery": false}), "unknown words and numbers are left out");
        let _ = signals_now();
    }

    #[test]
    fn pb465_mem_class_counts_the_installed_memory() {
        assert_eq!(installed_bytes(16_777_216), Some(17_179_869_184), "16 GB installed is the fixture's 16 GB vector");
        assert_eq!(installed_bytes(0), None, "0 KB is unknown");
        assert_eq!(installed_bytes(u64::MAX), None, "an overflow is unknown");
        // a 16 GB PC: Windows can use about 15.8 GiB, the class must still be 16
        let usable = 16_965_000_000u64;
        assert_eq!(memory_for_class(Some(17_179_869_184), Some(usable)), Some(17_179_869_184));
        assert_eq!(memory_for_class(None, Some(usable)), Some(usable), "the usable memory when the installed is unknown");
        assert_eq!(memory_for_class(Some(1_073_741_824), Some(usable)), Some(usable), "a too small installed size loses");
        assert_eq!(memory_for_class(None, Some(0)), None);
        assert_eq!(memory_for_class(None, None), None);
        if let Some(b) = total_memory() {
            assert!(b >= 1_073_741_824, "this PC has at least 1 GB: {b}");
        }
    }
}
