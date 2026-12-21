//! W15 (H14, PB-164, PB-264): the stall watch of the Windows shell, as the Mac's StallMeter and ActionTrail. Once a
//! second a probe goes to the main thread (the window's event loop, where the sync commands run); a wait over 250 ms is
//! a stall line in `<data>/logs/app.log`, with the screen shown and the last action that ended just before it:
//!     2026-12-14 14:18:01 +0200 stall: main thread busy 612 ms (screen settings, last action pn_calls_list 598 ms)
//! Once a minute a heartbeat says the watch ran (`watch: alive, longest wait 31 ms (screen home)`), so
//! `tools/stall_report.py` reads the Windows log as it reads the Mac's. The page adds its own long tasks (the webview's
//! main thread, PerformanceObserver) and its screen and actions through `pn_ui_mark`. Never a title or a name: the
//! screen and the action are short ids checked here.

use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, Instant};

pub const BUDGET_MS: u64 = 250;
/// An action counts as the culprit when it ended at most this long before the stall was seen.
const RECENT: Duration = Duration::from_secs(5);
/// Longer actions are background jobs (a preparation, the notes), not work on the main thread.
const LONGEST_ACTION_MS: u64 = 10_000;

#[derive(Default)]
struct Ui {
    screen: String,
    action: Option<(String, u64, Option<Instant>)>,
}

static UI: Mutex<Ui> = Mutex::new(Ui { screen: String::new(), action: None });

/// A screen or action id: letters, digits, dot, dash and underscore, at most 40; anything else is dropped.
pub fn id_ok(s: &str) -> bool {
    !s.is_empty() && s.len() <= 40 && s.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-'))
}

pub fn stall_ms(waited: Duration) -> Option<u64> {
    let ms = waited.as_millis() as u64;
    (ms > BUDGET_MS).then_some(ms)
}

/// StallMeter.line with PB-264's last action.
pub fn line(ms: u64, screen: &str, action: Option<(&str, u64)>) -> String {
    let screen = if screen.is_empty() { "home" } else { screen };
    match action {
        Some((a, d)) => format!("stall: main thread busy {ms} ms (screen {screen}, last action {a} {d} ms)"),
        None => format!("stall: main thread busy {ms} ms (screen {screen})"),
    }
}

pub fn beat(longest_ms: u64, screen: &str) -> String {
    format!("watch: alive, longest wait {longest_ms} ms (screen {})", if screen.is_empty() { "home" } else { screen })
}

/// The page's marks: the screen it shows, an action that ended (its command and how long it took).
pub fn mark(screen: Option<&str>, action: Option<(&str, u64)>) {
    let Ok(mut ui) = UI.lock() else { return };
    if let Some(s) = screen.filter(|s| id_ok(s)) {
        ui.screen = s.to_string();
    }
    if let Some((a, ms)) = action.filter(|(a, ms)| id_ok(a) && *ms <= LONGEST_ACTION_MS) {
        ui.action = Some((a.to_string(), ms, Some(Instant::now())));
    }
}

/// A command shorter than this on the main thread is not worth a mark.
pub const ACTION_MIN_MS: u64 = 100;

/// The mark for a command the shell has just dispatched: its own time on the main thread (a sync command runs there,
/// an async one only starts there). Tauri 2's `__TAURI_INTERNALS__.invoke` is read-only, so the page cannot time its
/// commands; the shell's dispatcher does it instead (`invoke_handler` in lib.rs).
pub fn dispatch_mark(cmd: &str, took: Duration) -> Option<(&str, u64)> {
    let ms = took.as_millis() as u64;
    (cmd != "pn_ui_mark" && id_ok(cmd) && ms >= ACTION_MIN_MS && ms <= LONGEST_ACTION_MS).then_some((cmd, ms))
}

pub fn dispatched(cmd: &str, took: Duration) {
    if let Some(a) = dispatch_mark(cmd, took) {
        mark(None, Some(a));
    }
}

fn now_ui(now: Instant) -> (String, Option<(String, u64)>) {
    let Ok(ui) = UI.lock() else { return (String::new(), None) };
    let action = ui.action.as_ref().filter(|(_, _, at)| at.map(|at| now.saturating_duration_since(at) <= RECENT).unwrap_or(false)).map(|(a, ms, _)| (a.clone(), *ms));
    (ui.screen.clone(), action)
}

/// One stall line now, with the screen and the recent action.
/// PB-164 (SwitchTiming.line): the call page's switch, as the Mac writes it.
pub fn switch_line(ms: u64, cached: bool) -> String {
    format!("call page: switch {ms} ms{}", if cached { " (cached)" } else { "" })
}

pub fn stall_line(ms: u64) -> String {
    let (screen, action) = now_ui(Instant::now());
    line(ms, &screen, action.as_ref().map(|(a, d)| (a.as_str(), *d)))
}

fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = (if y >= 0 { y } else { y - 399 }) / 400;
    let yoe = y - era * 400;
    let doy = (153 * (if m > 2 { m - 3 } else { m + 9 }) + 2) / 5 + d - 1;
    era * 146_097 + yoe * 365 + yoe / 4 - yoe / 100 + doy - 719_468
}

/// "+0200" from a local and a UTC time (minutes since 1970), rounded to the quarter hour.
pub fn offset(local_min: i64, utc_min: i64) -> String {
    let d = ((local_min - utc_min) as f64 / 15.0).round() as i64 * 15;
    format!("{}{:02}{:02}", if d < 0 { '-' } else { '+' }, d.abs() / 60, d.abs() % 60)
}

/// "2026-12-14 14:18:01 +0200", the log's time as the Mac writes it.
#[cfg(windows)]
pub fn stamp() -> String {
    use windows_sys::Win32::Foundation::SYSTEMTIME;
    use windows_sys::Win32::System::SystemInformation::{GetLocalTime, GetSystemTime};
    let (l, u) = unsafe {
        let mut l = std::mem::zeroed::<SYSTEMTIME>();
        let mut u = std::mem::zeroed::<SYSTEMTIME>();
        GetLocalTime(&mut l);
        GetSystemTime(&mut u);
        (l, u)
    };
    let min = |t: &SYSTEMTIME| days_from_civil(t.wYear as i64, t.wMonth as i64, t.wDay as i64) * 1440 + t.wHour as i64 * 60 + t.wMinute as i64;
    format!("{:04}-{:02}-{:02} {:02}:{:02}:{:02} {}", l.wYear, l.wMonth, l.wDay, l.wHour, l.wMinute, l.wSecond, offset(min(&l), min(&u)))
}

#[cfg(not(windows))]
pub fn stamp() -> String {
    "1970-01-01 00:00:00 +0000".into()
}

pub fn write(data: &Path, s: &str) {
    let _ = std::fs::create_dir_all(data.join("logs"));
    let _ = crate::tips::append_line(&data.join("logs").join("app.log"), &format!("{} {s}", stamp()));
}

/// The watch thread: a probe a second through `post` (the main thread's queue), stalls and the heartbeat to app.log.
pub fn watch<F>(data: PathBuf, post: F)
where
    F: Fn(Box<dyn FnOnce() + Send>) -> bool + Send + 'static,
{
    std::thread::spawn(move || {
        let mut longest = 0u64;
        let mut beat_at = Instant::now();
        loop {
            std::thread::sleep(Duration::from_secs(1));
            let (tx, rx) = std::sync::mpsc::channel::<Instant>();
            let posted = Instant::now();
            if !post(Box::new(move || {
                let _ = tx.send(Instant::now());
            })) {
                return; // the app is closing
            }
            let waited = match rx.recv_timeout(Duration::from_secs(30)) {
                Ok(ran) => ran.saturating_duration_since(posted),
                Err(_) => posted.elapsed(),
            };
            let ms = waited.as_millis() as u64;
            longest = longest.max(ms);
            if let Some(ms) = stall_ms(waited) {
                write(&data, &stall_line(ms));
            }
            if beat_at.elapsed() >= Duration::from_secs(60) {
                let (screen, _) = now_ui(Instant::now());
                write(&data, &beat(longest, &screen));
                longest = 0;
                beat_at = Instant::now();
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_switch_line_is_the_one_stall_report_reads() {
        assert_eq!(switch_line(84, false), "call page: switch 84 ms");
        assert_eq!(switch_line(3, true), "call page: switch 3 ms (cached)");
    }

    #[test]
    fn a_stall_names_the_screen_and_the_action_that_ended_just_before_it() {
        assert_eq!(stall_ms(Duration::from_millis(250)), None);
        assert_eq!(stall_ms(Duration::from_millis(612)), Some(612));
        assert_eq!(line(612, "settings", Some(("pn_calls_list", 598))), "stall: main thread busy 612 ms (screen settings, last action pn_calls_list 598 ms)");
        assert_eq!(line(300, "", None), "stall: main thread busy 300 ms (screen home)");
        assert_eq!(beat(31, "callpage"), "watch: alive, longest wait 31 ms (screen callpage)");
        mark(Some("callpage"), Some(("pn_call_page", 420)));
        mark(Some("Weekly sync with Mike"), Some(("pn_prepare", 60_000)));   // a title and a background job are dropped
        assert_eq!(stall_line(700), "stall: main thread busy 700 ms (screen callpage, last action pn_call_page 420 ms)");
        assert!(!id_ok("a b") && !id_ok("") && !id_ok(&"x".repeat(41)) && id_ok("update.live_check"));
    }

    #[test]
    fn a_dispatched_command_is_a_mark_only_when_it_held_the_main_thread() {
        assert_eq!(dispatch_mark("pn_calls_list", Duration::from_millis(598)), Some(("pn_calls_list", 598)));
        assert_eq!(dispatch_mark("pn_call_state", Duration::from_millis(3)), None);         // quick: no mark
        assert_eq!(dispatch_mark("pn_ui_mark", Duration::from_millis(400)), None);          // the marks themselves
        assert_eq!(dispatch_mark("plugin:event|listen x", Duration::from_millis(400)), None); // not an id
        assert_eq!(dispatch_mark("pn_prepare", Duration::from_secs(30)), None);              // not the main thread's work
    }

    #[test]
    fn the_time_reads_as_the_mac_writes_it() {
        assert_eq!(days_from_civil(1970, 1, 1), 0);
        assert_eq!(days_from_civil(2026, 12, 21), 20_808);
        assert_eq!(offset(120, 0), "+0200");
        assert_eq!(offset(0, 330), "-0530");
        assert_eq!(offset(-1, 0), "+0000");
        let s = stamp();
        let re = s.len() == 25 && s.as_bytes()[4] == b'-' && s.as_bytes()[10] == b' ' && (s.as_bytes()[20] == b'+' || s.as_bytes()[20] == b'-');
        assert!(re, "{s}");
    }

    #[test]
    fn the_watch_writes_a_stall_when_the_main_thread_is_late() {
        let d = std::env::temp_dir().join(format!("pn-stall-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        let n = std::sync::Arc::new(std::sync::atomic::AtomicUsize::new(0));
        let n2 = n.clone();
        watch(d.clone(), move |f| {
            let i = n2.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
            if i >= 2 {
                return false;
            }
            std::thread::spawn(move || {
                std::thread::sleep(Duration::from_millis(if i == 0 { 400 } else { 5 }));
                f()
            });
            true
        });
        let log = d.join("logs").join("app.log");
        let t = Instant::now();
        while n.load(std::sync::atomic::Ordering::SeqCst) < 3 && t.elapsed() < Duration::from_secs(10) {
            std::thread::sleep(Duration::from_millis(50));
        }
        let text = std::fs::read_to_string(&log).unwrap_or_default();
        assert_eq!(text.lines().filter(|l| l.contains("stall: main thread busy")).count(), 1, "{text}");
    }
}
