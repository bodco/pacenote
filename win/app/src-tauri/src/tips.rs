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
/// Settings) and not the Mac's Control-Option-H; and that it runs on Windows, with the controls hidden there (PB-294).
pub fn prefs_script(ui_lang: &str, keys: &crate::hotkeys::Keys, card: bool, look: &Look) -> String {
    let mut prefs = json!({
        "ui_lang": if ui_lang == "uk" { "uk" } else { "en" },
        "keys": keys.display_json(),
        "ui_style": look.style,
        "platform": "windows",
        "unsupported": {"acts": UNSUPPORTED_ACTS, "menu": UNSUPPORTED_MENU, "hide": UNSUPPORTED_HIDE},
    });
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

/// The look in `<data>/settings.json`; an unknown style is Broadsheet (the standard line's default). The shell calls
/// `look_in` with its line's default; this one is the tests' short form.
#[cfg_attr(not(test), allow(dead_code))]
pub fn look_of(st: &Value) -> Look {
    look_in(st, "broadsheet")
}

/// PB-449: the same, where a missing or unknown style is the line's own default (`line::Line::default_style`, Daybook
/// for the Dev line). The core writes the style on the first read of the settings, so this matters only before it.
pub fn look_in(st: &Value, line_default: &str) -> Look {
    let known = |s: &str| -> Option<&'static str> {
        match s {
            "roadbook" => Some("roadbook"),
            "volya" => Some("volya"),
            "daybook" => Some("daybook"),
            "classic" => Some("classic"),
            "broadsheet" => Some("broadsheet"),
            _ => None,
        }
    };
    let fallback = known(line_default).filter(|s| *s != "classic").unwrap_or("broadsheet");
    let style = st.get("appearanceStyle").and_then(|v| v.as_str()).and_then(known).unwrap_or(fallback);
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

/// Controls of the shared page that the Windows shell has nothing behind yet (PB-294). The page hides them and ignores
/// a click on them when `LT_PREFS.platform` is "windows"; without these prefs (the Mac) it behaves as before. Each name
/// is a `data-act` of tips.js; a test keeps the list and the page in step. "correct-context" is NOT here (PB-312): the
/// shell acts on it, so #briefBar is not hidden as a whole; tips.css hides its preparation text and the Prepare buttons
/// (listed here) under `[data-platform="windows"]` and leaves the Correct context button.
/// Since the merge with W14 and W15 (21.12) the shell serves recording, the deck, Home, Settings, the call page, notices,
/// the open question, sources and the card's Expand, so those controls are no longer listed here.
pub const UNSUPPORTED_ACTS: &[&str] = &[
    "liveprep", "liveprep-cancel", "project-change", "open-brief",
    "brief-edit", "brief-save", "brief-cancel", "prepare-next", "open-next", "sys-restart",
];

/// Items of the page's More menu (`data-act="menu" data-item=...`) that are not on Windows yet.
pub const UNSUPPORTED_MENU: &[&str] = &["open-sheet", "switch-call"];

/// Page boxes that only hold unsupported controls, hidden as a whole so no empty row is left.
pub const UNSUPPORTED_HIDE: &[&str] = &["#projBar"];

/// Messages the page posts that need nothing from the shell: the page's own state and the usage log. Not controls,
/// so nothing is hidden for them.
pub const IGNORED_POSTS: &[&str] = &["usage", "pref", "transcript", "split"];

/// Posts whose only controls are in UNSUPPORTED_ACTS / UNSUPPORTED_MENU, or that have no control (zoom is a key of the
/// Mac window): logged if one still arrives.
pub const UNSUPPORTED_POSTS: &[&str] = &["liveprep", "open-next", "prepare-next", "prepdoc", "zoom"];

/// The line the tips window shows when HELP NOW or a typed question has no engine to answer it (no Claude key).
pub fn no_key_line(ui_lang: &str) -> &'static str {
    if ui_lang == "uk" {
        "Для підказок потрібен ключ Claude API. Додайте його в головному вікні Pacenote."
    } else {
        "Tips need a Claude API key. Add it in the main Pacenote window."
    }
}

/// The line when the engine did not start or stopped for another reason (the reason is in the logs).
pub fn engine_failed_line(ui_lang: &str) -> &'static str {
    if ui_lang == "uk" {
        "Підказки для цього дзвінка не працюють. Причина в logs\\window.log і logs\\tips-engine.log."
    } else {
        "Tips are not running for this call. The reason is in logs\\window.log and logs\\tips-engine.log."
    }
}

/// The line while the engine starts again.
pub fn engine_restarting_line(ui_lang: &str) -> &'static str {
    if ui_lang == "uk" {
        "Підказки запускаються знову. Спитайте ще раз за кілька секунд."
    } else {
        "Tips are starting again. Ask once more in a few seconds."
    }
}

/// JS that shows a line in the page (its warning toast, as the Mac uses for its own notes).
pub fn toast_js(text: &str) -> String {
    format!("window.toastMsg && window.toastMsg({})", serde_json::to_string(text).unwrap_or_else(|_| "\"\"".into()))
}

/// The call's tips engine as the shell knows it (PB-294), kept in an AtomicU8 of the page state.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Engine {
    /// The call's files are not known yet, so the engine has not been tried.
    Waiting = 0,
    Running = 1,
    /// No Claude key in Credential Manager and no Claude Code on PATH (W12's route "code").
    NoKey = 2,
    /// It could not start, or it stopped during the call and again after its restart (keeper.rs).
    Failed = 3,
    /// It stopped during the call and is being started again.
    Restarting = 4,
}

impl Engine {
    pub fn from_u8(v: u8) -> Engine {
        match v {
            1 => Engine::Running,
            2 => Engine::NoKey,
            3 => Engine::Failed,
            4 => Engine::Restarting,
            _ => Engine::Waiting,
        }
    }
}

/// What the shell answers instead of writing to the inbox, when nothing would read it: HELP NOW, a typed question,
/// Shorter or a thread question without a running engine get a line in the window (JS for the page); None = go on.
pub fn no_engine_reply(a: &Action, engine: Engine, ui_lang: &str) -> Option<String> {
    if !matches!(a, Action::Ask(_) | Action::Thread(..)) {
        return None;
    }
    match engine {
        Engine::NoKey => Some(toast_js(no_key_line(ui_lang))),
        Engine::Failed => Some(toast_js(engine_failed_line(ui_lang))),
        // the restarted engine skips what was written before it reads the call: a question asked now would be lost
        Engine::Restarting => Some(toast_js(engine_restarting_line(ui_lang))),
        Engine::Waiting | Engine::Running => None,
    }
}

/// Where the tips window sits, in logical pixels, as it was left (remembered per line in state/tips-window.json).
#[derive(Debug, Clone, Copy, PartialEq, serde::Serialize, serde::Deserialize)]
pub struct Geometry {
    pub x: f64,
    pub y: f64,
    pub w: f64,
    pub h: f64,
}

/// A saved window, kept on a visible monitor: any part of the title strip must be on some work area, else the
/// window goes back to `fallback`. Size is limited to 320x360 at least and to the monitor it lands on.
pub fn visible_geometry(saved: Geometry, areas: &[(f64, f64, f64, f64)], fallback: Geometry) -> Geometry {
    let (min_w, min_h) = (320.0, 360.0);
    let (w, h) = (saved.w.max(min_w), saved.h.max(min_h));
    let strip = (saved.x, saved.y, saved.x + w, saved.y + 40.0);
    let on = areas.iter().find(|(ax, ay, aw, ah)| {
        let (l, t, r, b) = (strip.0.max(*ax), strip.1.max(*ay), strip.2.min(ax + aw), strip.3.min(ay + ah));
        r - l >= 60.0 && b - t >= 20.0
    });
    match on {
        Some((ax, ay, aw, ah)) => Geometry {
            x: saved.x.min(ax + aw - 60.0).max(ax - w + 60.0),
            y: saved.y.max(*ay).min(ay + ah - 40.0),
            w: w.min(*aw),
            h: h.min(*ah),
        },
        None => fallback,
    }
}

pub fn geometry_path(data: &Path) -> PathBuf {
    data.join("state").join("tips-window.json")
}

pub fn load_geometry(data: &Path) -> Option<Geometry> {
    let g: Geometry = serde_json::from_slice(&fs::read(geometry_path(data)).ok()?).ok()?;
    [g.x, g.y, g.w, g.h].iter().all(|v| v.is_finite()).then_some(g)
}

pub fn save_geometry(data: &Path, g: Geometry) {
    if let Ok(b) = serde_json::to_vec(&g) {
        let _ = fs::create_dir_all(data.join("state"));
        let _ = fs::write(geometry_path(data), b);
    }
}

/// How the panel is built (Prompter.swift's NSPanel): on top, out of the taskbar, hidden from screen capture
/// (WDA_EXCLUDEFROMCAPTURE) and never shown with the focus. A test pins them so a refactor cannot drop one.
pub struct Spec {
    pub always_on_top: bool,
    pub skip_taskbar: bool,
    pub content_protected: bool,
    pub focused: bool,
}
pub const SPEC: Spec = Spec { always_on_top: true, skip_taskbar: true, content_protected: true, focused: false };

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

/// The tips engine's monthly counter (a JSON object of YYYY-MM to usd, cost.BudgetGuard; the Mac's ~/.livetips/spend.json).
/// The usage ledger `spend-ledger.jsonl` next to it is only ever appended to (PB-360).
pub const SPEND_FILE: &str = "spend.json";

/// Once: when `state/spend.json` does not exist yet, the counter an older build wrote into `spend-ledger.jsonl`
/// (one object of YYYY-MM to usd) gives `month`'s value to the new file. The ledger is only read, never changed.
pub fn carry_over_spend(data: &Path, month: &str) {
    let state = data.join("state");
    let new = state.join(SPEND_FILE);
    if new.exists() {
        return;
    }
    let Ok(text) = fs::read_to_string(state.join("spend-ledger.jsonl")) else { return };
    let is_key = |k: &String| k.len() == 7 && k.as_bytes()[4] == b'-' && k.bytes().enumerate().all(|(i, b)| i == 4 || b.is_ascii_digit());
    let spent = text
        .lines()
        // the first value of a line: an old counter has no newline, so a usage row may follow it on the same line
        .filter_map(|l| serde_json::Deserializer::from_str(l.trim()).into_iter::<Value>().next().and_then(|r| r.ok()))
        .filter_map(|v| v.as_object().cloned())
        .filter(|o| !o.is_empty() && o.keys().all(is_key) && o.values().all(|x| x.is_number()))
        .filter_map(|o| o.get(month).and_then(|x| x.as_f64()))
        .fold(0.0_f64, f64::max);
    if spent > 0.0 {
        let mut o = serde_json::Map::new();
        o.insert(month.to_string(), json!(spent));
        let _ = fs::write(&new, Value::Object(o).to_string());
    }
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
    let ledger = data.join("state").join(SPEND_FILE);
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
        "project_root": req.get("project_root").or_else(|| req.get("project_dir")).cloned().unwrap_or(json!("")),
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

/// The tips language of the call (CallEngine.tipsLang, PB-381): the person's language, else the call's first language,
/// any language of the list; English when the call names none. The window's language (`_ui`) is never an input.
pub fn tips_lang(req: &Value, _ui: &str) -> String {
    let code = |v: Option<&Value>| v.and_then(|v| v.as_str()).map(|s| s.trim().to_ascii_lowercase())
        .filter(|s| (2..=3).contains(&s.len()) && s.chars().all(|c| c.is_ascii_lowercase()));
    code(req.get("me_lang"))
        .or_else(|| code(req.get("langs").and_then(|l| l.as_array()).and_then(|l| l.first())))
        .unwrap_or_else(|| "en".into())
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

/// `python -m livetips_m0.live ...` from <core>/spikes/m0, the key in the child's environment only. `join`: the engine
/// starts again in a running call: what is in the files already is known to it and not answered again.
pub fn engine(python: &Path, core: &Path, data: &Path, f: &EngineFiles, key: Option<&str>, join: bool) -> Result<Command, String> {
    let dir = core.join("spikes").join("m0");
    let log = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(data.join("logs").join("tips-engine.log"))
        .map_err(|e| format!("tips-engine.log: {e}"))?;
    let log2 = log.try_clone().map_err(|e| e.to_string())?;
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.live", "--config"]).arg(f.config).arg("--md").arg(f.md);
    c.arg(if join { "--context-so-far" } else { "--from-start" });
    c.arg("--out").arg(f.out).arg("--status").arg(f.status).args(["--idle-min", "0"])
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

/// PB-377 (NotesOwed.busyExit, callnotes.BUSY_EXIT): this run found another one writing the same call's notes; it asked
/// no AI and wrote nothing. Not a failure: the other run ends with its own `pn://call-notes`.
pub fn notes_busy(code: Option<i32>) -> bool {
    code == Some(75)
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

/// What a message of the page asks the shell to do: the call itself, a line for the engine's inbox, or nothing.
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
    /// E4: On me's tick ("tick", "untick") or Remove ("remove") on an item of an earlier call, a Notion page or a
    /// HubSpot task ("hs-<id>"), by id
    Ext(String, String),
    Ignore,
}

fn s<'a>(m: &'a Value, k: &str) -> &'a str {
    m.get(k).and_then(|v| v.as_str()).unwrap_or("")
}

pub fn action(m: &Value) -> Action {
    let a = s(m, "action");
    let item = s(m, "item");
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
        // PB-430: Open Settings > AI under the no-AI sentence of a tip or an answer: the main window's Settings
        "menu" if item == "ai-settings" => Action::Main("settings".into()),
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
        "ext-tick" | "onme-remove" => match m.get("id").and_then(|v| v.as_str()) {
            Some(id) if crate::tasksrc::clean_id(id.strip_prefix("hs-").unwrap_or(id)).is_ok() => Action::Ext(
                id.to_string(),
                if a == "onme-remove" { "remove" } else if m.get("done").and_then(|v| v.as_bool()) == Some(false) { "untick" } else { "tick" }.into(),
            ),
            _ => Action::Ignore,
        },
        // PB-294: the page's own state notes (usage, pref, transcript, split) need nothing from the shell
        x if IGNORED_POSTS.contains(&x) => Action::Ignore,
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
    fn another_run_writing_the_notes_is_not_a_failure() {
        assert!(notes_busy(Some(75)));
        assert!(!notes_busy(Some(0)) && !notes_busy(Some(1)) && !notes_busy(None));
        let core = include_str!("../../../../spikes/m0/livetips_m0/callnotes.py");
        assert!(core.contains("BUSY_EXIT = 75 "));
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
    fn the_counter_older_builds_wrote_into_the_ledger_is_carried_over_once() {
        let d = std::env::temp_dir().join(format!("pn-carry-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(d.join("state")).unwrap();
        let ledger = d.join("state").join("spend-ledger.jsonl");
        let usage = "{\"ts\": 1, \"job\": \"tips\", \"usd\": 0.01}\n";
        // the old counter has no newline, so a usage row was appended right behind it
        let text = format!("{usage}{{\"2026-12\": 4.25, \"2026-11\": 9}}{usage}{usage}");
        fs::write(&ledger, &text).unwrap();
        carry_over_spend(&d, "2026-12");
        let got: Value = serde_json::from_slice(&fs::read(d.join("state").join("spend.json")).unwrap()).unwrap();
        assert_eq!(got, json!({"2026-12": 4.25}));
        assert_eq!(fs::read_to_string(&ledger).unwrap(), text, "the ledger is not touched");
        // a second start does not add it again, and does not overwrite a counter that has grown
        fs::write(d.join("state").join("spend.json"), r#"{"2026-12": 5.0}"#).unwrap();
        carry_over_spend(&d, "2026-12");
        assert_eq!(fs::read_to_string(d.join("state").join("spend.json")).unwrap(), r#"{"2026-12": 5.0}"#);
        // usage lines only: nothing to carry
        let _ = fs::remove_file(d.join("state").join("spend.json"));
        fs::write(&ledger, usage).unwrap();
        carry_over_spend(&d, "2026-12");
        assert!(!d.join("state").join("spend.json").exists());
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
        assert!(c["budget"]["ledger"].as_str().unwrap().ends_with("spend.json"));
        assert!(!c.to_string().contains("sk-"), "no key in the file");
        assert_eq!(sidecar_config(&json!({}), &json!({}), Path::new("C:/d"), "en")["langs"], json!(["en"]));
        assert!(c.get("sales").is_none() && c.get("call_type").is_none());
        let s = sidecar_config(&json!({"call_type": "presentation", "sales": {"enabled": true, "method": "bant", "planned_min": 30}}), &json!({}), Path::new("C:/d"), "en");
        assert_eq!(s["call_type"], "presentation");
        assert_eq!(s["sales"]["method"], "bant");
        assert!(sidecar_config(&json!({"sales": {"enabled": false}}), &json!({}), Path::new("C:/d"), "en").get("sales").is_none());
        assert_eq!(tips_lang(&json!({"me_lang": "uk"}), "en"), "uk");
        // PB-381: any language of the call, never the window's
        assert_eq!(tips_lang(&json!({"me_lang": "de"}), "uk"), "de");
        assert_eq!(tips_lang(&json!({"langs": ["pl", "en"]}), "uk"), "pl");
        assert_eq!(tips_lang(&json!({}), "uk"), "en");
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

    /// The tip, agenda, On me and speaker controls the page shows on Windows reach the core (W15, winact.rs), and a
    /// typed question is a thread line (winact::thread_line): none of them is hidden or logged (PB-294 over W15).
    #[test]
    fn the_tip_agenda_on_me_and_speaker_controls_are_served() {
        for m in [
            json!({"action": "said", "id": "c1", "key": "k1"}),
            json!({"action": "rate", "verdict": "used", "key": "k1"}),
            json!({"action": "agenda", "id": "a2", "state": "done"}),
            json!({"action": "agenda-undo"}),
            json!({"action": "onme-toggle", "id": "m:7", "done": true, "text": "Send Mike the quote"}),
            json!({"action": "onme-fix", "text": "Send quote", "newText": "Send Emily the quote"}),
            json!({"action": "onme-mine", "text": "Call Emily", "typed": true}),
            json!({"action": "name-speaker", "speakerId": "S2", "name": "Emily", "side": "them"}),
            json!({"action": "menu", "item": "clear-speakers"}),
        ] {
            assert!(matches!(action(&m), Action::Core(_)), "{m}");
        }
        assert!(matches!(action(&json!({"action": "thread", "id": "q1", "text": "What did Mike say?"})), Action::Thread(_)));
        assert_eq!(
            action(&json!({"action": "shorter", "id": "c1", "say": "We can start in May."})),
            Action::Ask("shorter: one sentence I can say now, same facts: We can start in May.".into())
        );
        assert_eq!(action(&json!({"action": "shorter", "say": ""})), Action::Ignore);
    }

    /// Every message the shared page can post is wired, deliberately ignored, or its controls are hidden on Windows:
    /// no control is left that does nothing. Reads the page itself, so a new `post('x'` fails here until it is placed.
    #[test]
    fn every_post_of_the_page_is_wired_ignored_or_hidden() {
        let page = include_str!("../../../../app/Resources/tips/tips.js");
        let mut names = std::collections::BTreeSet::new();
        for part in page.split("post('").skip(1) {
            if let Some(n) = part.split('\'').next().filter(|n| n.chars().all(|c| c.is_ascii_lowercase() || c == '-')) {
                names.insert(n.to_string());
            }
        }
        assert!(names.len() > 30, "found only {names:?}");
        let wired = [
            "name-speaker", "menu", "mute", "help", "ask", "setting", "ready", "jserror", "said", "rate", "shorter", "thread", "agenda",
            "agenda-undo", "onme-toggle", "onme-fix", "onme-mine", "correct-context", "meetend", "start",
            // W14 and W15 (merged 21.12): the core, the main window, notices, recording, the deck and the card
            "hide", "pin", "edit", "commitment-done", "after", "ask-answer", "notice", "open-source", "rec", "presenting",
            "stop-follow", "attach-deck", "size", "expand",
            // E4: On me's items of earlier calls, Notion pages and HubSpot tasks
            "ext-tick", "onme-remove",
            // sys: Check opens the Windows sound settings; Restart is hidden (sys-restart in UNSUPPORTED_ACTS)
            "sys",
        ];
        let mut unplaced = vec![];
        for n in &names {
            let (w, i, u) = (wired.contains(&n.as_str()), IGNORED_POSTS.contains(&n.as_str()), UNSUPPORTED_POSTS.contains(&n.as_str()));
            if !(w || i || u) {
                unplaced.push(n.clone());
            }
            let a = action(&json!({"action": n, "id": "x", "key": "k", "text": "t", "say": "s", "verdict": "used", "state": "open", "on": true}));
            assert!(!(u && !matches!(a, Action::Log(_))), "{n} is listed unsupported but acts");
            assert!(!(i && a != Action::Ignore), "{n} is listed ignored but acts");
        }
        assert!(unplaced.is_empty(), "posts nobody handles: {unplaced:?}");
        // the other way round: every hidden control and box exists in the page (a typo would hide nothing)
        for a in UNSUPPORTED_ACTS {
            assert!(page.contains(&format!("'{a}'")) || page.contains(&format!("\"{a}\"")) || page.contains(&format!("data-act=\"{a}\"")), "no control {a} in the page");
        }
        for m in UNSUPPORTED_MENU {
            assert!(page.contains(&format!("'{m}'")), "no menu item {m} in the page");
        }
        let html = include_str!("../../../../app/Resources/tips/index.html");
        for h in UNSUPPORTED_HIDE {
            assert!(html.contains(&format!("id=\"{}\"", &h[1..])) || page.contains(&format!("id=\"{}\"", &h[1..])), "no box {h}");
        }
    }

    /// A control whose message the shell acts on is never hidden: the meeting-end question's Keep recording and Stop now
    /// (D10) work on Windows, so they stay out of UNSUPPORTED_ACTS. Correct context (PB-312) is wired and visible. Also every `case 'x': post('y'` of the page whose post acts keeps its control.
    #[test]
    fn a_wired_control_is_not_hidden() {
        for a in ["meetend-keep", "meetend-stop", "rate", "said", "shorter", "home", "after", "rec-start", "open-source", "ask-b", "card-expand", "notice-act", "start", "correct-context"] {
            assert!(!UNSUPPORTED_ACTS.contains(&a), "{a} works on Windows but is hidden");
        }
        let page = include_str!("../../../../app/Resources/tips/tips.js");
        for line in page.lines() {
            let Some(rest) = line.trim_start().strip_prefix("case '") else { continue };
            let Some((act, tail)) = rest.split_once('\'') else { continue };
            let Some(post) = tail.split("post('").nth(1).and_then(|p| p.split('\'').next()) else { continue };
            let item = tail.split("item: '").nth(1).and_then(|p| p.split('\'').next()).unwrap_or("");
            let acts = !matches!(action(&json!({"action": post, "item": item, "id": "x", "key": "k", "text": "t", "say": "s", "verdict": "used", "state": "open"})), Action::Log(_) | Action::Ignore);
            assert!(!(acts && post != "menu" && UNSUPPORTED_ACTS.contains(&act)), "{act} posts {post}, which the shell handles, but is hidden");
        }
    }

    /// A box of UNSUPPORTED_HIDE is hidden as a whole, so every control drawn in it is hidden too, wired or not: each
    /// literal `data-act` the page writes into such a box (its render function in tips.js, its own element in
    /// index.html) must be in UNSUPPORTED_ACTS, or the shell would claim a control the person never sees (PB-294 r9).
    #[test]
    fn no_wired_control_sits_in_a_hidden_box() {
        let page = include_str!("../../../../app/Resources/tips/tips.js");
        let html = include_str!("../../../../app/Resources/tips/index.html");
        let acts_in = |text: &str| -> Vec<String> {
            text.split("data-act=\"").skip(1).filter_map(|p| p.split('"').next())
                .filter(|a| !a.is_empty() && a.chars().all(|c| c.is_ascii_lowercase() || c == '-')).map(str::to_string).collect()
        };
        for h in UNSUPPORTED_HIDE {
            let id = &h[1..];
            let mut found = vec![];
            if let Some(start) = page.find(&format!("$('{id}')")) {
                let body: Vec<&str> = page[start..].lines().take_while(|l| l.trim_end() != "  }").collect();
                found.extend(acts_in(&body.join("\n")));
            }
            if let Some(start) = html.find(&format!("id=\"{id}\"")) {
                let tag = &html[start..start + html[start..].find('>').unwrap_or(0)];
                found.extend(acts_in(tag));
            }
            assert!(!found.is_empty(), "no control found in {h}, the scan missed it");
            for a in &found {
                assert!(UNSUPPORTED_ACTS.contains(&a.as_str()), "{a} is drawn in the hidden box {h} but is not listed unsupported");
                // PB-312: and no control the shell acts on may be in a hidden box (its name as a post must only be logged)
                let act = action(&json!({"action": a, "id": "x", "key": "k", "text": "t", "say": "s", "state": "open"}));
                assert!(matches!(act, Action::Log(_) | Action::Ignore), "{a} is wired in the shell but drawn in the hidden box {h}");
            }
        }
        // the box that holds Correct context is not hidden, and the button is not listed unsupported
        assert!(!UNSUPPORTED_HIDE.contains(&"#briefBar") && !UNSUPPORTED_ACTS.contains(&"correct-context"));
        // the typed /context path still posts the correction, so the wired action is not dead code
        assert!(page.contains("post('correct-context'"));
    }

    #[test]
    fn the_prefs_tell_the_page_it_is_on_windows() {
        let s = prefs_script("en", &crate::hotkeys::Keys::default(), false, &look_of(&json!({})));
        assert!(s.contains("\"platform\":\"windows\"") && s.contains("\"unsupported\":{"));
        assert!(s.contains("\"liveprep\"") && s.contains("\"open-sheet\"") && s.contains("#projBar"));
        // PB-312: Correct context is shown, so neither the button nor its strip is in the hidden lists
        assert!(!s.contains("\"correct-context\"") && !s.contains("#briefBar"));
        // W14 and W15 serve recording, Home and Settings: their controls are not hidden any more
        assert!(!s.contains("#recCtl") && !s.contains("#homeBtn") && !s.contains("\"settings\""));
        // the compact card keeps the Windows prefs too
        assert!(prefs_script("en", &crate::hotkeys::Keys::default(), true, &look_of(&json!({}))).contains("\"platform\":\"windows\""));
        assert!(!s.contains('\u{2014}'));
    }

    #[test]
    fn the_no_key_line_speaks_the_window_language() {
        assert!(no_key_line("en").contains("Claude API key"));
        assert!(no_key_line("uk").contains("ключ Claude API"));
        assert_eq!(no_key_line("de"), no_key_line("en"));
        assert_eq!(toast_js("a \"b\""), "window.toastMsg && window.toastMsg(\"a \\\"b\\\"\")");
    }

    /// Criterion 2 from the shell's side: the page's own messages for HELP NOW, a typed question, Shorter and a thread,
    /// with no key, give exactly the JS the page test evaluates (tips-window.test.js holds the same strings, checked
    /// here), so the shell and the page cannot drift apart.
    #[test]
    fn help_and_questions_without_a_key_show_the_key_line_in_the_window() {
        let asks = [
            json!({"action": "help"}),
            json!({"action": "ask", "text": "What did Mike say about pricing?"}),
            json!({"action": "shorter", "say": "We can start in May."}),
            json!({"action": "thread", "id": "q1", "text": "What did Emily agree to?"}),
        ];
        let web = include_str!("../../../../app/WebTests/tips-window.test.js");
        for lang in ["en", "uk"] {
            let want = toast_js(no_key_line(lang));
            assert!(web.contains(&format!("'{want}'")), "the page test does not evaluate the shell's {lang} line: {want}");
            // the failed-engine line has backslashes (logs\window.log): the page test holds it as String.raw
            let failed = toast_js(engine_failed_line(lang));
            assert!(web.contains(&format!("String.raw`{failed}`")), "the page test does not evaluate the shell's {lang} failed line: {failed}");
            for m in &asks {
                let a = action(m);
                assert_eq!(no_engine_reply(&a, Engine::NoKey, lang).as_deref(), Some(want.as_str()), "{m}");
                assert_eq!(no_engine_reply(&a, Engine::Failed, lang), Some(toast_js(engine_failed_line(lang))), "{m}");
                assert_eq!(no_engine_reply(&a, Engine::Running, lang), None, "{m} goes to the engine");
                assert_eq!(no_engine_reply(&a, Engine::Waiting, lang), None, "{m}");
            }
        }
        assert!(toast_js(no_key_line("uk")).contains("ключ Claude API"));
        // the rest of the window does not need the engine: no line for them
        for m in [json!({"action": "mute", "on": true}), json!({"action": "setting", "key": "tips_paused", "value": "on"}), json!({"action": "menu", "item": "end-call"}), json!({"action": "rate", "verdict": "used", "key": "k1"})] {
            assert_eq!(no_engine_reply(&action(&m), Engine::NoKey, "en"), None, "{m}");
        }
        assert_eq!([0u8, 1, 2, 3, 4, 9].map(Engine::from_u8), [Engine::Waiting, Engine::Running, Engine::NoKey, Engine::Failed, Engine::Restarting, Engine::Waiting]);
        for lang in ["en", "uk"] {
            assert_eq!(no_engine_reply(&action(&asks[0]), Engine::Restarting, lang), Some(toast_js(engine_restarting_line(lang))));
            assert!(!engine_restarting_line(lang).contains('\u{2014}'));
        }
        assert_eq!(Engine::from_u8(Engine::NoKey as u8), Engine::NoKey);
    }

    fn g(x: f64, y: f64, w: f64, h: f64) -> Geometry {
        Geometry { x, y, w, h }
    }

    #[test]
    fn a_remembered_window_stays_on_a_visible_monitor() {
        let one = [(0.0, 0.0, 1920.0, 1040.0)];
        let fb = g(1464.0, 16.0, 440.0, 680.0);
        assert_eq!(visible_geometry(g(100.0, 100.0, 500.0, 600.0), &one, fb), g(100.0, 100.0, 500.0, 600.0));
        // the monitor it was on is gone (second monitor to the right, unplugged): the default spot
        assert_eq!(visible_geometry(g(2300.0, 100.0, 440.0, 680.0), &one, fb), fb);
        // a second monitor to the left (negative origin) is a valid place
        let two = [(-1920.0, 0.0, 1920.0, 1040.0), (0.0, 0.0, 1920.0, 1040.0)];
        assert_eq!(visible_geometry(g(-1800.0, 50.0, 440.0, 680.0), &two, fb), g(-1800.0, 50.0, 440.0, 680.0));
        // mostly off the right edge but 120 px still on it: kept
        let r = visible_geometry(g(1800.0, 100.0, 440.0, 680.0), &one, fb);
        assert_eq!((r.x, r.y), (1800.0, 100.0));
        // only 20 px on the monitor: not reachable, back to the default spot
        assert_eq!(visible_geometry(g(1900.0, 100.0, 440.0, 680.0), &one, fb), fb);
        // under the taskbar: the title strip comes back to the work area
        assert_eq!(visible_geometry(g(100.0, 5000.0, 440.0, 680.0), &one, fb), fb);
        assert_eq!(visible_geometry(g(100.0, 1010.0, 440.0, 680.0), &one, fb).y, 1000.0);
        // a size below the page's minimum, or bigger than the screen, is brought to a usable one
        assert_eq!(visible_geometry(g(0.0, 0.0, 100.0, 100.0), &one, fb), g(0.0, 0.0, 320.0, 360.0));
        assert_eq!(visible_geometry(g(0.0, 0.0, 5000.0, 5000.0), &one, fb), g(0.0, 0.0, 1920.0, 1040.0));
    }

    #[test]
    fn the_geometry_is_kept_per_line_in_its_data_folder() {
        let d = tmp("geo");
        assert_eq!(load_geometry(&d), None);
        save_geometry(&d, g(10.0, 20.0, 450.0, 640.0));
        assert_eq!(load_geometry(&d), Some(g(10.0, 20.0, 450.0, 640.0)));
        fs::write(geometry_path(&d), "not json").unwrap();
        assert_eq!(load_geometry(&d), None);
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn the_panel_is_on_top_quiet_and_hidden_from_capture() {
        assert!(SPEC.always_on_top && SPEC.skip_taskbar && SPEC.content_protected);
        assert!(!SPEC.focused, "the panel never takes the focus from the meeting");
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
    fn a_restarted_engine_joins_the_call_and_the_first_one_reads_it_from_the_start() {
        let d = tmp("join");
        fs::create_dir_all(d.join("logs")).unwrap();
        let p = |n: &str| d.join(n);
        let (cfg, md, st, t, i, o) = (p("c.json"), p("a.md"), p("status.json"), p("t.jsonl"), p("i.jsonl"), p("runs"));
        let f = EngineFiles { config: &cfg, md: &md, status: &st, tips_out: &t, inbox: &i, out: &o, state: &d };
        let args = |join| engine(Path::new("python"), &d, &d, &f, None, join).unwrap().get_args().map(|a| a.to_string_lossy().into_owned()).collect::<Vec<_>>();
        assert!(args(false).contains(&"--from-start".to_string()));
        assert!(args(true).contains(&"--context-so-far".to_string()) && !args(true).contains(&"--from-start".to_string()));
        assert!(args(true).contains(&"--tips-out".to_string()), "the restarted engine writes into the same tips file");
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
    fn daybook_reaches_the_tips_page_and_the_dev_line_starts_in_it() {
        // PB-449: Daybook is a style of the tips page too; a file without a style is the line's default
        assert_eq!(look_of(&json!({"appearanceStyle": "daybook", "appearance": "light"})), Look { style: "daybook", theme: "light" });
        assert_eq!(look_in(&json!({}), "daybook").style, "daybook");
        assert_eq!(look_in(&json!({"appearanceStyle": "neon"}), "daybook").style, "daybook");
        assert_eq!(look_in(&json!({"appearanceStyle": "broadsheet"}), "daybook").style, "broadsheet", "a picked style is kept");
        assert_eq!(look_in(&json!({}), "broadsheet").style, "broadsheet");
        assert_eq!(look_in(&json!({}), "'); x('").style, "broadsheet", "only a known default reaches the page");
        assert!(prefs_script("en", &crate::hotkeys::Keys::default(), false, &look_in(&json!({}), "daybook")).contains("\"ui_style\":\"daybook\""));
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
        // E4: On me's items of earlier calls, Notion pages and HubSpot tasks reach the core by id
        assert_eq!(action(&json!({"action": "ext-tick", "id": "hs-77", "done": true})), Action::Ext("hs-77".into(), "tick".into()));
        assert_eq!(action(&json!({"action": "ext-tick", "id": "c-1a", "done": false})), Action::Ext("c-1a".into(), "untick".into()));
        assert_eq!(action(&json!({"action": "onme-remove", "id": "page-1"})), Action::Ext("page-1".into(), "remove".into()));
        assert_eq!(action(&json!({"action": "onme-remove", "id": "../x"})), Action::Ignore);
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
        let mut eng = engine(&py, &core, &data, &f, Some(&key), false).unwrap().spawn().unwrap();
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
