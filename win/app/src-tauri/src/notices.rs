//! W15 (parity D16): the app's notices and questions instead of system alerts, as NoticeCenter.swift and
//! AskCenter.swift do on the Mac (rules in LiveTipsCore/Notices.swift and Asks.swift).
//!
//! - A notice is a line with a level (info, warning, error), an optional action and Close. Info goes by itself 8 s
//!   after it was on screen; a warning or an error stays until closed. The same text again within 120 s replaces the
//!   older one. At most 20 are kept.
//! - Where it shows: the tips window while it is open (`LiveTips.setNotice`), else a banner in the main window when
//!   it is on screen, else it waits: the tray's tooltip says a notice is waiting and the banner shows it next time.
//! - A question (End the call?, Quit during a call) has buttons and shows where it was asked: the tips window
//!   (`LiveTips.setAsk`) or the main window. One open question at a time; a new one cancels the old one.

use serde::Serialize;
use serde_json::{json, Value};

pub const HISTORY: usize = 20;
pub const REPEAT_S: f64 = 120.0;
pub const INFO_S: f64 = 8.0;

#[derive(Clone, Copy, Debug, PartialEq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Level {
    Info,
    Warning,
    Error,
}

impl Level {
    fn rank(self) -> u8 {
        match self {
            Level::Info => 0,
            Level::Warning => 1,
            Level::Error => 2,
        }
    }
}

/// What a notice's button does (Notice.Action on the Mac, the ones the Windows client has).
#[derive(Clone, Debug, PartialEq, Serialize)]
#[serde(tag = "kind", content = "arg", rename_all = "camelCase")]
pub enum Act {
    /// Write the notes of this transcript again.
    RetryNotes(String),
    /// The main window's Settings.
    Settings,
    /// The main window's Settings on one page or setting (PB-404): "ai", "ai.spend", "storage.where"; the names are the
    /// ones of `win/app/src/settingspanes.ts` (`parseTarget`).
    SettingsAt(String),
    /// Explorer with this file selected.
    Folder(String),
    /// Turn the microphone on in Pacenote (a set, never a toggle).
    Unmute,
    /// Start the call's tips engine again.
    RetryTips,
    /// Copy the diagnostics text (diag.rs).
    CopyDiagnostics,
}

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Notice {
    pub id: u64,
    pub level: Level,
    pub text: String,
    pub act: Option<Act>,
    /// The button's words (None without an action).
    pub act_label: Option<String>,
    #[serde(skip)]
    pub at: f64,
    #[serde(skip)]
    pub shown_at: Option<f64>,
    pub dismissed: bool,
}

#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct Button {
    pub id: String,
    pub label: String,
    pub role: String,
}

#[derive(Clone, Debug, Serialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct Ask {
    pub id: u64,
    /// "end-call", "quit"
    pub kind: String,
    /// "tips" or "window"
    pub place: String,
    pub text: String,
    pub info: String,
    pub buttons: Vec<Button>,
}

#[derive(Default)]
pub struct Center {
    next: u64,
    pub items: Vec<Notice>,
    pub ask: Option<Ask>,
}

impl Center {
    fn id(&mut self) -> u64 {
        self.next += 1;
        self.next
    }

    /// Posts a notice; `shown` says whether a window shows it now (then an info's 8 s start at once).
    pub fn post(&mut self, text: &str, level: Level, act: Option<(Act, String)>, now: f64, shown: bool) -> u64 {
        let text = text.trim().to_string();
        self.items.retain(|o| o.dismissed || o.text != text || now - o.at >= REPEAT_S);
        let id = self.id();
        let (act, act_label) = match act {
            Some((a, l)) => (Some(a), Some(l)),
            None => (None, None),
        };
        self.items.insert(0, Notice { id, level, text, act, act_label, at: now, shown_at: shown.then_some(now), dismissed: false });
        while self.items.len() > HISTORY {
            let i = self.items.iter().rposition(|n| n.dismissed).unwrap_or(self.items.len() - 1);
            self.items.remove(i);
        }
        id
    }

    /// Info that was on screen for INFO_S goes by itself. True when something changed.
    pub fn expire(&mut self, now: f64) -> bool {
        let mut changed = false;
        for n in self.items.iter_mut().filter(|n| !n.dismissed && n.level == Level::Info) {
            if n.shown_at.is_some_and(|s| now - s >= INFO_S) {
                n.dismissed = true;
                changed = true;
            }
        }
        changed
    }

    /// The open notices were on screen now (a window shows them).
    pub fn seen(&mut self, now: f64) {
        for n in self.items.iter_mut().filter(|n| !n.dismissed && n.shown_at.is_none()) {
            n.shown_at = Some(now);
        }
    }

    pub fn active(&self) -> Vec<&Notice> {
        self.items.iter().filter(|n| !n.dismissed).collect()
    }

    /// The highest level of the notices nobody saw yet (the tray's "a notice is waiting").
    pub fn unread(&self) -> Option<Level> {
        self.items.iter().filter(|n| !n.dismissed && n.shown_at.is_none()).map(|n| n.level).max_by_key(|l| l.rank())
    }

    pub fn dismiss(&mut self, id: u64) -> bool {
        match self.items.iter_mut().find(|n| n.id == id && !n.dismissed) {
            Some(n) => {
                n.dismissed = true;
                true
            }
            None => false,
        }
    }

    /// The notice's action, and the notice closed.
    pub fn perform(&mut self, id: u64) -> Option<Act> {
        let a = self.items.iter().find(|n| n.id == id && !n.dismissed).and_then(|n| n.act.clone());
        self.dismiss(id);
        a
    }

    /// Asks a question; the open one is cancelled (its kind is returned, so a Quit that waited can be answered).
    pub fn ask(&mut self, kind: &str, place: &str, text: &str, info: &str, buttons: Vec<Button>) -> (u64, Option<String>) {
        let old = self.ask.take().map(|a| a.kind);
        let id = self.id();
        self.ask = Some(Ask { id, kind: kind.into(), place: place.into(), text: text.into(), info: info.into(), buttons });
        (id, old)
    }

    /// The answer to the open question: (kind, button). Cancel and a stale id give None.
    pub fn answer(&mut self, id: u64, button: &str) -> Option<(String, String)> {
        let a = self.ask.as_ref().filter(|a| a.id == id)?.clone();
        self.ask = None;
        (button != "cancel" && a.buttons.iter().any(|b| b.id == button)).then(|| (a.kind, button.to_string()))
    }

    /// Questions about the call go away when the call ended by itself (AskRules.callKinds).
    pub fn call_ended(&mut self) -> bool {
        if self.ask.as_ref().is_some_and(|a| a.kind == "end-call") {
            self.ask = None;
            return true;
        }
        false
    }

    /// The tips page's notice and question (LiveTips.setNotice, LiveTips.setAsk), as the Mac pushes them.
    pub fn page_js(&self, lang: &str) -> String {
        let close = texts(lang).close;
        let n = self.active().first().map(|n| json!({"id": n.id.to_string(), "level": n.level, "text": n.text, "act": n.act_label, "close": close}));
        let a = self.ask.as_ref().filter(|a| a.place == "tips").map(|a| {
            json!({"id": a.id.to_string(), "text": a.text, "info": a.info,
                   "buttons": a.buttons.iter().map(|b| json!({"id": b.id, "label": b.label, "role": b.role})).collect::<Vec<Value>>()})
        });
        format!(
            "window.LiveTips && LiveTips.setNotice && LiveTips.setNotice({}); window.LiveTips && LiveTips.setAsk && LiveTips.setAsk({})",
            n.unwrap_or(Value::Null),
            a.unwrap_or(Value::Null)
        )
    }
}

/// The words of the notices and questions (the Mac's keys where it has one: tw.endQ, alert.quit.*, notice.*).
pub struct Texts {
    pub close: &'static str,
    pub cancel: &'static str,
    pub end_q: &'static str,
    pub end_info: &'static str,
    pub end_call: &'static str,
    pub quit_q: &'static str,
    pub quit_info: &'static str,
    pub quit_ok: &'static str,
    pub mic_muted: &'static str,
    pub unmute: &'static str,
    pub try_again: &'static str,
    pub show_folder: &'static str,
    pub settings: &'static str,
    pub notes_failed: &'static str,
    pub no_ai: &'static str,
    pub engine_failed: &'static str,
    pub tips_stopped: &'static str,
    pub recorder_stopped: &'static str,
    pub shortcut_taken: &'static str,
    pub copy_diag: &'static str,
    pub waiting: &'static str,
    pub link_not_found: &'static str,
    pub move_cut: &'static str,
    pub link_damaged: &'static str,
    pub link_project: &'static str,
    pub link_invite: &'static str,
}

pub fn texts(lang: &str) -> Texts {
    if lang == "uk" {
        Texts {
            close: "Закрити",
            cancel: "Скасувати",
            end_q: "Завершити дзвінок?",
            end_info: "Запис зупиниться, транскрипт і підказки лишаться в папці проєкту.",
            end_call: "Завершити дзвінок",
            quit_q: "Дзвінок записується",
            quit_info: "Вихід зупинить запис.",
            quit_ok: "Зупинити і вийти",
            mic_muted: "Ваш мікрофон вимкнено в Pacenote. Співрозмовники говорять, а ваших слів немає ні в транскрипті, ні в підказках.",
            unmute: "Увімкнути мікрофон",
            try_again: "Спробувати ще",
            show_folder: "Показати в Провіднику",
            settings: "Налаштування",
            notes_failed: "Нотатки цього дзвінка не написано. Причина в logs\\notes.log.",
            no_ai: "Підказки не йдуть: немає ключа Claude і Claude Code. Додайте ключ у Налаштуваннях.",
            engine_failed: "Рушій підказок не запустився. Дзвінок записується, підказок не буде. Причина в logs\\window.log.",
            tips_stopped: "Підказки зупинилися. Запис і транскрипт ідуть далі.",
            recorder_stopped: "Запис зупинився сам. Транскрипт до цієї миті збережено.",
            shortcut_taken: "Інша програма вже тримає комбінацію {key}. Дзвінок іде без неї.",
            link_not_found: "Цього дзвінка немає на цьому ПК.",
            move_cut: "Перенесення проєкту {project} перервалося, нічого не видалено. Продовжити можна в Налаштування > Проєкти.",
            link_damaged: "Це посилання Pacenote пошкоджене, його не відкрито.",
            link_project: "Проєктів на Windows ще немає: відкрито новий дзвінок, без проєкту.",
            link_invite: "Запрошення поки приймається в Pacenote на Маку.",
            copy_diag: "Скопіювати діагностику",
            waiting: "чекає повідомлення",
        }
    } else {
        Texts {
            close: "Close",
            cancel: "Cancel",
            end_q: "End the call?",
            end_info: "Recording stops; the transcript and tips stay in the project folder.",
            end_call: "End call",
            quit_q: "A call is being recorded",
            quit_info: "Quitting stops the recording.",
            quit_ok: "Stop and quit",
            mic_muted: "Your mic is muted in Pacenote. The other side is talking, and your words are not in the transcript or the tips.",
            unmute: "Unmute",
            try_again: "Try again",
            show_folder: "Show in Explorer",
            settings: "Settings",
            notes_failed: "The notes of this call were not written. The cause is in logs\\notes.log.",
            no_ai: "No tips: there is no Claude key and no Claude Code. Add a key in Settings.",
            engine_failed: "The tips engine did not start. The call is recorded without tips. The cause is in logs\\window.log.",
            tips_stopped: "Tips stopped. The recording and the transcript go on.",
            recorder_stopped: "The recording stopped by itself. The transcript up to now is saved.",
            shortcut_taken: "Another app already holds {key}. The call goes on without it.",
            link_not_found: "This call is not on this PC.",
            move_cut: "The move of {project} was interrupted, nothing was deleted. Continue it in Settings > Projects.",
            link_damaged: "This Pacenote link is damaged, so it was not opened.",
            link_project: "Projects are not on Windows yet: a new call opens without a project.",
            link_invite: "For now, answer the invitation in Pacenote on the Mac.",
            copy_diag: "Copy diagnostics",
            waiting: "a notice is waiting",
        }
    }
}

/// End the call? with End call and Cancel (AskRules.endCallButtons without Up next).
pub fn end_call_buttons(lang: &str) -> Vec<Button> {
    let t = texts(lang);
    vec![
        Button { id: "end".into(), label: t.end_call.into(), role: "danger".into() },
        Button { id: "cancel".into(), label: t.cancel.into(), role: "cancel".into() },
    ]
}

pub fn quit_buttons(lang: &str) -> Vec<Button> {
    let t = texts(lang);
    vec![
        Button { id: "quit".into(), label: t.quit_ok.into(), role: "danger".into() },
        Button { id: "cancel".into(), label: t.cancel.into(), role: "cancel".into() },
    ]
}

/// PB-104 (MutedMicNotice.step): post when the recorder counted a new warning and none is open; take it away when the
/// mic is on again.
#[derive(Debug, PartialEq)]
pub enum MicStep {
    None,
    Post,
    Dismiss,
}

pub fn muted_mic_step(recording: bool, muted: bool, warn: i64, seen: i64, open: bool) -> MicStep {
    if !(recording && muted) {
        return if open { MicStep::Dismiss } else { MicStep::None };
    }
    if warn > seen && !open {
        MicStep::Post
    } else {
        MicStep::None
    }
}

pub fn now_s() -> f64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0)
}

// ---------------------------------------------------------------- the shell's side: state, surfaces, commands

use std::sync::Mutex;
use tauri::{AppHandle, Emitter, Manager};

/// The notice center of the running app.
#[derive(Default)]
pub struct State {
    pub center: Mutex<Center>,
    /// PB-104: the recorder's muted-mic count this app has acted on, and the open notice's id.
    pub mic: Mutex<(i64, Option<u64>)>,
    /// The open "tips stopped" notice of the call.
    pub tips: Mutex<Option<u64>>,
}

fn main_visible(app: &AppHandle) -> bool {
    app.get_webview_window("main").is_some_and(|w| w.is_visible().unwrap_or(false) && !w.is_minimized().unwrap_or(false))
}

fn tips_open(app: &AppHandle) -> bool {
    app.get_webview_window("tips").is_some_and(|w| w.is_visible().unwrap_or(false))
}

/// A notice from anywhere in the shell. Shown where the PM looks now (NoticeRules.surface).
pub fn post(app: &AppHandle, text: &str, level: Level, act: Option<(Act, String)>) -> u64 {
    let shown = tips_open(app) || main_visible(app);
    let id = app.state::<State>().center.lock().map(|mut c| c.post(text, level, act, now_s(), shown)).unwrap_or(0);
    if let Ok(data) = crate::line::data_dir(&crate::line::current(), crate::line::appdata()) {
        crate::tips::log_window(&data, &format!("notice: {level:?} {}", text.chars().take(200).collect::<String>()));
    }
    changed(app);
    id
}

/// Every surface again: the tips page, the main window's banner, the tray's tooltip.
pub fn changed(app: &AppHandle) {
    let lang = crate::ui_lang();
    let st = app.state::<State>();
    let Ok(mut c) = st.center.lock() else { return };
    let now = now_s();
    if tips_open(app) || main_visible(app) {
        c.seen(now);
    }
    c.expire(now);
    let js = c.page_js(&lang);
    let view = json!({"notices": c.active(), "ask": c.ask.as_ref().filter(|a| a.place == "window")});
    let unread = c.unread();
    drop(c);
    if app.get_webview_window("tips").is_some() {
        app.state::<crate::TipsPage>().push(app, js);
    }
    let _ = app.emit("pn://notices", view);
    if let Some(tray) = app.tray_by_id("pn-tray") {
        let product = crate::line::current().product_name;
        let tip = match unread {
            Some(_) => format!("{product}: {}", texts(&lang).waiting),
            None => product,
        };
        let _ = tray.set_tooltip(Some(tip));
    }
}

/// Info notices leave 8 s after they were seen: a slow timer for the whole app.
pub fn start_timer(app: AppHandle) {
    std::thread::spawn(move || loop {
        std::thread::sleep(std::time::Duration::from_secs(2));
        let st = app.state::<State>();
        let due = st.center.lock().map(|c| c.items.iter().any(|n| !n.dismissed && n.level == Level::Info && n.shown_at.is_some())).unwrap_or(false);
        if due {
            changed(&app);
        }
    });
}

/// End the call? where it was asked ("tips" or "window").
pub fn ask_end_call(app: &AppHandle, place: &str) {
    let lang = crate::ui_lang();
    let t = texts(&lang);
    let old = app.state::<State>().center.lock().map(|mut c| c.ask("end-call", place, t.end_q, t.end_info, end_call_buttons(&lang)).1).ok().flatten();
    if place == "window" {
        crate::show_main(app);
    }
    cancelled(app, old.as_deref());
    changed(app);
}

/// Quit during a call: asked in the main window; Quit goes on only after Stop and quit.
pub fn ask_quit(app: &AppHandle) {
    let lang = crate::ui_lang();
    let t = texts(&lang);
    let old = app.state::<State>().center.lock().map(|mut c| c.ask("quit", "window", t.quit_q, t.quit_info, quit_buttons(&lang)).1).ok().flatten();
    crate::show_main(app);
    cancelled(app, old.as_deref());
    changed(app);
}

fn cancelled(_app: &AppHandle, _kind: Option<&str>) {
    // Nothing waits on an answer on Windows: a replaced End the call? or Quit leaves everything as it was.
}

/// The call ended by itself: End the call? goes away.
pub fn call_ended(app: &AppHandle) {
    let gone = app.state::<State>().center.lock().map(|mut c| c.call_ended()).unwrap_or(false);
    if gone {
        changed(app);
    }
}

/// PB-104: the status of the running call, once a second: the muted-mic notice comes and goes with it.
pub fn feed_status(app: &AppHandle, s: &Value) {
    let recording = s.get("state").and_then(|v| v.as_str()) == Some("recording");
    let muted = s.get("mic").and_then(|v| v.as_str()) == Some("muted") || s.get("mic_muted_s").and_then(|v| v.as_i64()).unwrap_or(0) > 0;
    let warn = s.get("mic_muted_warn").and_then(|v| v.as_i64()).unwrap_or(0);
    let st = app.state::<State>();
    let (seen, open) = st.mic.lock().map(|m| (m.0, m.1)).unwrap_or((0, None));
    let is_open = open.is_some_and(|id| st.center.lock().map(|c| c.items.iter().any(|n| n.id == id && !n.dismissed)).unwrap_or(false));
    match muted_mic_step(recording, muted, warn, seen, is_open) {
        MicStep::Post => {
            let lang = crate::ui_lang();
            let t = texts(&lang);
            let id = post(app, t.mic_muted, Level::Warning, Some((Act::Unmute, t.unmute.into())));
            if let Ok(mut m) = st.mic.lock() {
                *m = (warn, Some(id));
            }
        }
        MicStep::Dismiss => {
            if let Some(id) = open {
                if let Ok(mut c) = st.center.lock() {
                    c.dismiss(id);
                }
            }
            if let Ok(mut m) = st.mic.lock() {
                m.1 = None;
            }
            changed(app);
        }
        MicStep::None => {
            if warn > seen && is_open {
                if let Ok(mut m) = st.mic.lock() {
                    m.0 = warn;
                }
            }
        }
    }
}

/// The tips engine is down for this call: one sentence with Try again (keeper.rs).
pub fn tips_stopped(app: &AppHandle, text: &str) {
    tips_back(app); // one at a time
    let id = post(app, text, Level::Error, Some((Act::RetryTips, texts(&crate::ui_lang()).try_again.into())));
    if let Ok(mut t) = app.state::<State>().tips.lock() {
        *t = Some(id);
    }
}

/// Tips run again, or the call ended: Try again has nothing to do any more.
pub fn tips_back(app: &AppHandle) {
    let st = app.state::<State>();
    let Some(id) = st.tips.lock().ok().and_then(|mut t| t.take()) else { return };
    let gone = st.center.lock().map(|mut c| c.dismiss(id)).unwrap_or(false);
    if gone {
        changed(app);
    }
}

fn act(app: &AppHandle, a: Act) -> Result<(), String> {
    match a {
        Act::Settings => {
            crate::show_main(app);
            let _ = app.emit("pn://goto", "settings");
            Ok(())
        }
        Act::SettingsAt(target) => {
            crate::show_main(app);
            let _ = app.emit("pn://goto", format!("settings:{target}"));
            Ok(())
        }
        Act::Folder(f) => crate::open_call(std::path::Path::new(&f), "folder"),
        Act::Unmute => {
            let data = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
            crate::tips::set_muted(&data, false)
        }
        Act::RetryNotes(f) => {
            let app = app.clone();
            let core = crate::sidecar::probe_here(app.state::<crate::Bundled>().0.clone())?;
            let data = crate::line::data_dir(&crate::line::current(), crate::line::appdata())?;
            let id = crate::line::current().credential_target;
            std::thread::spawn(move || crate::write_notes(&app, &core.python, &core.root, &data, &id, std::path::PathBuf::from(f)));
            Ok(())
        }
        Act::RetryTips => {
            crate::retry_tips(app);
            Ok(())
        }
        Act::CopyDiagnostics => {
            let _ = app.emit("pn://copy-diagnostics", ());
            Ok(())
        }
    }
}

/// The notices and the window's question, for a window that opens.
#[tauri::command]
pub fn pn_notices(app: AppHandle) -> Value {
    let st = app.state::<State>();
    let v = st.center.lock().map(|c| json!({"notices": c.active(), "ask": c.ask.as_ref().filter(|a| a.place == "window")})).unwrap_or(Value::Null);
    v
}

/// A notice's action ("act") or Close ("close"), from the main window or the tips page.
#[tauri::command]
pub fn pn_notice(app: AppHandle, id: String, item: String) -> Result<(), String> {
    let id: u64 = id.parse().map_err(|_| "unknown notice")?;
    let a = {
        let st = app.state::<State>();
        let mut c = st.center.lock().map_err(|_| "busy")?;
        if item == "act" {
            c.perform(id)
        } else {
            c.dismiss(id);
            None
        }
    };
    changed(&app);
    match a {
        Some(a) => act(&app, a),
        None => Ok(()),
    }
}

/// A button of the open question.
#[tauri::command]
pub fn pn_ask_answer(app: AppHandle, id: String, b: String) -> Result<(), String> {
    let id: u64 = id.parse().map_err(|_| "unknown question")?;
    let st = app.state::<State>();
    let (got, place) = {
        let mut c = st.center.lock().map_err(|_| "busy")?;
        let place = c.ask.as_ref().filter(|a| a.id == id).map(|a| a.place.clone()).unwrap_or_default();
        (c.answer(id, &b), place)
    };
    changed(&app);
    match got.as_ref().map(|(k, b)| (k.as_str(), b.as_str())) {
        Some(("end-call", "end")) => {
            crate::track_action(&app, "end_call", crate::analytics::ask_screen(&place)); // W15 (G7)
            let slot = app.state::<crate::Call>().0.clone();
            crate::end_call(slot, crate::call::STOP_GRACE)
        }
        Some(("quit", "quit")) => {
            crate::stop_core(&app);
            app.exit(0);
            Ok(())
        }
        _ => Ok(()),
    }
}

/// PB-452 (QA 27.12, 7): the page a "move interrupted" notice opens. Its text says "Settings > Projects", and a move
/// is continued from the project's own row there (the list of Settings > Projects, `projects.list` in
/// `win/app/src/settingspanes.ts`), not from the top of Settings and not from the default choice of Storage.
pub const MOVE_CUT_TARGET: &str = "projects.list";

#[cfg(test)]
mod tests {
    #[test]
    fn an_interrupted_move_opens_the_projects_list_the_text_names() {
        assert_eq!(super::MOVE_CUT_TARGET, "projects.list");
        for l in ["en", "uk"] {
            let t = super::texts(l);
            assert!(t.move_cut.contains("{project}"));
        }
    }

    use super::*;

    #[test]
    fn the_same_text_again_replaces_the_old_notice_within_two_minutes() {
        let mut c = Center::default();
        c.post("Disk is full", Level::Error, None, 0.0, false);
        c.post("Disk is full", Level::Error, None, 60.0, false);
        assert_eq!(c.active().len(), 1);
        c.post("Disk is full", Level::Error, None, 200.0, false);
        assert_eq!(c.active().len(), 2);
    }

    #[test]
    fn info_goes_by_itself_after_it_was_seen_a_warning_stays() {
        let mut c = Center::default();
        let i = c.post("Saved", Level::Info, None, 0.0, false);
        c.post("Check the mic", Level::Warning, None, 0.0, false);
        assert!(!c.expire(100.0), "not seen yet: it waits");
        assert_eq!(c.unread(), Some(Level::Warning));
        c.seen(100.0);
        assert_eq!(c.unread(), None);
        assert!(c.expire(108.5));
        assert_eq!(c.active().iter().map(|n| n.text.as_str()).collect::<Vec<_>>(), vec!["Check the mic"]);
        assert!(!c.dismiss(i));
    }

    #[test]
    fn only_twenty_are_kept_closed_ones_go_first() {
        let mut c = Center::default();
        for n in 0..25 {
            let id = c.post(&format!("n{n}"), Level::Warning, None, n as f64, false);
            if n < 3 {
                c.dismiss(id);
            }
        }
        assert_eq!(c.items.len(), HISTORY);
        assert!(c.items.iter().all(|n| !n.dismissed));
        assert_eq!(c.items[0].text, "n24");
    }

    #[test]
    fn an_action_closes_its_notice_and_says_what_to_do() {
        let mut c = Center::default();
        let id = c.post("x", Level::Error, Some((Act::RetryNotes("C:\\a.md".into()), "Try again".into())), 0.0, true);
        assert_eq!(c.perform(id), Some(Act::RetryNotes("C:\\a.md".into())));
        assert_eq!(c.perform(id), None);
        assert!(c.active().is_empty());
    }

    #[test]
    fn one_question_at_a_time_cancel_answers_nothing() {
        let mut c = Center::default();
        let (a, old) = c.ask("end-call", "tips", "End the call?", "", end_call_buttons("en"));
        assert_eq!(old, None);
        let (b, old) = c.ask("quit", "window", "A call is being recorded", "", quit_buttons("en"));
        assert_eq!(old.as_deref(), Some("end-call"));
        assert_eq!(c.answer(a, "end"), None, "the replaced question is gone");
        assert_eq!(c.answer(b, "quit"), Some(("quit".into(), "quit".into())));
        let (d, _) = c.ask("end-call", "tips", "End the call?", "", end_call_buttons("en"));
        assert_eq!(c.answer(d, "cancel"), None);
        assert!(c.ask.is_none());
        let (e, _) = c.ask("end-call", "tips", "End the call?", "", end_call_buttons("en"));
        assert_eq!(c.answer(e, "made-up"), None);
        c.ask("end-call", "tips", "End the call?", "", end_call_buttons("en"));
        assert!(c.call_ended());
    }

    #[test]
    fn a_settings_notice_names_its_page() {
        let mut c = Center::default();
        let id = c.post("x", Level::Warning, Some((Act::SettingsAt("ai.spend".into()), "Settings".into())), 0.0, true);
        assert_eq!(c.perform(id), Some(Act::SettingsAt("ai.spend".into())));
    }

    #[test]
    fn the_page_gets_the_newest_notice_and_the_tips_question() {
        let mut c = Center::default();
        assert!(c.page_js("en").contains("setNotice(null)") && c.page_js("en").contains("setAsk(null)"));
        c.post("old", Level::Warning, None, 0.0, true);
        c.post("new", Level::Error, Some((Act::Settings, "Settings".into())), 1.0, true);
        c.ask("end-call", "tips", "End the call?", "Recording stops", end_call_buttons("uk"));
        let js = c.page_js("uk");
        assert!(js.contains("\"text\":\"new\"") && js.contains("\"act\":\"Settings\"") && js.contains("\"close\":\"Закрити\""));
        assert!(js.contains("\"label\":\"Завершити дзвінок\"") && js.contains("\"role\":\"danger\""));
        c.ask("quit", "window", "q", "", quit_buttons("en"));
        assert!(c.page_js("en").contains("setAsk(null)"), "a window question is not drawn in the tips page");
    }

    #[test]
    fn the_muted_mic_notice_follows_the_recorders_count() {
        assert_eq!(muted_mic_step(true, true, 1, 0, false), MicStep::Post);
        assert_eq!(muted_mic_step(true, true, 2, 1, true), MicStep::None);
        assert_eq!(muted_mic_step(true, true, 1, 1, false), MicStep::None);
        assert_eq!(muted_mic_step(true, false, 3, 1, true), MicStep::Dismiss);
        assert_eq!(muted_mic_step(false, true, 3, 1, false), MicStep::None);
    }

    #[test]
    fn notices_carry_no_em_dash() {
        for l in ["en", "uk"] {
            let t = texts(l);
            for s in [t.end_info, t.mic_muted, t.notes_failed, t.no_ai, t.engine_failed, t.tips_stopped, t.recorder_stopped, t.shortcut_taken] {
                assert!(!s.contains('\u{2014}'));
            }
        }
    }
}
