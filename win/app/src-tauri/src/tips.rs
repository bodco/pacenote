//! The tips panel and the tips engine of a call (W4 step 6), the Windows counterpart of Prompter.swift and
//! CallEngine.startSidecar on the Mac. The page is the Mac's own (app/Resources/tips, copied into the shell's assets);
//! the shell feeds it the same calls the Mac app makes (addItems, addTranscript, setStatus) from the call's files, and
//! takes its messages through the same `webkit.messageHandlers.liveTips.postMessage` name (BRIDGE below).

use serde_json::{json, Value};
use std::fs;
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::process::Command;

/// The page's postMessage, as WKWebView gives it on the Mac, over to the shell's `pn_tips_action` command.
pub const BRIDGE: &str = r#"(function () {
  var send = function (m) { try { window.__TAURI_INTERNALS__.invoke('pn_tips_action', { msg: m }); } catch (e) {} };
  window.webkit = window.webkit || {};
  window.webkit.messageHandlers = window.webkit.messageHandlers || {};
  window.webkit.messageHandlers.liveTips = { postMessage: send };
})();"#;

/// The page's remembered settings before its own script runs (`window.LT_PREFS`, as Prompter.swift sets them): the
/// interface language and the person's Windows shortcuts, so the page names Ctrl+Alt+H (or the combination chosen in
/// Settings) and not the Mac's Control-Option-H.
pub fn prefs_script(ui_lang: &str, keys: &crate::hotkeys::Keys, card: bool, look: &Look) -> String {
    let mut prefs = json!({"ui_lang": if ui_lang == "uk" { "uk" } else { "en" }, "keys": keys.display_json(), "ui_style": look.style});
    if card {
        prefs["view"] = json!("card"); // B11: the page starts as the compact card (tips.js: body.card)
    }
    format!("window.LT_PREFS = {prefs};{}", look_on_load(look))
}

/// W15 (H13): Settings > General > Appearance, the Mac's appearanceStyle (the style) and appearance (the mode).
#[derive(Debug, Clone, PartialEq)]
pub struct Look {
    pub style: &'static str,
    /// "auto" (as Windows), "light" or "dark": tips.js setTheme.
    pub theme: &'static str,
}

/// The look in `<data>/settings.json`; an unknown style is the line's default (Broadsheet, app/variants/pacenote.json).
pub fn look_of(st: &Value) -> Look {
    let style = match st.get("appearanceStyle").and_then(|v| v.as_str()) {
        Some("roadbook") => "roadbook",
        Some("volya") => "volya",
        Some("classic") => "classic",
        _ => "broadsheet",
    };
    let theme = match st.get("appearance").and_then(|v| v.as_str()) {
        Some("light") => "light",
        Some("dark") => "dark",
        _ => "auto",
    };
    Look { style, theme }
}

/// The page's own calls for a look (tips.js setStyle, setTheme), for a window already open.
pub fn look_js(look: &Look) -> String {
    format!("window.LiveTips && LiveTips.setStyle && (LiveTips.setStyle('{}'), LiveTips.setTheme('{}'))", look.style, look.theme)
}

fn look_on_load(look: &Look) -> String {
    if look.theme == "auto" {
        return String::new(); // the page starts on 'auto'
    }
    format!("document.addEventListener('DOMContentLoaded',function(){{{}}});", look_js(look))
}

/// W15 (B11): Settings > Calls > Live tips during a call, the Mac's tipsWindowMode ("window" or "card"; unknown is
/// "window").
pub fn card_mode(st: &Value) -> bool {
    st.get("tipsWindowMode").and_then(|v| v.as_str()) == Some("card")
}

/// TipCardPlacement on Windows: the card is 480 wide, centred at the top of the primary screen's work area (where
/// the camera usually is), 6 px down; its height follows the page, 96 px at least and at most 60 % of the work area.
pub const CARD_WIDTH: f64 = 480.0;
pub fn card_height(css: f64, work_height: f64) -> f64 {
    let cap = (work_height * 0.6).floor().max(96.0);
    css.ceil().clamp(96.0, cap)
}
pub fn card_spot(work: &tauri::PhysicalRect<i32, u32>, scale: f64) -> (f64, f64) {
    let s = if scale > 0.0 { scale } else { 1.0 };
    let (left, top, w) = (work.position.x as f64 / s, work.position.y as f64 / s, work.size.width as f64 / s);
    let width = CARD_WIDTH.min(w - 12.0);
    (((left + w / 2.0 - width / 2.0).round()).max(left + 6.0), top + 6.0)
}

/// Where the panel opens: the top right corner of the screen's work area (above the taskbar), 16 px in, in logical
/// pixels, as the Mac panel sits at the screen's right edge. It never covers the main window's top left corner.
pub fn panel_spot(work: &tauri::PhysicalRect<i32, u32>, scale: f64, width: f64) -> (f64, f64) {
    let s = if scale > 0.0 { scale } else { 1.0 };
    let right = (work.position.x as f64 + work.size.width as f64) / s;
    let top = work.position.y as f64 / s;
    ((right - width - 16.0).max(work.position.x as f64 / s), top + 16.0)
}

/// Explorer's argument that opens a file's folder with the file selected: `/select,"<path>"`.
pub fn select_arg(p: &Path) -> String {
    format!("/select,\"{}\"", p.display())
}

/// New whole lines of a growing file. A file that got shorter was replaced (the end-of-call rewrite): read anew.
#[derive(Debug, Default)]
pub struct Tail {
    pub path: PathBuf,
    off: u64,
    part: Vec<u8>,
    pub replaced: bool,
}

impl Tail {
    pub fn new(path: impl Into<PathBuf>) -> Self {
        Tail { path: path.into(), ..Default::default() }
    }
    pub fn lines(&mut self) -> Vec<String> {
        self.replaced = false;
        let Ok(mut f) = fs::File::open(&self.path) else { return vec![] };
        let len = f.metadata().map(|m| m.len()).unwrap_or(0);
        if len < self.off {
            self.off = 0;
            self.part.clear();
            self.replaced = true;
        }
        if len == self.off || f.seek(SeekFrom::Start(self.off)).is_err() {
            return vec![];
        }
        let mut buf = vec![];
        if f.read_to_end(&mut buf).is_err() {
            return vec![];
        }
        self.off += buf.len() as u64;
        self.part.extend_from_slice(&buf);
        let mut out = vec![];
        while let Some(i) = self.part.iter().position(|b| *b == b'\n') {
            let line: Vec<u8> = self.part.drain(..=i).collect();
            let s = String::from_utf8_lossy(&line).trim_end_matches(['\r', '\n']).to_string();
            out.push(s);
        }
        out
    }
}

/// Lines that are JSON objects (the tips stream), as they are: they go to the page as JSON.
pub fn json_objects(lines: Vec<String>) -> Vec<String> {
    lines.into_iter().filter(|l| serde_json::from_str::<Value>(l).map(|v| v.is_object()).unwrap_or(false)).collect()
}

/// sidecar-config.json for `python -m livetips_m0.live`, the Mac app's defaults (Settings.swift, CallEngine.startSidecar)
/// for what Windows has today: the Claude key, no projects, no Local AI, no call agent.
pub fn sidecar_config(req: &Value, core_cfg: &Value, data: &Path, tips_lang: &str) -> Value {
    let mut c = sidecar_base(req, core_cfg, data, tips_lang);
    // CallEngine.swift: the call's type and audience from the request (PB-250: call_kind, "auto" or a kept type)
    for k in ["call_type", "audience", "hiring_role", "call_kind"] {
        if let Some(v) = req.get(k).and_then(|v| v.as_str()).filter(|v| !v.is_empty()) {
            c[k] = json!(v);
        }
    }
    c
}

fn sidecar_base(req: &Value, core_cfg: &Value, data: &Path, tips_lang: &str) -> Value {
    let langs = req.get("langs").cloned().filter(|v| v.as_array().is_some_and(|a| !a.is_empty())).unwrap_or(json!(["en"]));
    let ledger = data.join("state").join("spend-ledger.jsonl");
    let mut c = json!({
        "variant": "app", "provider": "anthropic", "api_key_env": "CLAUDE_API",
        "models": {"classify": "claude-haiku-5-5", "tip": "claude-haiku-5-5"}, "cache_ttl": "1h", "direct_route": true,
        "periodic_classify_s": 20, "max_parallel_calls": 4, "max_tokens": {"classify": 60, "tip": 900},
        "request_extra": {"classify": {"thinking": {"type": "disabled"}}, "tip": {"thinking": {"type": "between_tools"}}},
        "me_label": core_cfg.get("me_label").cloned().unwrap_or(json!("Me")),
        "them_label": core_cfg.get("them_label").cloned().unwrap_or(json!("Other")),
        "name_aliases": [], "langs": langs, "tips_lang": tips_lang,
        "budget": {"ledger": ledger.display().to_string(), "call_soft_usd": 2.0, "call_hard_usd": 5.0, "monthly_hard_usd": 100.0},
        "call_context": "", "situation": true, "proactive": false, "tip_frequency": "normal",
        "project_dir": req.get("project_dir").cloned().unwrap_or(Value::Null),
        "project_root": req.get("project_dir").cloned().unwrap_or(json!("")),
        "ai": {"routes": {"prep": "api", "tips": "api", "after": "api"}, "auto": false,
               "state": data.join("state").join("ai-state.json").display().to_string()},
        "agent": {"enabled": false}, "hedge": {"enabled": true}, "deep_lookup": false, "local_ai": false,
    });
    // W14 (B17, B18): the meeting concept of the call and Sales mode, as CallEngine.startSidecar passes them
    for k in ["call_type", "audience", "hiring_role", "call_kind"] {
        if let Some(v) = req.get(k).and_then(|v| v.as_str()).filter(|v| !v.is_empty()) {
            c[k] = json!(v);
        }
    }
    if let Some(s) = req.get("sales").filter(|s| s.get("enabled").and_then(|v| v.as_bool()) == Some(true)) {
        c["sales"] = s.clone();
    }
    c
}

/// The tips language of the call (CallEngine.tipsLang): the person's language when it is uk or en, else the window's.
pub fn tips_lang(req: &Value, ui: &str) -> String {
    match req.get("me_lang").and_then(|v| v.as_str()) {
        Some(l @ ("uk" | "en")) => l.to_string(),
        _ => if ui == "uk" { "uk".into() } else { "en".into() },
    }
}

pub struct EngineFiles<'a> {
    pub config: &'a Path,
    pub md: &'a Path,
    pub status: &'a Path,
    pub tips_out: &'a Path,
    pub inbox: &'a Path,
    pub out: &'a Path,
    pub state: &'a Path,
}

/// `python -m livetips_m0.live ...` from <core>/spikes/m0, the key in the child's environment only.
pub fn engine(python: &Path, core: &Path, data: &Path, f: &EngineFiles, key: Option<&str>) -> Result<Command, String> {
    let dir = core.join("spikes").join("m0");
    let log = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(data.join("logs").join("tips-engine.log"))
        .map_err(|e| format!("tips-engine.log: {e}"))?;
    let log2 = log.try_clone().map_err(|e| e.to_string())?;
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.live", "--config"]).arg(f.config).arg("--md").arg(f.md).arg("--from-start")
        .arg("--out").arg(f.out).arg("--status").arg(f.status).args(["--idle-min", "0"])
        .arg("--state-dir").arg(f.state).arg("--tips-out").arg(f.tips_out).arg("--inbox").arg(f.inbox)
        .current_dir(&dir);
    crate::sidecar::core_env(&mut c, data);
    c.env("LT_AI_JOB", "tips").env("LT_AI_AUTO", "0");
    ai_env(&mut c, key);
    c.env_remove("ANTHROPIC_API_KEY")
        .env("LT_AI_STAGE", "live")
        .env("LT_AI_STATE", f.state.join("ai-state.json"))
        .env("PYTHONDONTWRITEBYTECODE", "1");
    c.stdout(log).stderr(log2);
    Ok(c)
}

/// W12: the way to Claude (routing.py routes). With the line's key: the API. Without one: Claude Code (`claude -p`) on
/// the person's own Claude account, as the Mac does, so a call needs no key of its own; the core finds the CLI on PATH.
pub fn ai_route(key: Option<&str>) -> &'static str {
    if key.is_some_and(|k| !k.is_empty()) {
        "api"
    } else {
        "code"
    }
}

pub fn ai_env(c: &mut Command, key: Option<&str>) {
    let route = ai_route(key);
    c.env("LT_AI_ROUTE", route);
    match key.filter(|_| route == "api") {
        Some(k) => c.env("CLAUDE_API", k),
        None => c.env_remove("CLAUDE_API"),
    };
    // B2, B3: Settings > AI, as the core planned it (ai.rs): the job's route, the switch, the chain, the models, the
    // OpenAI and Gemini keys. The job is the LT_AI_JOB the caller set first (after the call when none).
    let Some(plan) = crate::ai::env_of(c, "LT_SUPPORT_DIR").and_then(|d| crate::ai::read_plan(std::path::Path::new(&d))) else { return };
    let job = crate::ai::env_of(c, "LT_AI_JOB").unwrap_or_else(|| "after".into());
    let keys = crate::ai::provider_keys(&crate::line::current().credential_target);
    crate::ai::apply(c, key, &job, &plan, &keys);
}

/// Where Claude Code is on this computer (claude.exe, or the npm shim claude.cmd, on PATH), for Settings.
pub fn find_claude_cli(path: Option<std::ffi::OsString>) -> Option<std::path::PathBuf> {
    let path = path?;
    std::env::split_paths(&path).find_map(|d| ["claude.exe", "claude.cmd"].iter().map(|n| d.join(n)).find(|p| p.is_file()))
}

/// The call's notes after the call (CallEngine.writeCallNotes): `python -m livetips_m0.callnotes` on Sonnet, the key
/// in the child's environment only, output to logs/notes.log.
pub fn notes(python: &Path, core: &Path, data: &Path, md: &Path, key: Option<&str>) -> Result<Command, String> {
    let log = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(data.join("logs").join("notes.log"))
        .map_err(|e| format!("notes.log: {e}"))?;
    let log2 = log.try_clone().map_err(|e| e.to_string())?;
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.callnotes", "--md"]).arg(md).args(["--model", "claude-sonnet-5-5", "--lang", "auto", "--aliases", ""])
        .current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env("LT_AI_JOB", "after").env("LT_AI_AUTO", "0");
    ai_env(&mut c, key);
    c.env_remove("ANTHROPIC_API_KEY")
        .env("LT_AI_STAGE", "after_notes")
        .env("LT_AI_STATE", data.join("state").join("ai-state.json"))
        .env("PYTHONDONTWRITEBYTECODE", "1");
    c.stdout(log).stderr(log2);
    Ok(c)
}

/// The call's local numbers after the call (CallEngine.runQuality on the Mac): `python -m livetips_m0.quality --write`,
/// <stem>.quality.json next to the call. Files in, numbers out: no key and nothing sent. `said` (W15, B16): the
/// built-in bge-m3 server answers on 127.0.0.1, so the core checks which tips the person said (the Mac's --said).
/// Errors go to logs/quality.log, the JSON is on stdout.
pub fn quality(python: &Path, core: &Path, data: &Path, md: &Path, me_label: &str, version: &str, said: bool) -> Result<Command, String> {
    let log = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(data.join("logs").join("quality.log"))
        .map_err(|e| format!("quality.log: {e}"))?;
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.quality", "--md"]).arg(md).args(["--write", "--me-label", me_label]);
    if said {
        c.arg("--said");
    }
    if !version.is_empty() {
        c.args(["--app-version", version]);
    }
    c.current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY").env("PYTHONDONTWRITEBYTECODE", "1");
    c.stdout(std::process::Stdio::piped()).stderr(log);
    Ok(c)
}

/// The few numbers the "call ended" view shows, from quality's JSON (the rest stays in <stem>.quality.json).
#[derive(Debug, Default, Clone, PartialEq, serde::Serialize)]
pub struct Quality {
    pub minutes: i64,
    pub lines: i64,
    pub tips: i64,
    pub help_now: i64,
}

pub fn quality_summary(out: &str) -> Option<Quality> {
    let v: Value = out.lines().rev().find_map(|l| serde_json::from_str(l).ok())?;
    let n = |sec: &str, k: &str| v.get(sec).and_then(|x| x.get(k)).and_then(|x| x.as_i64()).unwrap_or(0);
    v.get("call")?;
    Some(Quality { minutes: n("call", "minutes"), lines: n("call", "lines"), tips: n("local", "tips_shown"), help_now: n("local", "help_now") })
}

/// The notes file of a transcript: <stem>.notes.md next to it or in the call folder's work folder (call_layout).
pub fn find_notes(md: &Path) -> Option<PathBuf> {
    let name = md.file_name()?.to_string_lossy().into_owned();
    let stem = name.strip_suffix(".md").unwrap_or(&name).to_string();
    let want = format!("{stem}.notes.md");
    let dir = md.parent()?;
    [dir.join(&want), dir.join(".work").join(&want)].into_iter().find(|p| p.exists())
}

/// What a message of the page asks the shell to do. Slice 1 acts on the call itself and the tip actions; the rest is
/// logged.
#[derive(Debug, PartialEq)]
pub enum Action {
    EndCall,
    /// W15 (A15): Start in standby (the page's `start`): control/go.
    Go,
    Mute(bool),
    /// A line for the engine's inbox: HELP NOW ("sos") or a typed question.
    Ask(String),
    /// A window setting for the recorder and the engine (pause, languages, who is who), as the Mac writes it.
    Setting(String, Value),
    /// "Correct context": the correction goes to the engine at once. Windows has no live prep yet, so the old agenda
    /// comes back right after it (the Mac writes context_restore_agenda when its new prep cannot start).
    Correct(String),
    Ready,
    /// W15: learning and register actions, answered by the core's `livetips_m0.window_actions` (winact.rs).
    Core(Value),
    /// W15 (B23): a question in its own thread, one inbox line (winact::thread_line).
    Thread(Value),
    /// W15 (B23): a source of an answer, opened only inside the project folder or on the web (winact::resolve_source).
    OpenSource(String),
    /// W15: the main window, on a screen: "home", "settings" or "call" (the call page of this call).
    Main(String),
    /// W15: the state line's Check: the Windows sound settings.
    SoundSettings,
    /// W15 (D16): a notice's action or Close (id, "act" | "close").
    Notice(String, String),
    /// W15 (D16): a button of the open question (id, button).
    AskAnswer(String, String),
    /// W14: the Rec menu of the page (A18-A20): start, pause, resume, stop, source, settings.
    Rec(Value),
    /// W14: the slide cards are shown or hidden (B18): the slide pictures go to the page.
    Presenting(bool),
    /// W14: the PowerPoint follow is turned off for this call (B19).
    StopFollow,
    /// W14: Attach presentation during the call (B18).
    AttachDeck,
    Log(String),
    /// D10: the answer to the meeting-end question, "keep" or "stop" (the recorder reads control/meetend)
    MeetEnd(String),
    /// B11: the compact card's content height (CSS px)
    CardSize(f64),
    /// B11: the card's Expand
    Expand,
    Ignore,
}

pub fn action(m: &Value) -> Action {
    let a = m.get("action").and_then(|v| v.as_str()).unwrap_or("");
    let item = m.get("item").and_then(|v| v.as_str()).unwrap_or("");
    match a {
        "menu" if item == "end-call" => Action::EndCall,
        "mute" => Action::Mute(m.get("on").and_then(|v| v.as_bool()).unwrap_or(false)),
        "help" => Action::Ask("sos".into()),
        "ask" => match m.get("text").and_then(|v| v.as_str()).map(str::trim) {
            Some(t) if !t.is_empty() => Action::Ask(t.chars().take(2000).collect()),
            _ => Action::Ignore,
        },
        "setting" => match (m.get("key").and_then(|v| v.as_str()), m.get("value")) {
            (Some(k), v) if !k.is_empty() && k.len() <= 40 && v.is_none_or(|v| !v.is_object() && !v.is_array()) => {
                Action::Setting(k.to_string(), v.cloned().unwrap_or(Value::Null))
            }
            _ => Action::Ignore,
        },
        // Prompter.swift handleAction: "shorter" is a typed ask the engine answers as usual (the card says "Shorter").
        "shorter" => match m.get("say").and_then(|v| v.as_str()) {
            Some(say) if !say.is_empty() => Action::Ask(format!("shorter: one sentence I can say now, same facts: {say}").chars().take(2000).collect()),
            _ => Action::Ignore,
        },
        // "said" and "rate" go to the core (winact.rs): the same tip_feedback plus the learning record (EditLog)
        "correct-context" => match m.get("text").and_then(|v| v.as_str()) {
            Some(t) if !t.trim().is_empty() => Action::Correct(t.to_string()),
            _ => Action::Ignore,
        },
        "ready" => Action::Ready,
        "start" => Action::Go,
        a if crate::winact::is_core(a, item) => Action::Core(m.clone()),
        "thread" => Action::Thread(m.clone()),
        "open-source" => Action::OpenSource(m.get("ref").and_then(|v| v.as_str()).unwrap_or("").to_string()),
        "menu" if item == "home" => Action::Main("home".into()),
        "menu" if item == "settings" => Action::Main("settings".into()),
        "after" => Action::Main("call".into()),
        "sys" if item == "check" => Action::SoundSettings,
        "notice" => Action::Notice(m.get("id").and_then(|v| v.as_str()).unwrap_or("").into(), if item == "act" { "act".into() } else { "close".into() }),
        "ask-answer" => Action::AskAnswer(m.get("id").and_then(|v| v.as_str()).unwrap_or("").into(), m.get("b").and_then(|v| v.as_str()).unwrap_or("").into()),
        "meetend" if item == "keep" || item == "stop" => Action::MeetEnd(item.to_string()),
        "rec" => Action::Rec(m.clone()),
        "presenting" => Action::Presenting(m.get("on").and_then(|v| v.as_bool()).unwrap_or(false)),
        "stop-follow" => Action::StopFollow,
        "attach-deck" => Action::AttachDeck,
        // B11: the card's content height and its Expand (the full tips window for the rest of the call)
        "size" => match m.get("h").and_then(|v| v.as_f64()) {
            Some(h) if h > 0.0 => Action::CardSize(h),
            _ => Action::Ignore,
        },
        "expand" => Action::Expand,
        "usage" | "pref" => Action::Ignore,
        "jserror" => Action::Log(format!(
            "page error in {}: {}",
            m.get("where").and_then(|v| v.as_str()).unwrap_or("?"),
            m.get("msg").and_then(|v| v.as_str()).unwrap_or("")
        )),
        other => Action::Log(format!("not on Windows yet: {other} {item}").trim_end().to_string()),
    }
}

/// The two inbox lines of a context correction: {"kind": "context_correction", "text", "t"}, then
/// {"kind": "context_restore_agenda", "t"} (no live prep on Windows, see Action::Correct).
pub fn correction_lines(t: &str, text: &str) -> [String; 2] {
    [json!({"kind": "context_correction", "text": text, "t": t}).to_string(), json!({"kind": "context_restore_agenda", "t": t}).to_string()]
}

pub fn hms() -> String {
    let t = unsafe {
        let mut st = std::mem::zeroed::<windows_sys::Win32::Foundation::SYSTEMTIME>();
        windows_sys::Win32::System::SystemInformation::GetLocalTime(&mut st);
        st
    };
    format!("{:02}:{:02}:{:02}", t.wHour, t.wMinute, t.wSecond)
}

/// One inbox line, as the Mac window writes it: {"t": "HH:MM:SS", "text": ...}.
pub fn inbox_line(t: &str, text: &str) -> String {
    json!({"t": t, "text": text}).to_string()
}

/// One setting line of the inbox, as Prompter.swift writes it: {"t", "kind": "setting", "key", "value"}.
pub fn setting_line(t: &str, key: &str, value: &Value) -> String {
    json!({"t": t, "kind": "setting", "key": key, "value": value}).to_string()
}

pub fn append_line(path: &Path, line: &str) -> Result<(), String> {
    use std::io::Write;
    let mut f = fs::OpenOptions::new().create(true).append(true).open(path).map_err(|e| format!("{}: {e}", path.display()))?;
    writeln!(f, "{line}").map_err(|e| e.to_string())
}

/// control/mic_muted: the recorder checks it twice a second and leaves the microphone out while it exists.
pub fn set_muted(data: &Path, on: bool) -> Result<(), String> {
    let p = data.join("control").join("mic_muted");
    if on {
        fs::write(&p, b"").map_err(|e| e.to_string())
    } else {
        match fs::remove_file(&p) {
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => Err(e.to_string()),
            _ => Ok(()),
        }
    }
}

pub fn log_window(data: &Path, s: &str) {
    let _ = append_line(&data.join("logs").join("window.log"), &format!("{} {s}", hms()));
}

#[cfg(test)]
mod tests {
    use super::*;

    fn envs(c: &Command) -> std::collections::HashMap<String, Option<String>> {
        c.get_envs().map(|(k, v)| (k.to_string_lossy().into_owned(), v.map(|v| v.to_string_lossy().into_owned()))).collect()
    }

    #[test]
    fn without_a_key_the_ai_goes_through_claude_code_and_no_key_is_set() {
        let d = tmp("route");
        fs::create_dir_all(d.join("logs")).unwrap();
        let md = d.join("c.md");
        let c = notes(Path::new("python"), &d, &d, &md, None).unwrap();
        let e = envs(&c);
        assert_eq!(e["LT_AI_ROUTE"].as_deref(), Some("code"));
        assert_eq!(e["CLAUDE_API"], None, "CLAUDE_API is removed, never inherited");
        let c = notes(Path::new("python"), &d, &d, &md, Some("sk-ant-test")).unwrap();
        let e = envs(&c);
        assert_eq!(e["LT_AI_ROUTE"].as_deref(), Some("api"));
        assert_eq!(e["CLAUDE_API"].as_deref(), Some("sk-ant-test"));
        assert_eq!(ai_route(Some("")), "code");
    }

    #[test]
    fn claude_code_is_found_on_path_as_exe_or_npm_shim() {
        let d = tmp("cli");
        assert_eq!(find_claude_cli(Some(d.clone().into_os_string())), None);
        fs::write(d.join("claude.cmd"), "@echo off").unwrap();
        assert_eq!(find_claude_cli(Some(d.clone().into_os_string())), Some(d.join("claude.cmd")));
        assert_eq!(find_claude_cli(None), None);
    }

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pn-tips-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn the_tail_gives_whole_lines_once_and_sees_a_replaced_file() {
        let d = tmp("tail");
        let p = d.join("t.md");
        let mut t = Tail::new(&p);
        assert!(t.lines().is_empty(), "no file yet");
        fs::write(&p, "a\r\nb\nhal").unwrap();
        assert_eq!(t.lines(), ["a", "b"]);
        assert!(t.lines().is_empty());
        use std::io::Write;
        fs::OpenOptions::new().append(true).open(&p).unwrap().write_all("f ✓\n".as_bytes()).unwrap();
        assert_eq!(t.lines(), ["half ✓"]);
        fs::write(&p, "new\n").unwrap();
        assert_eq!(t.lines(), ["new"]);
        assert!(t.replaced);
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn only_json_objects_go_to_the_page() {
        let l = vec![r#"{"kind":"answer"}"#.to_string(), "not json".into(), "[1]".into(), r#"{"t":"1"}"#.into()];
        assert_eq!(json_objects(l), [r#"{"kind":"answer"}"#, r#"{"t":"1"}"#]);
    }

    #[test]
    fn the_engine_config_is_the_mac_apps_with_windows_values() {
        let req = json!({"langs": ["en", "uk"], "me_lang": "en", "project_dir": "C:/calls"});
        let c = sidecar_config(&req, &json!({"me_label": "Я"}), Path::new("C:/data"), "en");
        assert_eq!(c["api_key_env"], "CLAUDE_API");
        assert_eq!(c["langs"], json!(["en", "uk"]));
        assert_eq!((c["me_label"].as_str(), c["them_label"].as_str()), (Some("Я"), Some("Other")));
        assert_eq!(c["models"]["tip"], "claude-haiku-5-5");
        assert!(c["budget"]["ledger"].as_str().unwrap().ends_with("spend-ledger.jsonl"));
        assert!(!c.to_string().contains("sk-"), "no key in the file");
        assert_eq!(sidecar_config(&json!({}), &json!({}), Path::new("C:/d"), "en")["langs"], json!(["en"]));
        assert!(c.get("sales").is_none() && c.get("call_type").is_none());
        let s = sidecar_config(&json!({"call_type": "presentation", "sales": {"enabled": true, "method": "bant", "planned_min": 30}}), &json!({}), Path::new("C:/d"), "en");
        assert_eq!(s["call_type"], "presentation");
        assert_eq!(s["sales"]["method"], "bant");
        assert!(sidecar_config(&json!({"sales": {"enabled": false}}), &json!({}), Path::new("C:/d"), "en").get("sales").is_none());
        assert_eq!(tips_lang(&json!({"me_lang": "uk"}), "en"), "uk");
        assert_eq!(tips_lang(&json!({"me_lang": "de"}), "uk"), "uk");
        // PB-250: the call's type reaches the engine (call_mode.resolve), an empty one does not
        let k = sidecar_config(&json!({"call_kind": "pm_standup", "audience": ""}), &json!({}), Path::new("C:/d"), "en");
        assert_eq!((k["call_kind"].as_str(), k.get("audience")), (Some("pm_standup"), None));
    }

    #[test]
    fn the_page_messages_map_to_shell_actions() {
        assert_eq!(action(&json!({"action": "menu", "item": "end-call"})), Action::EndCall);
        assert_eq!(action(&json!({"action": "mute", "on": true})), Action::Mute(true));
        assert_eq!(action(&json!({"action": "help"})), Action::Ask("sos".into()));
        assert_eq!(
            action(&json!({"action": "setting", "key": "tips_paused", "value": "on"})),
            Action::Setting("tips_paused".into(), json!("on"))
        );
        assert_eq!(action(&json!({"action": "setting", "key": "x", "value": {"a": 1}})), Action::Ignore);
        assert_eq!(action(&json!({"action": "setting", "value": "on"})), Action::Ignore);
        assert_eq!(
            setting_line("10:31:40", "tips_paused", &json!("on")),
            "{\"key\":\"tips_paused\",\"kind\":\"setting\",\"t\":\"10:31:40\",\"value\":\"on\"}"
        );
        assert_eq!(action(&json!({"action": "ask", "text": "  What did we agree on pricing? "})), Action::Ask("What did we agree on pricing?".into()));
        assert_eq!(action(&json!({"action": "ask", "text": " "})), Action::Ignore);
        assert_eq!(action(&json!({"action": "ready"})), Action::Ready);
        assert_eq!(action(&json!({"action": "start"})), Action::Go, "A15: Start in standby is control/go");
        assert_eq!(action(&json!({"action": "meetend", "item": "keep"})), Action::MeetEnd("keep".into()));
        assert_eq!(action(&json!({"action": "meetend", "item": "stop"})), Action::MeetEnd("stop".into()));
        assert!(matches!(action(&json!({"action": "meetend", "item": "x"})), Action::Log(_)));
        assert_eq!(action(&json!({"action": "rec", "a": "pause"})), Action::Rec(json!({"action": "rec", "a": "pause"})));
        assert_eq!(action(&json!({"action": "presenting", "on": true})), Action::Presenting(true));
        assert_eq!(action(&json!({"action": "stop-follow"})), Action::StopFollow);
        assert_eq!(action(&json!({"action": "attach-deck"})), Action::AttachDeck);
        assert_eq!(action(&json!({"action": "usage", "e": "x"})), Action::Ignore);
        assert!(matches!(action(&json!({"action": "rate", "verdict": "used", "key": "k"})), Action::Core(_)));
        assert!(matches!(action(&json!({"action": "menu", "item": "clear-speakers"})), Action::Core(_)));
        assert!(matches!(action(&json!({"action": "thread", "id": "q", "text": "x"})), Action::Thread(_)));
        assert_eq!(action(&json!({"action": "open-source", "ref": "a.md"})), Action::OpenSource("a.md".into()));
        assert_eq!(action(&json!({"action": "menu", "item": "home"})), Action::Main("home".into()));
        assert_eq!(action(&json!({"action": "after", "item": "callpage"})), Action::Main("call".into()));
        assert_eq!(action(&json!({"action": "sys", "item": "check"})), Action::SoundSettings);
        assert_eq!(action(&json!({"action": "notice", "id": "3", "item": "act"})), Action::Notice("3".into(), "act".into()));
        assert_eq!(action(&json!({"action": "notice", "id": "3"})), Action::Notice("3".into(), "close".into()));
        assert_eq!(action(&json!({"action": "ask-answer", "id": "4", "b": "end"})), Action::AskAnswer("4".into(), "end".into()));
        assert_eq!(action(&json!({"action": "zoom", "step": 1})), Action::Log("not on Windows yet: zoom".into()));
        assert_eq!(action(&json!({"action": "liveprep", "a": "start"})), Action::Log("not on Windows yet: liveprep".into()));
        assert!(matches!(action(&json!({"action": "jserror", "where": "feed", "msg": "boom"})), Action::Log(s) if s.contains("boom")));
    }

    #[test]
    fn tip_actions_reach_the_engine_as_on_the_mac() {
        // rate and said: the core writes tip_feedback and the learning record (window_actions.py, its tests check the value)
        for m in [json!({"action": "rate", "key": "t:1", "verdict": "used"}), json!({"action": "said", "id": 4, "key": "t:4"})] {
            assert!(matches!(action(&m), Action::Core(_)), "{m}");
        }
        // shorter: a typed ask with the tip's text
        assert_eq!(
            action(&json!({"action": "shorter", "id": 5, "say": "We can start with ten seats."})),
            Action::Ask("shorter: one sentence I can say now, same facts: We can start with ten seats.".into())
        );
        assert_eq!(action(&json!({"action": "shorter", "say": ""})), Action::Ignore);
        // correct context: the correction, then the old agenda back (no live prep on Windows)
        assert_eq!(action(&json!({"action": "correct-context", "text": "Emily joins, not Mike"})), Action::Correct("Emily joins, not Mike".into()));
        assert_eq!(action(&json!({"action": "correct-context", "text": "  "})), Action::Ignore);
        assert_eq!(
            correction_lines("10:31:40", "Emily joins"),
            [
                "{\"kind\":\"context_correction\",\"t\":\"10:31:40\",\"text\":\"Emily joins\"}".to_string(),
                "{\"kind\":\"context_restore_agenda\",\"t\":\"10:31:40\"}".to_string()
            ]
        );
    }

    #[test]
    fn notes_are_found_next_to_the_transcript_or_in_its_work_folder() {
        let d = tmp("notes");
        let md = d.join("2026-12-16-call.app.md");
        assert_eq!(find_notes(&md), None);
        fs::create_dir_all(d.join(".work")).unwrap();
        fs::write(d.join(".work").join("2026-12-16-call.app.notes.md"), "n").unwrap();
        assert_eq!(find_notes(&md), Some(d.join(".work").join("2026-12-16-call.app.notes.md")));
        fs::write(d.join("2026-12-16-call.app.notes.md"), "n").unwrap();
        assert_eq!(find_notes(&md), Some(d.join("2026-12-16-call.app.notes.md")));
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn quality_numbers_from_the_last_json_line() {
        let out = "warning: something\n{\"call\": {\"lines\": 34, \"minutes\": 12}, \"local\": {\"tips_shown\": 5, \"help_now\": 1}}\n";
        assert_eq!(quality_summary(out), Some(Quality { minutes: 12, lines: 34, tips: 5, help_now: 1 }));
        assert_eq!(quality_summary("{\"local\": {}}"), None);
        assert_eq!(quality_summary("Traceback"), None);
    }

    #[test]
    fn the_panel_opens_at_the_right_edge_of_the_work_area() {
        let r = |x, y, w, h| tauri::PhysicalRect { position: tauri::PhysicalPosition::new(x, y), size: tauri::PhysicalSize::new(w, h) };
        assert_eq!(panel_spot(&r(0, 0, 1920, 1040), 1.0, 440.0), (1464.0, 16.0));
        assert_eq!(panel_spot(&r(0, 0, 1080, 1872), 1.25, 440.0), (408.0, 16.0));
        assert_eq!(panel_spot(&r(-1920, 0, 1920, 1040), 1.0, 440.0), (-456.0, 16.0));
        assert_eq!(panel_spot(&r(0, 0, 300, 600), 1.0, 440.0), (0.0, 16.0)); // a screen narrower than the panel
    }

    #[test]
    fn explorer_selects_a_file_in_a_folder_with_spaces() {
        let p = Path::new(r"C:\Users\Mike\Documents\Pacenote Dev\live\call\a b.app.md");
        assert_eq!(select_arg(p), r#"/select,"C:\Users\Mike\Documents\Pacenote Dev\live\call\a b.app.md""#);
    }

    #[test]
    fn the_tips_page_starts_in_the_saved_style_and_mode() {
        let keys = crate::hotkeys::Keys::default();
        let fresh = prefs_script("en", &keys, false, &look_of(&json!({})));
        assert!(fresh.contains("\"ui_style\":\"broadsheet\"") && !fresh.contains("setTheme"), "the line's default, the mode as Windows");
        let dark = look_of(&json!({"appearanceStyle": "roadbook", "appearance": "dark"}));
        assert_eq!(dark, Look { style: "roadbook", theme: "dark" });
        let s = prefs_script("en", &keys, false, &dark);
        assert!(s.contains("\"ui_style\":\"roadbook\"") && s.contains("LiveTips.setTheme('dark')"));
        assert_eq!(look_of(&json!({"appearanceStyle": "'); alert(1); ('"})).style, "broadsheet", "only a known style reaches the page");
    }

    #[test]
    fn the_card_opens_top_centre_and_follows_the_page() {
        let r = |x, y, w, h| tauri::PhysicalRect { position: tauri::PhysicalPosition::new(x, y), size: tauri::PhysicalSize::new(w, h) };
        assert_eq!(card_spot(&r(0, 0, 1920, 1040), 1.0), (720.0, 6.0));
        assert_eq!(card_spot(&r(0, 0, 2560, 1400), 1.25), (784.0, 6.0));
        assert_eq!(card_spot(&r(0, 0, 400, 800), 1.0), (6.0, 6.0)); // a narrow screen: the card fits inside
        assert_eq!(card_height(40.0, 1000.0), 96.0);
        assert_eq!(card_height(250.3, 1000.0), 251.0);
        assert_eq!(card_height(900.0, 1000.0), 600.0);
        assert!(card_mode(&json!({"tipsWindowMode": "card"})) && !card_mode(&json!({"tipsWindowMode": "x"})) && !card_mode(&Value::Null));
        assert!(matches!(action(&json!({"action": "size", "h": 180})), Action::CardSize(h) if h == 180.0));
        assert!(matches!(action(&json!({"action": "expand"})), Action::Expand));
        let look = look_of(&json!({}));
        assert!(prefs_script("en", &crate::hotkeys::Keys::default(), true, &look).contains("\"view\":\"card\""));
    }

    #[test]
    fn prefs_name_the_windows_keys() {
        let keys = crate::hotkeys::Keys::default();
        let s = prefs_script("uk", &keys, false, &look_of(&json!({})));
        assert!(s.starts_with("window.LT_PREFS = {") && s.ends_with("};"));
        assert!(s.contains("\"ui_lang\":\"uk\"") && s.contains("\"help\":\"Ctrl+Alt+H\""));
        assert!(prefs_script("de", &keys, false, &look_of(&json!({}))).contains("\"ui_lang\":\"en\""));
        // B9: a combination changed in Settings is the one the page names
        let mine = keys.with("help", "Ctrl+Shift+F9").unwrap();
        assert!(prefs_script("en", &mine, false, &look_of(&json!({}))).contains("\"help\":\"Ctrl+Shift+F9\""));
    }

    #[test]
    fn mute_and_inbox_files() {
        let d = tmp("mute");
        fs::create_dir_all(d.join("control")).unwrap();
        set_muted(&d, true).unwrap();
        assert!(d.join("control").join("mic_muted").exists());
        set_muted(&d, false).unwrap();
        set_muted(&d, false).unwrap();
        assert!(!d.join("control").join("mic_muted").exists());
        let inbox = d.join("in.jsonl");
        append_line(&inbox, &inbox_line("10:31:40", "sos")).unwrap();
        assert_eq!(fs::read_to_string(&inbox).unwrap(), "{\"t\":\"10:31:40\",\"text\":\"sos\"}\n");
        assert_eq!(hms().len(), 8);
        let _ = fs::remove_dir_all(&d);
    }
}

/// A real call with the real tips engine, run by hand only (uses the Claude key in CLAUDE_API, a few cents):
/// `PN_REAL_DATA=<data> PN_REAL_CORE=<core> PN_AUDIO_FILE_MIC=<wav> CLAUDE_API=... cargo test real_tips -- --ignored --nocapture`
#[cfg(test)]
mod real {
    use super::*;
    use std::time::{Duration, Instant};

    #[test]
    #[ignore]
    fn real_tips() {
        let data = PathBuf::from(std::env::var("PN_REAL_DATA").expect("PN_REAL_DATA"));
        let core = PathBuf::from(std::env::var("PN_REAL_CORE").expect("PN_REAL_CORE"));
        let key = std::env::var("CLAUDE_API").expect("CLAUDE_API");
        let project = std::env::temp_dir().join(format!("pn-real-tips-{}", std::process::id()));
        let a = crate::call::StartArgs { title: "Pilot pricing with Northwind".into(), me_lang: "en".into(), ..Default::default() };
        let req = crate::call::start_request(&a, &project).unwrap();
        crate::call::prepare(&data, &req).unwrap();
        let py = crate::setup::venv_python(&data);
        let mut rec = crate::call::recorder(&py, &data).unwrap().spawn().unwrap();
        crate::job::adopt(&rec).unwrap();
        let t = Instant::now();
        let s = loop {
            if let Some(s) = crate::call::read_status(&data).filter(|s| s["tips_file"].is_string() && s["file"].is_string()) {
                break s;
            }
            assert!(t.elapsed() < Duration::from_secs(60));
            std::thread::sleep(Duration::from_millis(300));
        };
        let state = data.join("state");
        let cfg_path = state.join("sidecar-config.json");
        fs::write(&cfg_path, serde_json::to_vec_pretty(&sidecar_config(&req, &json!({}), &data, "en")).unwrap()).unwrap();
        let (md, tips_out, inbox) = (PathBuf::from(s["file"].as_str().unwrap()), PathBuf::from(s["tips_file"].as_str().unwrap()), PathBuf::from(s["inbox_file"].as_str().unwrap()));
        let out = data.join("runs").join("real-tips");
        let status = state.join("status.json");
        let f = EngineFiles { config: &cfg_path, md: &md, status: &status, tips_out: &tips_out, inbox: &inbox, out: &out, state: &state };
        let mut eng = engine(&py, &core, &data, &f, Some(&key)).unwrap().spawn().unwrap();
        crate::job::adopt(&eng).unwrap();
        let mut tail = Tail::new(&tips_out);
        let mut items = vec![];
        let mut asked = false;
        while t.elapsed() < Duration::from_secs(75) {
            if !asked && t.elapsed() > Duration::from_secs(40) {
                append_line(&inbox, &inbox_line(&hms(), "sos")).unwrap();
                asked = true;
            }
            for l in json_objects(tail.lines()) {
                println!("{:>5.1} s  {}", t.elapsed().as_secs_f64(), &l.chars().take(160).collect::<String>());
                items.push(l);
            }
            assert!(eng.try_wait().unwrap().is_none(), "the tips engine stopped, see logs/tips-engine.log");
            std::thread::sleep(Duration::from_millis(500));
        }
        crate::call::request_stop(&data).unwrap();
        let _ = rec.wait();
        std::thread::sleep(Duration::from_secs(3));
        let _ = eng.kill();
        println!("{}", fs::read_to_string(&md).unwrap());
        assert!(!items.is_empty(), "no tips item");
        let _ = fs::remove_dir_all(&project);
    }
}
