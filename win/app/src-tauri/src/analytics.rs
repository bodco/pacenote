//! W15 (parity G7): product analytics and telemetry through the core's `livetips_m0.analytics` (the Mac's
//! AnalyticsTracker and Analytics rules, the same catalog `rules/analytics.yaml`). Help improve Pacenote is the
//! Mac's switch (`shareUsage` and `usageLog` in settings.json, on by default, D15); with it off nothing is queued or
//! sent. Only event names and numbers go, never the words of a call. The saved session goes to the core over stdin
//! for `flush` only, and the turned-over session it answers is saved again (`account::outcome`).
use serde_json::{json, Value};
use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};

use crate::account;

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
pub fn flush_request(session: Option<&str>) -> Value {
    match session.and_then(|s| serde_json::from_str::<Value>(s).ok()).filter(|v| v.is_object()) {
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
/// tips shown, the asks, whether it was recorded) in the call's files.
pub fn ended(minutes: u64) -> Value {
    json!({ "minutes": minutes, "rated": 0 })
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

/// Runs one step of the core. `flush` carries the saved session and applies the one the core answers.
pub fn run(python: &Path, core: &Path, data: &Path, line: &crate::line::Line, version: &str, lang: &str, args: &[String]) -> Result<Value, String> {
    let target = account::session_target(&line.credential_target);
    #[cfg(windows)]
    let saved = crate::secret::get(&target).ok().flatten();
    #[cfg(not(windows))]
    let saved: Option<String> = None;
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
    let mut child = command(python, core, data, &all, version, lang, &line.line, signed_in).spawn().map_err(|e| format!("analytics: {e}"))?;
    let _ = crate::job::adopt(&child);
    if let Some(mut i) = child.stdin.take() {
        let open = !(crate::hello::lock_on(&line.credential_target) && !crate::hello::unlocked());
        let req = if flush && open { flush_request(saved.as_deref()) } else { json!({}) };
        let _ = i.write_all(req.to_string().as_bytes());
    }
    let out = child.wait_with_output().map_err(|e| format!("analytics: {e}"))?;
    let answer: Value = serde_json::from_slice(&out.stdout).map_err(|_| {
        let err = String::from_utf8_lossy(&out.stderr);
        format!("analytics: the core did not answer ({})", err.lines().last().unwrap_or("no output"))
    })?;
    if !flush {
        return Ok(answer);
    }
    let (keep, page_answer) = account::outcome(answer);
    #[cfg(windows)]
    match keep {
        account::Keep::Save(s) => crate::secret::set(&target, &line.product_name, &s)?,
        account::Keep::Forget => crate::secret::delete(&target)?,
        account::Keep::Leave => {}
    }
    #[cfg(not(windows))]
    let _ = keep;
    Ok(page_answer)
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
        assert_eq!(flush_request(Some(r#"{"refresh_token":"pnr_1"}"#))["session"]["refresh_token"], "pnr_1");
        assert_eq!(flush_request(Some("not json")), json!({}));
        assert_eq!(flush_request(None), json!({}));
        let c = command(Path::new("py"), Path::new("C:/core"), Path::new("C:/data"), &["launch".into()], "0.1.0", "uk", "dev", true);
        let args: Vec<String> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(args, ["-m", "livetips_m0.analytics", "launch", "--app-version", "0.1.0", "--ui-lang", "uk", "--line", "dev", "--signed-in"]);
        assert_eq!(ended(42), json!({"minutes": 42, "rated": 0}));
    }
}
