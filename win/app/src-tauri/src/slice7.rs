//! W14, slice 7 in the shell: the call's recording (rec.rs), Sales and presentation calls (modes.rs). The window's
//! commands, the hooks the call's loop calls (start, end) and the `pnrec` scheme that plays a recording in Pacenote's
//! own window. Kept apart from lib.rs so the other slices' work there merges cleanly.

use crate::{calls, line, modes, rec, secret, tips};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::Ordering;
use std::sync::{Arc, Mutex, OnceLock};
use tauri::{AppHandle, Emitter, Manager, State};

use super::{Bundled, TipsPage};

static REC: OnceLock<rec::Shared> = OnceLock::new();
static NOTIFY: OnceLock<rec::Notify> = OnceLock::new();
static LIVE: Mutex<Option<LiveInfo>> = Mutex::new(None);
static FOLLOW: Mutex<Option<modes::Follow>> = Mutex::new(None);
/// The parts the window may play: "<n>" of the pnrec URL to the file (filled by pn_call_recording only).
static PLAYABLE: OnceLock<Mutex<HashMap<String, PathBuf>>> = OnceLock::new();

struct LiveInfo {
    md: String,
    deck_json: PathBuf,
    started: std::time::Instant,
    planned_min: Option<u64>,
    uk: bool,
}

fn shared() -> &'static rec::Shared {
    REC.get_or_init(rec::new)
}

fn notify() -> rec::Notify {
    NOTIFY.get().cloned().unwrap_or_else(|| Arc::new(|_: &rec::RecView| {}))
}

fn push(app: &AppHandle, js: String) {
    app.state::<TipsPage>().push(app, js);
}

/// Every change of the recording: the tips page, the main window, and Pacenote's windows out of a screen recording.
pub fn init(app: &AppHandle) {
    let a = app.clone();
    let _ = NOTIFY.set(Arc::new(move |v: &rec::RecView| {
        push(&a, rec::page_js(v));
        let _ = a.emit("pn://rec", v.clone());
        let hide = v.busy() && v.kind == "video";
        if let Some(w) = a.get_webview_window("main") {
            let _ = w.set_content_protected(hide);
        }
    }));
}

fn sh_str(req: &Value, k: &str) -> String {
    req.get(k).and_then(|v| v.as_str()).unwrap_or("").to_string()
}

/// The first status that names the call's files: the prepared talk becomes the call's, the recording starts as Start
/// call asked, the consent goes out, and a presentation follows PowerPoint.
pub fn call_started(app: &AppHandle, data: &Path, req: &Value, s: &Value, python: &Path, core: &Path) {
    let md = sh_str(s, "file");
    let uk = sh_str(req, "ui_lang") == "uk";
    let stem = md.strip_suffix(".md").unwrap_or(&md).to_string();
    let mut deck_json = PathBuf::from(format!("{stem}.deck.json"));
    if let Some(id) = req.get("deck").and_then(|v| v.as_str()) {
        if let Ok(base) = modes::talk_base(data, id) {
            match rec::run_json(modes::deck_adopt(python, core, data, &base, &md)) {
                Ok(v) => {
                    if let Some(p) = v["files"][".deck.json"].as_str() {
                        deck_json = PathBuf::from(p);
                    }
                }
                Err(e) => tips::log_window(data, &format!("talk not taken into the call: {e}")),
            }
        }
    }
    if let Ok(mut g) = LIVE.lock() {
        *g = Some(LiveInfo { md: md.clone(), deck_json: deck_json.clone(), started: std::time::Instant::now(),
                             planned_min: req.get("planned_min").and_then(|v| v.as_u64()), uk });
    }
    let env = rec::Env {
        python: python.to_path_buf(), core: core.to_path_buf(), data: data.to_path_buf(), transcript: md,
        tips_file: sh_str(s, "tips_file"), title: sh_str(req, "title"), project: sh_str(req, "project_dir"),
        mic_device: req.get("mic_device").and_then(|v| v.as_str()).unwrap_or("default").to_string(), uk,
    };
    let n = notify();
    rec::begin(shared(), env, &n);
    let kind = sh_str(req, "recording");
    let (src, label) = (sh_str(req, "rec_source"), sh_str(req, "rec_label"));
    let (app2, data2) = (app.clone(), data.to_path_buf());
    std::thread::spawn(move || {
        if kind == "audio" || kind == "video" {
            match rec::start(shared(), &kind, &src, &label, &n) {
                Ok(true) => {}
                Ok(false) => pick(&app2, &kind),
                Err(e) => {
                    tips::log_window(&data2, &format!("recording not started: {e}"));
                    push(&app2, toast(&e));
                }
            }
        }
        rec::consent(shared());
    });
    if req.get("call_type").and_then(|v| v.as_str()) == Some("presentation") {
        let a = app.clone();
        let f = modes::Follow::start(data, deck_json, Arc::new(move |js| push(&a, js)));
        if let Ok(mut g) = FOLLOW.lock() {
            *g = f;
        }
    }
}

fn toast(s: &str) -> String {
    format!("window.toastMsg && window.toastMsg({})", json!(s))
}

/// The window choice the core asks for: the main window shows the picker (A19).
fn pick(app: &AppHandle, kind: &str) {
    super::show_main(app);
    let _ = app.emit("pn://rec-pick", json!({"kind": kind}));
}

/// End call was asked: the recording's part is saved at once (the recorder may take a while to drain).
pub fn call_ending() {
    let _ = rec::send(shared(), "stop", &notify());
}

/// The recorder has exited: the part is finished, the follow ends.
pub fn call_ended() {
    rec::stop_and_wait(shared(), &notify());
    if let Ok(mut g) = FOLLOW.lock() {
        if let Some(mut f) = g.take() {
            f.end();
        }
    }
    if let Ok(mut g) = LIVE.lock() {
        *g = None;
    }
}

pub fn muted(on: bool) {
    let _ = rec::send(shared(), if on { "mic off" } else { "mic on" }, &notify());
}

/// The tips page's slice 7 actions.
pub fn action(app: &AppHandle, data: &Path, a: tips::Action) -> Result<(), String> {
    let n = notify();
    match a {
        tips::Action::Rec(m) => match rec::ask(&m) {
            rec::Ask::Start(kind) => {
                let app2 = app.clone();
                std::thread::spawn(move || match rec::start(shared(), &kind, "", "", &notify()) {
                    Ok(false) => pick(&app2, &kind),
                    Err(e) => push(&app2, toast(&e)),
                    Ok(true) => {}
                });
                Ok(())
            }
            rec::Ask::Pause => rec::send(shared(), "pause", &n),
            rec::Ask::Resume => rec::send(shared(), "resume", &n),
            rec::Ask::Stop => rec::send(shared(), "stop", &n),
            rec::Ask::Source => {
                super::show_main(app);
                let _ = app.emit("pn://rec-pick", json!({"kind": "video", "change": true}));
                Ok(())
            }
            rec::Ask::Settings => {
                super::show_main(app);
                let _ = app.emit("pn://open", json!({"to": "recording"}));
                Ok(())
            }
            rec::Ask::Ignore => Ok(()),
        },
        tips::Action::Presenting(on) => {
            if on {
                if let Some(js) = LIVE.lock().ok().and_then(|g| g.as_ref().and_then(|l| modes::thumbs_js(&l.deck_json))) {
                    push(app, js);
                }
            }
            Ok(())
        }
        tips::Action::StopFollow => {
            if let Ok(g) = FOLLOW.lock() {
                if let Some(f) = g.as_ref() {
                    f.stopped.store(true, Ordering::SeqCst);
                }
            }
            push(app, "window.LiveTips && LiveTips.setFollow(null)".into());
            Ok(())
        }
        tips::Action::AttachDeck => {
            let (app2, data2) = (app.clone(), data.to_path_buf());
            let bundled = app.state::<Bundled>().0.clone();
            std::thread::spawn(move || {
                if let Err(e) = attach_live(&app2, &data2, bundled) {
                    tips::log_window(&data2, &format!("deck not attached: {e}"));
                    push(&app2, toast(&e));
                }
            });
            Ok(())
        }
        _ => Ok(()),
    }
}

/// Attach presentation during the call (SlideSync.attachDeckLive): a plain talk over the minutes left, written as
/// the call's <stem>.slides.json; the recorder picks it up by itself.
fn attach_live(app: &AppHandle, data: &Path, bundled: Option<PathBuf>) -> Result<(), String> {
    let (md, left, uk) = {
        let g = LIVE.lock().map_err(|_| "busy")?;
        let l = g.as_ref().ok_or("No call is running")?;
        (l.md.clone(), modes::minutes_left(l.planned_min, l.started.elapsed().as_secs()), l.uk)
    };
    let Some(file) = modes::pick_deck(if uk { "Презентація для дзвінка" } else { "Presentation for the call" }) else { return Ok(()) };
    let core = crate::sidecar::probe_here(bundled)?;
    let info = rec::run_json(modes::deck_read(&core.python, &core.root, data, &file))?;
    let id = info["id"].as_str().ok_or("unreadable")?.to_string();
    let deck = modes::talk_base(data, &id)?.with_file_name("deck.json");
    let stem = md.strip_suffix(".md").unwrap_or(&md).to_string();
    let mut c = std::process::Command::new(&core.python);
    c.args(["-m", "livetips_m0.deck", "talk", "--deck"]).arg(&deck).args(["--stem", &stem, "--minutes", &left.to_string()])
        .current_dir(core.root.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    let out = rec::run_json(c)?;
    let deck_json = PathBuf::from(format!("{}.deck.json", out["slides_json"].as_str().unwrap_or("").trim_end_matches(".slides.json")));
    modes::thumbs(data, &file, &modes::decks_dir(data).join(&id));
    if let Ok(mut g) = LIVE.lock() {
        if let Some(l) = g.as_mut() {
            l.deck_json = deck_json.clone();
        }
    }
    if let Some(js) = modes::thumbs_js(&deck_json) {
        push(app, js);
    }
    Ok(())
}

fn ctx(bundled: &Bundled) -> Result<(crate::sidecar::Core, PathBuf), String> {
    super::core_and_data(bundled)
}

async fn off<F>(f: F) -> Result<Value, String>
where
    F: FnOnce() -> Result<Value, String> + Send + 'static,
{
    tauri::async_runtime::spawn_blocking(f).await.map_err(|e| e.to_string())?
}

// ---------- recording commands ----------

/// Settings > Call recording: read, or change some fields (the core keeps every other one).
#[tauri::command]
pub(crate) async fn pn_rec_settings(bundled: State<'_, Bundled>, change: Option<Value>) -> Result<Value, String> {
    let (core, data) = ctx(&bundled)?;
    off(move || rec::settings(&core.python, &core.root, &data, change.as_ref())).await
}

/// The picker's screens and windows, the call's window marked as `best`.
#[tauri::command]
pub(crate) async fn pn_rec_sources(bundled: State<'_, Bundled>) -> Result<Value, String> {
    let (core, data) = ctx(&bundled)?;
    off(move || rec::sources(&core.python, &core.root, &data)).await
}

#[tauri::command]
pub(crate) async fn pn_rec_thumb(bundled: State<'_, Bundled>, source: String) -> Result<Value, String> {
    let (_, data) = ctx(&bundled)?;
    if !(source.starts_with("window:") || source.starts_with("display:")) {
        return Err("Unknown source".into());
    }
    off(move || rec::media_json(&data, &["thumb", "--source", &source, "--width", "240"])).await
}

/// The picker's answer during a call: the part starts from that source (or the source of the running part changes).
#[tauri::command]
pub(crate) async fn pn_rec_choose(kind: String, source: String, label: String) -> Result<Value, String> {
    if !(source.starts_with("window:") || source.starts_with("display:")) {
        return Err("Unknown source".into());
    }
    off(move || {
        let on = shared().lock().map(|g| g.view.on()).unwrap_or(false);
        if on {
            rec::send(shared(), &format!("source {source}"), &notify())?;
            return Ok(json!({"ok": true}));
        }
        rec::start(shared(), if kind == "audio" { "audio" } else { "video" }, &source, &label, &notify())?;
        Ok(json!({"ok": true}))
    })
    .await
}

#[tauri::command]
pub(crate) fn pn_rec_cancel() {
    rec::cancel(shared(), &notify());
}

#[tauri::command]
pub(crate) fn pn_rec_state() -> rec::RecView {
    shared().lock().map(|g| g.view.clone()).unwrap_or_else(|_| rec::RecView::off())
}

/// The recording line of a call page: its parts, each with a URL the page's own player opens (never another app).
#[tauri::command]
pub(crate) async fn pn_call_recording(app: AppHandle, bundled: State<'_, Bundled>, id: String) -> Result<Value, String> {
    let md = calls::transcript(&super::project_dir(&app)?, &id)?;
    let (core, data) = ctx(&bundled)?;
    off(move || {
        let mut v = rec::run_json(rec::core_cmd(&core.python, &core.root, &data, &["show".into(), "--transcript".into(), md.display().to_string()]))?;
        let map = PLAYABLE.get_or_init(|| Mutex::new(HashMap::new()));
        if let (Some(parts), Ok(mut m)) = (v["parts"].as_array_mut(), map.lock()) {
            for p in parts.iter_mut() {
                let file = PathBuf::from(p["file"].as_str().unwrap_or(""));
                if p["exists"].as_bool() == Some(true) {
                    let key = format!("{}", m.len() + 1);
                    m.insert(key.clone(), file);
                    p["url"] = json!(format!("http://pnrec.localhost/{key}"));
                }
            }
        }
        Ok(v)
    })
    .await
}

/// G8 and A20a: a file a Team call page opened from the server, only when it is under `<data>\workspace\.open` (where
/// `livetips_m0.remote_open` puts a colleague's files). Anything else the page names is refused.
pub fn opened_file(data: &Path, path: &str) -> Option<PathBuf> {
    let base = data.join("workspace").join(".open").canonicalize().ok()?;
    let f = Path::new(path).canonicalize().ok()?;
    (f.starts_with(&base) && f != base && f.is_file()).then_some(f)
}

/// A20a: a colleague's recording plays in the page's own player over `pnrec`, never in another app (it would keep a copy).
#[tauri::command]
pub(crate) fn pn_play_opened(bundled: State<'_, Bundled>, path: String) -> Result<Value, String> {
    let (_, data) = ctx(&bundled)?;
    let f = opened_file(&data, &path).ok_or("not an opened file")?;
    let map = PLAYABLE.get_or_init(|| Mutex::new(HashMap::new()));
    let mut m = map.lock().map_err(|e| e.to_string())?;
    let key = format!("o{}", m.len() + 1);
    m.insert(key.clone(), f);
    Ok(json!({ "url": format!("http://pnrec.localhost/{key}") }))
}

/// A recording or another media file, by its extension (the Mac's RecordingPlayback.isMedia).
pub fn is_media(f: &Path) -> bool {
    let e = f.extension().and_then(|e| e.to_str()).unwrap_or("").to_ascii_lowercase();
    ["m4a", "mp4", "mp3", "wav", "webm", "mov", "aac", "ogg"].contains(&e.as_str())
}

/// The types an opened file may open in its default app. Its name comes from the server, so a colleague's client
/// chooses it: a script or a shortcut (.bat, .hta, .lnk, .exe) would run on one click, and our own download carries
/// no Mark of the Web, so Windows would not warn. Windows drops trailing dots and spaces, so the type is the last
/// extension after they are removed. No macro types (docm, xlsm, pptm).
pub(crate) fn safe_to_open(name: &str) -> bool {
    const OK: [&str; 12] = ["md", "txt", "json", "csv", "pdf", "png", "jpg", "jpeg", "docx", "pptx", "xlsx", "jsonl"];
    let base = name.rsplit(['/', '\\']).next().unwrap_or(name).trim_end_matches(['.', ' ']);
    if base.contains(':') {
        return false; // an alternate data stream
    }
    match base.rsplit_once('.') {
        Some((stem, ext)) if !stem.is_empty() => OK.contains(&ext.to_ascii_lowercase().as_str()),
        _ => false,
    }
}

#[cfg(test)]
mod open_tests {
    use super::safe_to_open;

    #[test]
    fn only_document_types_open_in_their_default_app() {
        for ok in ["notes.md", "C:\\data\\open\\p\\2026-12-23 weekly.app.md", "a.PDF", "deck.pptx", "x.json"] {
            assert!(safe_to_open(ok), "{ok}");
        }
        for bad in ["notes.md.bat", "a.HTA", "x.bat.", "y.cmd . .", "run.js", "s.lnk", "u.url", "p.exe", "m.docm",
                    "README", ".md", "a.txt:evil.exe", "C:\\open\\x.md\\evil.bat"] {
            assert!(!safe_to_open(bad), "{bad}");
        }
    }
}

/// G8: another opened file (the transcript, the notes) opens in its default app, as on the Mac.
#[tauri::command]
pub(crate) fn pn_open_opened(bundled: State<'_, Bundled>, path: String) -> Result<(), String> {
    let (_, data) = ctx(&bundled)?;
    let f = opened_file(&data, &path).ok_or("not an opened file")?;
    if is_media(&f) {
        return Err("a recording plays in Pacenote".into());
    }
    if !safe_to_open(&f.to_string_lossy()) {
        return Err("unsafe_type".into());
    }
    std::process::Command::new("explorer.exe").arg(&f).spawn().map(|_| ()).map_err(|e| e.to_string())
}

/// `pnrec://<n>`: a part named by pn_call_recording, in byte ranges (the media element seeks with them).
pub fn protocol(req: &tauri::http::Request<Vec<u8>>) -> tauri::http::Response<Vec<u8>> {
    let key = req.uri().path().trim_matches('/').to_string();
    let file = PLAYABLE.get().and_then(|m| m.lock().ok().and_then(|m| m.get(&key).cloned()));
    let range = req.headers().get("range").and_then(|v| v.to_str().ok());
    let (status, ty, cr, body) = match file {
        Some(f) => rec::serve(&f, range),
        None => (404, "text/plain", None, b"not found".to_vec()),
    };
    let mut b = tauri::http::Response::builder().status(status).header("Content-Type", ty).header("Accept-Ranges", "bytes");
    if let Some(cr) = cr {
        b = b.header("Content-Range", cr);
    }
    b.body(body).unwrap_or_default()
}

// ---------- presentation and rehearsal commands ----------

/// Choose a deck (the Windows file dialog) and read it: slides, notes, the deck's id; the slide pictures through
/// PowerPoint when it is installed. Null when the dialog was cancelled.
#[tauri::command]
pub(crate) async fn pn_deck_pick(bundled: State<'_, Bundled>, title: String) -> Result<Value, String> {
    let (core, data) = ctx(&bundled)?;
    off(move || {
        let Some(file) = modes::pick_deck(&title) else { return Ok(Value::Null) };
        let mut info = rec::run_json(modes::deck_read(&core.python, &core.root, &data, &file))?;
        let id = info["id"].as_str().unwrap_or("").to_string();
        info["thumbs"] = json!(modes::thumbs(&data, &file, &modes::decks_dir(&data).join(&id)));
        Ok(info)
    })
    .await
}

/// The plain talk of a deck (Start call > Presentation): times over the minutes, owners and speakers.
#[tauri::command]
pub(crate) async fn pn_deck_talk(bundled: State<'_, Bundled>, id: String, minutes: u32, qa: u32, owners: Vec<String>, speakers: Vec<String>) -> Result<Value, String> {
    let (core, data) = ctx(&bundled)?;
    off(move || rec::run_json(modes::deck_talk(&core.python, &core.root, &data, &id, minutes, qa, &owners, &speakers)?)).await
}

/// Your talk: show, edit one slide (time, text, owner), the rehearsal's result and its proposal applied.
#[tauri::command]
pub(crate) async fn pn_talk(bundled: State<'_, Bundled>, id: String, cmd: String, n: Option<u32>, set: Option<Value>, actual: Option<Value>, scored: Option<Value>, overall: Option<String>, proposal: Option<Value>) -> Result<Value, String> {
    let (core, data) = ctx(&bundled)?;
    off(move || {
        let mut extra: Vec<(&str, String)> = vec![];
        if let Some(n) = n {
            extra.push(("--n", n.to_string()));
        }
        if let Some(s) = set {
            extra.push(("--set", s.to_string()));
        }
        if let Some(a) = actual {
            extra.push(("--actual", a.to_string()));
        }
        if let Some(s) = scored {
            extra.push(("--scored", s.to_string()));
        }
        if let Some(o) = overall {
            extra.push(("--overall", o));
        }
        if let Some(p) = proposal {
            extra.push(("--proposal", p.to_string()));
        }
        rec::run_json(modes::talk(&core.python, &core.root, &data, &id, &cmd, &extra)?)
    })
    .await
}

/// Rehearse: the hard questions, or the score of the written answers (Claude: the line's key, else Claude Code).
#[tauri::command]
pub(crate) async fn pn_rehearse(bundled: State<'_, Bundled>, id: String, cmd: String, lang: String, answers: Option<Value>, who: Option<String>) -> Result<Value, String> {
    let (core, data) = ctx(&bundled)?;
    let key = secret::get(&secret::target(&line::current().credential_target))?;
    if key.is_none() && tips::find_claude_cli(std::env::var_os("PATH")).is_none() {
        return Err("Add a Claude key in Settings, or install Claude Code".into());
    }
    off(move || {
        let tmp = data.join("state").join("rehearse-answers.json");
        let a = match answers {
            Some(a) => {
                std::fs::write(&tmp, a.to_string()).map_err(|e| e.to_string())?;
                Some(tmp.as_path())
            }
            None => None,
        };
        let r = rec::run_json(modes::rehearse(&core.python, &core.root, &data, &id, &cmd, &lang, a, who.as_deref().unwrap_or(""), key.as_deref())?);
        let _ = std::fs::remove_file(&tmp);
        r
    })
    .await
}

// ---------- Sales commands ----------

/// The qualification methods Start call offers (rules/sales.yaml through the core).
#[tauri::command]
pub(crate) async fn pn_sales_methods(bundled: State<'_, Bundled>, lang: String) -> Result<Value, String> {
    let (core, data) = ctx(&bundled)?;
    off(move || {
        let child = modes::sales_methods(&core.python, &core.root, &data, &lang).spawn().map_err(|e| e.to_string())?;
        let _ = crate::job::adopt(&child);
        let o = child.wait_with_output().map_err(|e| e.to_string())?;
        modes::any_json(&String::from_utf8_lossy(&o.stdout))
    })
    .await
}

/// Answer cards of the calls' folder (pacenote/answer-cards.md): list, save all, add one.
#[tauri::command]
pub(crate) async fn pn_cards(app: AppHandle, bundled: State<'_, Bundled>, cmd: String, cards: Option<Value>, card: Option<Value>) -> Result<Value, String> {
    let root = super::project_dir(&app)?;
    let (core, data) = ctx(&bundled)?;
    off(move || {
        let mut extra: Vec<(&str, String)> = vec![("--root", root.display().to_string())];
        let tmp = data.join("state").join("answer-cards.json");
        if cmd == "save" {
            std::fs::write(&tmp, cards.unwrap_or(json!([])).to_string()).map_err(|e| e.to_string())?;
            extra.push(("--cards", tmp.display().to_string()));
        }
        if cmd == "add" {
            extra.push(("--card", card.unwrap_or(json!({})).to_string()));
        }
        if !matches!(cmd.as_str(), "list" | "save" | "add") {
            return Err("unknown cards command".into());
        }
        let r = rec::run_json(modes::cards(&core.python, &core.root, &data, &cmd, &extra)?);
        let _ = std::fs::remove_file(&tmp);
        r
    })
    .await
}

/// The Sales section of a call page (<stem>.sales.json), and a criterion corrected by hand (known, partly, open).
#[tauri::command]
pub(crate) async fn pn_call_sales(app: AppHandle, bundled: State<'_, Bundled>, id: String, key: Option<String>, state: Option<String>) -> Result<Value, String> {
    let md = calls::for_change(&super::project_dir(&app)?, &id, key.is_some())?; // G8 (M2): an opened copy is read only
    let (core, data) = ctx(&bundled)?;
    off(move || {
        let md = md.display().to_string();
        let c = match key {
            Some(k) => modes::cards(&core.python, &core.root, &data, "sales-fix", &[("--md", md), ("--key", k), ("--state", state.unwrap_or_default())])?,
            None => modes::cards(&core.python, &core.root, &data, "sales", &[("--md", md)])?,
        };
        rec::run_json(c)
    })
    .await
}

/// For a call that is running: whether recording is possible here (the helper installed) and the default of Settings.
#[tauri::command]
pub(crate) async fn pn_rec_ready(bundled: State<'_, Bundled>) -> Result<Value, String> {
    let (core, data) = ctx(&bundled)?;
    off(move || {
        let s = rec::settings(&core.python, &core.root, &data, None)?;
        Ok(json!({"helper": rec::pnmedia(&data).exists(), "default": s["default_for_call"], "settings": s["settings"]}))
    })
    .await
}

#[cfg(test)]
mod opened_tests {
    use super::{is_media, opened_file};

    #[test]
    fn only_a_file_under_the_open_folder_is_served() {
        let d = std::env::temp_dir().join(format!("pn-opened-{}", std::process::id()));
        let open = d.join("workspace").join(".open").join("call-7");
        std::fs::create_dir_all(&open).unwrap();
        std::fs::write(open.join("a.m4a"), b"x").unwrap();
        std::fs::write(d.join("workspace").join("own.md"), b"x").unwrap();
        assert!(opened_file(&d, open.join("a.m4a").to_str().unwrap()).is_some());
        assert!(opened_file(&d, d.join("workspace").join("own.md").to_str().unwrap()).is_none());
        assert!(opened_file(&d, open.join("..").join("..").join("own.md").to_str().unwrap()).is_none());
        assert!(opened_file(&d, open.to_str().unwrap()).is_none());
        assert!(opened_file(&d, open.join("missing.m4a").to_str().unwrap()).is_none());
        let _ = std::fs::remove_dir_all(&d);
        assert!(is_media(std::path::Path::new("x.M4A")) && !is_media(std::path::Path::new("x.md")));
    }
}
