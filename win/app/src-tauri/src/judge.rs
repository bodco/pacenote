//! W15 (C4, PB-92, PB-257): the quality judge after a call, as the Mac's QualityJudge and CallEngine.pumpJudge. The
//! core's `livetips_m0.quality_judge` decides and scores (rules/quality.yaml); the shell checks the rules only it can
//! see (Rate tips and Help improve Pacenote in settings.json, the saved way to the AI), waits 60 s after the call so
//! the notes go first, runs one call at a time and never during a call: a call that starts stops the judge, and that
//! call goes back to the queue once. Without Rate tips or Help improve Pacenote the judge only writes the skip.
use serde_json::Value;
use std::collections::VecDeque;
use std::path::Path;
use std::process::Command;
use std::sync::Mutex;

/// The judge's exit when a call started during the run (quality_judge.REQUEUE_EXIT).
pub const REQUEUE_EXIT: i32 = 75;
/// The after-call jobs (notes, Notion, the server copy) go first.
pub const DELAY_AFTER_CALL_S: u64 = 60;

#[derive(Clone, Debug, PartialEq)]
pub struct Pending {
    pub file: String,
    pub ended: String,
    pub facts: Vec<String>,
    pub stops: u32,
    pub why: String,
}

/// QualityJudge.appWhy for Windows: the AI goes by the Claude key ("api") or Claude Code ("code"); there is no model
/// on this PC and no economy mode, and the spending limits are kept by the server (win-account-speakers).
pub fn app_why(share_quality: bool, analytics: bool, route: &str, available: bool) -> &'static str {
    if !share_quality {
        return "off";
    }
    if !analytics {
        return "analytics_off";
    }
    if route == "local" {
        return "local_route";
    }
    if route.is_empty() || !available {
        return "no_route";
    }
    ""
}

/// QualityJudge.analyticsOn: Help improve Pacenote is the switch and the usage log under it.
pub fn analytics_on(st: &Value) -> bool {
    crate::settings::flag(st, "shareUsage", true) && crate::settings::flag(st, "usageLog", true)
}

pub fn share_quality(st: &Value) -> bool {
    crate::settings::flag(st, "shareQuality", true)
}

/// QualityJudge.jobWhy: the Privacy switches first, then the call's own reason, then the route rules.
pub fn job_why(app: &str, p: &Pending) -> String {
    if app == "off" || app == "analytics_off" || p.why.is_empty() {
        app.to_string()
    } else {
        p.why.clone()
    }
}

/// The facts the judge reads besides the transcript (call_ended's minutes, brief and type; the call type of the
/// tips window as auto, presentation or interview; the hiring role).
pub fn facts(minutes: u64, req: &Value) -> Vec<String> {
    let mut f = vec!["--minutes".into(), minutes.to_string()];
    let brief = if req.get("prepBase").and_then(|v| v.as_str()).is_some_and(|s| !s.is_empty()) { "chosen" } else { "none" };
    f.extend(["--brief".into(), brief.into()]);
    let ct = req.get("call_type").and_then(|v| v.as_str()).unwrap_or("").to_lowercase();
    let kind = if ct.contains("present") {
        "presentation"
    } else if ct.contains("interview") || ct.contains("hiring") {
        "interview"
    } else {
        "auto"
    };
    f.extend(["--call-type".into(), kind.into()]);
    if let Some(r) = req.get("hiring_role").and_then(|v| v.as_str()).filter(|s| !s.is_empty()) {
        f.extend(["--role".into(), r.into()]);
    }
    f
}

/// An ISO time in UTC ("2026-12-21T10:00:00Z") of seconds since 1970, for `--ended`.
pub fn iso(secs: u64) -> String {
    let (days, rem) = ((secs / 86_400) as i64, secs % 86_400);
    // civil_from_days (H. Hinnant)
    let z = days + 719_468;
    let era = (if z >= 0 { z } else { z - 146_096 }) / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + if m <= 2 { 1 } else { 0 };
    format!("{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}Z", rem / 3600, rem % 3600 / 60, rem % 60)
}

pub fn now_iso() -> String {
    iso(std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0))
}

/// PB-257: the owner's night pass reads the queue again at 01:05 local time (QualityJudge.nextNight, the night window
/// of rules/quality.yaml > owner > night, start 1, end 6).
pub const NIGHT_START_HOUR: u32 = 1;
pub const NIGHT_MINUTE: u32 = 5;
pub const NIGHT_END_HOUR: u32 = 6;

/// PB-257 (CallEngine.scheduleNightJudge): the night pass is due when the local clock (`YYYY-MM-DDTHH:MM:SS`) is from
/// 01:05 to before 06:00 and this night's pass has not run yet; the answer is the night's key (its local date). A PC
/// asleep at 01:05 does it on a wake before 06:00, otherwise the next night, as the Mac's wall-clock deadline.
pub fn night_due(local: &str, last: Option<&str>) -> Option<String> {
    let day = local.get(0..10)?;
    let h: u32 = local.get(11..13)?.parse().ok()?;
    let m: u32 = local.get(14..16)?.parse().ok()?;
    let inside = (h, m) >= (NIGHT_START_HOUR, NIGHT_MINUTE) && h < NIGHT_END_HOUR;
    (inside && last != Some(day)).then(|| day.to_string())
}

/// QualityJudge.args.
pub fn args(p: &Pending, app_why: &str, me: &str, state_dir: &Path) -> Vec<String> {
    let mut a: Vec<String> = vec!["-m".into(), "livetips_m0.quality_judge".into(), "--md".into(), p.file.clone(), "--me-label".into(), me.into(), "--app-why".into(), app_why.into(), "--ended".into(), p.ended.clone(), "--state-dir".into(), state_dir.display().to_string()];
    a.extend(p.facts.iter().cloned());
    a
}

/// QualityJudge.requeue: back to the queue once when a call cut the run.
pub fn requeue(p: &Pending, status: Option<i32>, cut_by_call: bool) -> Option<Pending> {
    if (status == Some(REQUEUE_EXIT) || cut_by_call) && p.stops < 1 {
        let mut n = p.clone();
        n.stops += 1;
        return Some(n);
    }
    None
}

/// QualityJudge.leftovers: `quality_judge --leftover` prints the calls a quit left without a final state.
pub fn leftovers(rows: &Value) -> Vec<Pending> {
    rows.as_array()
        .map(|a| {
            a.iter()
                .filter_map(|r| {
                    let file = r.get("md")?.as_str().filter(|s| !s.is_empty())?.to_string();
                    let ended = r.get("ended")?.as_str().filter(|s| s.len() >= 19)?.to_string();
                    let mut facts = vec![];
                    if let Some(m) = r.get("minutes").and_then(|v| v.as_i64()) {
                        facts.extend(["--minutes".to_string(), m.to_string()]);
                    }
                    for k in ["brief", "type"] {
                        if let Some(v) = r.get(k).and_then(|v| v.as_str()).filter(|s| !s.is_empty()) {
                            facts.extend([format!("--{k}"), v.to_string()]);
                        }
                    }
                    Some(Pending { file, ended, facts, stops: 0, why: String::new() })
                })
                .collect()
        })
        .unwrap_or_default()
}

/// The waiting calls and the one being judged (its pid, so a call or a switch can stop it).
#[derive(Default)]
pub struct Queue {
    pub waiting: VecDeque<Pending>,
    pub running: Option<(Pending, u32)>,
    pub stop_why: Option<String>,
    pub cut_by_call: bool,
}

pub static QUEUE: Mutex<Queue> = Mutex::new(Queue { waiting: VecDeque::new(), running: None, stop_why: None, cut_by_call: false });

impl Queue {
    /// A call joins the queue (a call already waiting is replaced, as removeAll + append).
    pub fn add(&mut self, p: Pending) {
        self.waiting.retain(|x| x.file != p.file);
        self.waiting.push_back(p);
    }

    /// The next call to judge, unless one runs or a call is on.
    pub fn next(&mut self, call_on: bool) -> Option<Pending> {
        if self.running.is_some() || call_on {
            return None;
        }
        self.waiting.pop_front()
    }

    /// After a run: the stop reason to mark (a Privacy switch), or the call back to the queue once.
    pub fn finished(&mut self, p: &Pending, status: Option<i32>) -> Option<String> {
        self.running = None;
        let cut = std::mem::take(&mut self.cut_by_call);
        if let Some(w) = self.stop_why.take() {
            return Some(w);
        }
        if let Some(again) = requeue(p, status, cut) {
            self.waiting.push_back(again);
        }
        None
    }
}

/// CallTag.of: the call's tag in the spend ledger (the first 6 bytes of SHA-256 of the transcript's stem, in hex).
pub fn call_tag(file: &str) -> String {
    use sha2::{Digest, Sha256};
    let name = Path::new(file).file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let stem = name.strip_suffix(".named.md").or_else(|| name.strip_suffix(".md")).unwrap_or(&name);
    Sha256::digest(stem.as_bytes())[..6].iter().map(|b| format!("{b:02x}")).collect()
}

/// Ends the running judge (a call started, or a Privacy switch went off); its call is handled by `Queue::finished`.
pub fn stop(why: Option<&str>) {
    let pid = {
        let Ok(mut q) = QUEUE.lock() else { return };
        let Some((_, pid)) = q.running.as_ref() else { return };
        let pid = *pid;
        match why {
            Some(w) => q.stop_why = Some(w.to_string()),
            None => q.cut_by_call = true,
        }
        pid
    };
    kill(pid);
}

#[cfg(windows)]
fn kill(pid: u32) {
    use windows_sys::Win32::Foundation::CloseHandle;
    use windows_sys::Win32::System::Threading::{OpenProcess, TerminateProcess, PROCESS_TERMINATE};
    unsafe {
        let h = OpenProcess(PROCESS_TERMINATE, 0, pid);
        if !h.is_null() {
            TerminateProcess(h, 1);
            CloseHandle(h);
        }
    }
}

#[cfg(not(windows))]
fn kill(_pid: u32) {}

/// The judge's command: the core's python in its folder, the keys only when it may send a request (`why` empty).
pub fn command(python: &Path, core: &Path, data: &Path, a: &[String], key: Option<&str>, send: bool, call_tag: &str) -> Command {
    let mut c = Command::new(python);
    c.args(a).current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY");
    if send {
        crate::tips::ai_env(&mut c, key);
        c.env("LT_AI_JOB", "after").env("LT_AI_AUTO", "0").env("LT_LOCAL_FALLBACK", "0").env("LT_GEMINI_FALLBACK", "0");
        let route = crate::tips::ai_route(key);
        c.env("LT_AI_CHAIN", format!("[\"{route}\"]"));
    }
    c.env("LT_AI_STAGE", "judge").env("LT_CALL", call_tag).env("PYTHONDONTWRITEBYTECODE", "1");
    c
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn p(file: &str) -> Pending {
        Pending { file: file.into(), ended: "2026-12-21T10:00:00Z".into(), facts: vec!["--minutes".into(), "42".into()], stops: 0, why: String::new() }
    }

    #[test]
    fn the_app_rules_come_in_the_macs_order() {
        assert_eq!(app_why(false, false, "", false), "off");
        assert_eq!(app_why(true, false, "api", true), "analytics_off");
        assert_eq!(app_why(true, true, "local", true), "local_route");
        assert_eq!(app_why(true, true, "code", false), "no_route");
        assert_eq!(app_why(true, true, "api", true), "");
        let mut q = p("a.md");
        q.why = "no_route".into();
        assert_eq!(job_why("", &q), "no_route");
        assert_eq!(job_why("off", &q), "off");
        assert_eq!(job_why("", &p("a.md")), "");
        assert!(analytics_on(&json!({})) && !analytics_on(&json!({"usageLog": false})) && share_quality(&Value::Null));
        assert!(!share_quality(&json!({"shareQuality": false})));
    }

    #[test]
    fn the_facts_and_arguments_are_the_judges() {
        assert_eq!(facts(42, &json!({"prepBase": "x", "call_type": "Presentation", "hiring_role": "Designer"})),
                   ["--minutes", "42", "--brief", "chosen", "--call-type", "presentation", "--role", "Designer"]);
        assert_eq!(facts(3, &json!({})), ["--minutes", "3", "--brief", "none", "--call-type", "auto"]);
        assert_eq!(facts(9, &json!({"call_type": "hiring interview"}))[5], "interview");
        let a = args(&p("C:\\calls\\a.app.md"), "", "Me", Path::new("C:\\data\\state"));
        assert_eq!(a[..4], ["-m", "livetips_m0.quality_judge", "--md", "C:\\calls\\a.app.md"]);
        assert_eq!(a[a.len() - 2..], ["--minutes", "42"]);
        assert!(a.windows(2).any(|w| w == ["--state-dir", "C:\\data\\state"]));
    }

    #[test]
    fn one_at_a_time_never_during_a_call_and_a_cut_run_comes_back_once() {
        let mut q = Queue::default();
        q.add(p("a.md"));
        q.add(p("b.md"));
        q.add(p("a.md")); // replaced, now after b
        assert_eq!(q.next(true), None);
        let first = q.next(false).unwrap();
        assert_eq!(first.file, "b.md");
        q.running = Some((first.clone(), 1));
        assert_eq!(q.next(false), None);
        q.cut_by_call = true;
        assert_eq!(q.finished(&first, None), None);
        let again = q.waiting.back().unwrap().clone();
        assert_eq!((again.file.as_str(), again.stops), ("b.md", 1));
        assert_eq!(requeue(&again, Some(REQUEUE_EXIT), false), None); // only once
        assert_eq!(requeue(&p("c.md"), Some(0), false), None);
        assert_eq!(requeue(&p("c.md"), Some(REQUEUE_EXIT), false).map(|x| x.stops), Some(1));
        q.running = Some((p("a.md"), 2));
        q.stop_why = Some("off".into());
        assert_eq!(q.finished(&p("a.md"), Some(1)), Some("off".into()));
    }

    #[test]
    fn leftovers_keep_only_rows_with_a_file_and_an_end() {
        let rows = json!([{"md": "C:\\p\\live\\a.app.md", "ended": "2026-12-20T10:00:00Z", "minutes": 34, "brief": "chosen", "type": "sales"},
                          {"md": "", "ended": "2026-12-20T10:00:00Z"}, {"md": "b.md"}, {"md": "c.md", "ended": "bad"}]);
        let l = leftovers(&rows);
        assert_eq!(l.len(), 1);
        assert_eq!(l[0].facts, ["--minutes", "34", "--brief", "chosen", "--type", "sales"]);
        assert!(leftovers(&json!({"x": 1})).is_empty());
    }

    #[test]
    fn the_night_pass_runs_once_a_night_from_01_05_to_before_06_00() {
        assert_eq!(night_due("2026-12-22T01:04:59", None), None);
        assert_eq!(night_due("2026-12-22T01:05:00", None).as_deref(), Some("2026-12-22"));
        assert_eq!(night_due("2026-12-22T03:40:00", Some("2026-12-21")).as_deref(), Some("2026-12-22")); // woke at 03:40
        assert_eq!(night_due("2026-12-22T03:40:00", Some("2026-12-22")), None); // ran tonight already
        assert_eq!(night_due("2026-12-22T06:00:00", None), None); // slept through: the next night
        assert_eq!(night_due("2026-12-22T00:30:00", None), None);
        assert_eq!(night_due("", None), None);
    }

    #[test]
    fn the_end_time_is_iso_utc() {
        assert_eq!(iso(0), "1970-01-01T00:00:00Z");
        assert_eq!(iso(1_797_847_200), "2026-12-21T10:00:00Z");
        assert_eq!(iso(951_782_400), "2000-02-29T00:00:00Z");
        assert_eq!(now_iso().len(), 20);
    }

    #[test]
    fn the_call_tag_is_the_macs() {
        // CallTag.of(stem: "2026-12-16-2121-weekly.app"), the same six bytes of SHA-256
        use sha2::{Digest, Sha256};
        let want: String = Sha256::digest(b"2026-12-16-2121-weekly.app")[..6].iter().map(|b| format!("{b:02x}")).collect();
        assert_eq!(call_tag("C:\\calls\\2026-12-16-2121-weekly.app.md"), want);
        assert_eq!(call_tag("2026-12-16-2121-weekly.app.named.md"), want);
        assert_eq!(want.len(), 12);
    }

    #[test]
    fn the_keys_go_only_to_a_run_that_may_send() {
        let envs = |c: &Command| c.get_envs().map(|(k, v)| (k.to_string_lossy().into_owned(), v.map(|v| v.to_string_lossy().into_owned()))).collect::<std::collections::HashMap<_, _>>();
        let d = Path::new("C:\\data");
        let skip = command(Path::new("python"), d, d, &[], Some("sk-test"), false, "a");
        assert_eq!(envs(&skip).get("CLAUDE_API"), Some(&None));
        assert_eq!(envs(&skip).get("LT_AI_STAGE"), Some(&Some("judge".into())));
        let send = command(Path::new("python"), d, d, &[], Some("sk-test"), true, "a");
        assert_eq!(envs(&send).get("LT_AI_CHAIN"), Some(&Some("[\"api\"]".into())));
        assert_eq!(envs(&send).get("LT_AI_AUTO"), Some(&Some("0".into())));
    }
}
