//! The floating call strip (slice 1, row B8), the Windows counterpart of FloatingCallControls.swift: a low window
//! on top during a call with a grip to move it, the tips panel, pause, HELP NOW, the microphone and End. Like the tips
//! panel it is hidden from screen capture and out of the taskbar; unlike it, a click never takes the focus from the
//! meeting (WS_EX_NOACTIVATE, the Mac's nonactivatingPanel). Its place is the person's own while the strip is fully on
//! the displays; only an unreachable strip is pulled back (FloatingStripPlacement.swift, PB-137).

use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use tauri::{AppHandle, Manager, PhysicalPosition, WebviewUrl, WebviewWindowBuilder};

pub const LABEL: &str = "strip";
/// Logical size of the strip. The Mac's is a 52 pt column; Windows gives any window with a frame at least 136 px of
/// width (SM_CXMINTRACK), so here it is a 52 px row, which keeps it as small.
pub const WIDTH: f64 = 292.0;
pub const HEIGHT: f64 = 52.0;

/// A rectangle in physical pixels, y down (the Windows desktop).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Rect {
    pub x: f64,
    pub y: f64,
    pub w: f64,
    pub h: f64,
}

impl Rect {
    fn overlap(&self, o: &Rect) -> f64 {
        let w = (self.x + self.w).min(o.x + o.w) - self.x.max(o.x);
        let h = (self.y + self.h).min(o.y + o.h) - self.y.max(o.y);
        if w > 0.0 && h > 0.0 { w * h } else { 0.0 }
    }
}

/// FloatingStripPlacement.origin: the place to use for `frame`. `screens` are the displays' work areas, `main` the
/// primary one. Kept as it is while dragged or fully on the displays (also across two adjacent ones); partly off every
/// display, it is pulled onto the one it covers most (or the main one when it covers none).
pub fn origin(frame: Rect, screens: &[Rect], main: Option<Rect>, dragging: bool) -> (f64, f64) {
    if dragging {
        return (frame.x, frame.y);
    }
    let covered: f64 = screens.iter().map(|s| s.overlap(&frame)).sum();
    if covered >= frame.w * frame.h - 0.5 {
        return (frame.x, frame.y);
    }
    let best = screens
        .iter()
        .filter(|s| s.overlap(&frame) > 0.0)
        .max_by(|a, b| a.overlap(&frame).total_cmp(&b.overlap(&frame)))
        .copied();
    let Some(b) = best.or(main).or(screens.first().copied()) else { return (frame.x, frame.y) };
    (frame.x.max(b.x).min(b.x.max(b.x + b.w - frame.w)), frame.y.max(b.y).min(b.y.max(b.y + b.h - frame.h)))
}

/// True when the strip lies on the tips window and should be put back above it. Both are always on top, and the
/// strip never activates (WS_EX_NOACTIVATE), so a click into the tips window would otherwise leave it covered and its
/// buttons out of reach. The place stays the person's own; only the order changes, and never under the hand.
pub fn raise_over_tips(strip: Rect, tips: Option<Rect>, dragging: bool) -> bool {
    !dragging && tips.is_some_and(|t| t.overlap(&strip) > 0.0)
}

/// Where the strip first opens (logical pixels): left of the tips panel, at its top, so it covers no tip.
pub fn default_spot(work: &tauri::PhysicalRect<i32, u32>, scale: f64) -> (f64, f64) {
    let (px, py) = crate::tips::panel_spot(work, scale, 440.0 + 16.0);
    let s = if scale > 0.0 { scale } else { 1.0 };
    ((px - WIDTH - 8.0).max(work.position.x as f64 / s), py)
}

/// What the strip page shows (window.pnStrip): the call's state, tips paused, the microphone, language and keys.
pub fn view(status: Option<&Value>, muted: bool, lang: &str, keys: &crate::hotkeys::Keys) -> Value {
    let st = |k: &str| status.and_then(|s| s.get(k)).and_then(|v| v.as_str()).unwrap_or("").to_string();
    json!({
        "state": st("state"),
        "paused": st("tips_paused") == "on",
        "muted": muted,
        "canPause": st("state") == "recording" && !st("inbox_file").is_empty(),
        "lang": if lang == "uk" { "uk" } else { "en" },
        "keys": keys.display_json(),
    })
}

/// The inbox line of the strip's pause button: the opposite of the call's current pause (Mac: pauseTranscript).
pub fn pause_line(t: &str, status: &Value) -> Option<(PathBuf, String)> {
    if status.get("state").and_then(|v| v.as_str()) != Some("recording") {
        return None;
    }
    let inbox = status.get("inbox_file").and_then(|v| v.as_str()).filter(|s| !s.is_empty())?;
    let paused = status.get("tips_paused").and_then(|v| v.as_str()) == Some("on");
    Some((PathBuf::from(inbox), crate::tips::setting_line(t, "tips_paused", &json!(if paused { "off" } else { "on" }))))
}

fn place_file(data: &Path) -> PathBuf {
    data.join("state").join("strip.json")
}

/// The person's place for the strip (physical pixels), if it was moved before.
pub fn saved_place(data: &Path) -> Option<(i32, i32)> {
    let v: Value = serde_json::from_slice(&fs::read(place_file(data)).ok()?).ok()?;
    Some((v.get("x")?.as_i64()? as i32, v.get("y")?.as_i64()? as i32))
}

pub fn save_place(data: &Path, x: i32, y: i32) {
    let _ = fs::write(place_file(data), json!({"x": x, "y": y}).to_string());
}

/// The last state pushed to the page, so a tick sends nothing when nothing changed.
#[derive(Default)]
pub struct StripState {
    pub last: Mutex<Option<Value>>,
}

/// Opens (or shows again) the strip without taking the focus. Call it off the main thread (see pn_call_start).
pub fn open(app: &AppHandle, data: &Path) {
    if let Some(w) = app.get_webview_window(LABEL) {
        crate::show_quietly(&w);
        return;
    }
    let mut b = WebviewWindowBuilder::new(app, LABEL, WebviewUrl::App("strip.html".into()))
        .title("Pacenote call")
        .inner_size(WIDTH, HEIGHT)
        .resizable(false)
        .decorations(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .content_protected(true)
        .focused(false)
        .shadow(true);
    if saved_place(data).is_none() {
        let (x, y) = app.primary_monitor().ok().flatten().map(|m| default_spot(m.work_area(), m.scale_factor())).unwrap_or((40.0, 40.0));
        b = b.position(x, y);
    }
    match b.build() {
        Ok(w) => {
            if let Some((x, y)) = saved_place(data) {
                let _ = w.set_position(PhysicalPosition::new(x, y));
            }
            no_activate(&w);
        }
        Err(e) => crate::tips::log_window(data, &format!("call strip: {e}")),
    }
}

pub fn hide(app: &AppHandle) {
    if let Some(w) = app.get_webview_window(LABEL) {
        let _ = w.hide();
    }
    if let Some(s) = app.try_state::<StripState>() {
        if let Ok(mut l) = s.last.lock() {
            *l = None;
        }
    }
}

/// A click into the strip leaves the focus where it was (the meeting app keeps the keyboard).
fn no_activate(w: &tauri::WebviewWindow) {
    #[cfg(windows)]
    if let Ok(h) = w.hwnd() {
        use windows_sys::Win32::UI::WindowsAndMessaging::{GetWindowLongPtrW, SetWindowLongPtrW, GWL_EXSTYLE, WS_EX_NOACTIVATE};
        unsafe {
            let ex = GetWindowLongPtrW(h.0 as _, GWL_EXSTYLE);
            SetWindowLongPtrW(h.0 as _, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE as isize);
        }
    }
    #[cfg(not(windows))]
    let _ = w;
}

/// Puts the strip first among the always-on-top windows without taking the focus.
fn to_top(w: &tauri::WebviewWindow) {
    #[cfg(windows)]
    if let Ok(h) = w.hwnd() {
        use windows_sys::Win32::UI::WindowsAndMessaging::{SetWindowPos, HWND_TOPMOST, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOOWNERZORDER, SWP_NOSIZE};
        unsafe {
            SetWindowPos(h.0 as _, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER);
        }
    }
    #[cfg(not(windows))]
    let _ = w;
}

fn left_button_down() -> bool {
    #[cfg(windows)]
    unsafe {
        use windows_sys::Win32::UI::Input::KeyboardAndMouse::{GetAsyncKeyState, VK_LBUTTON};
        (GetAsyncKeyState(VK_LBUTTON as i32) as u16 & 0x8000) != 0
    }
    #[cfg(not(windows))]
    false
}

/// Every half second of a call: the state to the page when it changed, and the place checked against the displays.
pub fn tick(app: &AppHandle, data: &Path, status: Option<&Value>, lang: &str, keys: &crate::hotkeys::Keys) {
    let Some(w) = app.get_webview_window(LABEL) else { return };
    let muted = data.join("control").join("mic_muted").exists();
    push_view(app, &w, view(status, muted, lang, keys), false);
    let (Ok(pos), Ok(size)) = (w.outer_position(), w.outer_size()) else { return };
    let frame = Rect { x: pos.x as f64, y: pos.y as f64, w: size.width as f64, h: size.height as f64 };
    let r = |m: &tauri::Monitor| {
        let a = m.work_area();
        Rect { x: a.position.x as f64, y: a.position.y as f64, w: a.size.width as f64, h: a.size.height as f64 }
    };
    let screens: Vec<Rect> = app.available_monitors().map(|ms| ms.iter().map(r).collect()).unwrap_or_default();
    let main = app.primary_monitor().ok().flatten().map(|m| r(&m));
    let dragging = left_button_down();
    let (x, y) = origin(frame, &screens, main, dragging);
    if (x, y) != (frame.x, frame.y) {
        let _ = w.set_position(PhysicalPosition::new(x as i32, y as i32));
    }
    let tips = app.get_webview_window("tips").filter(|t| t.is_visible().unwrap_or(false)).and_then(|t| {
        let (p, z) = (t.outer_position().ok()?, t.outer_size().ok()?);
        Some(Rect { x: p.x as f64, y: p.y as f64, w: z.width as f64, h: z.height as f64 })
    });
    if raise_over_tips(Rect { x, y, ..frame }, tips, dragging) {
        to_top(&w);
    }
    // A place the person chose is kept for the next call (once the drag is over).
    let here = (x as i32, y as i32);
    if !dragging && saved_place(data) != Some(here) {
        save_place(data, here.0, here.1);
    }
}

/// Sends the view to the page (window.pnStrip); `force` after the page says it is ready.
pub fn push_view(app: &AppHandle, w: &tauri::WebviewWindow, v: Value, force: bool) {
    if let Some(s) = app.try_state::<StripState>() {
        if let Ok(mut last) = s.last.lock() {
            if !force && last.as_ref() == Some(&v) {
                return;
            }
            *last = Some(v.clone());
        }
    }
    let _ = w.eval(format!("window.pnStrip && window.pnStrip({v})"));
}

#[cfg(test)]
mod tests {
    use super::*;

    const A: Rect = Rect { x: 0.0, y: 0.0, w: 1920.0, h: 1040.0 };
    const B: Rect = Rect { x: 1920.0, y: 0.0, w: 1920.0, h: 1040.0 };

    fn f(x: f64, y: f64) -> Rect {
        Rect { x, y, w: 300.0, h: 52.0 }
    }

    #[test]
    fn the_persons_place_is_kept_while_the_strip_is_on_the_displays() {
        assert_eq!(origin(f(100.0, 200.0), &[A, B], Some(A), false), (100.0, 200.0));
        assert_eq!(origin(f(1800.0, 200.0), &[A, B], Some(A), false), (1800.0, 200.0), "across two adjacent displays");
        assert_eq!(origin(f(-30.0, 900.0), &[A], Some(A), true), (-30.0, 900.0), "never moved under the hand");
    }

    #[test]
    fn an_unreachable_strip_is_pulled_back() {
        assert_eq!(origin(f(1900.0, 1000.0), &[A], Some(A), false), (1620.0, 988.0), "past the right and bottom edges");
        assert_eq!(origin(f(-20.0, -10.0), &[A], Some(A), false), (0.0, 0.0));
        // a display was unplugged: the strip saved on it comes to the main one
        assert_eq!(origin(f(3000.0, 100.0), &[A], Some(A), false), (1620.0, 100.0));
        // partly on the second display, mostly: onto that one
        assert_eq!(origin(f(3700.0, 100.0), &[A, B], Some(A), false), (3540.0, 100.0));
        assert_eq!(origin(f(5.0, 5.0), &[], None, false), (5.0, 5.0), "no display known: left as it is");
    }

    #[test]
    fn a_strip_on_the_tips_window_is_kept_above_it() {
        let tips = Rect { x: 608.0, y: 40.0, w: 456.0, h: 900.0 };
        // QA 18.12: the strip saved at x=548 on a 1080 px screen, the tips panel at x=608: it must stay clickable
        assert!(raise_over_tips(f(548.0, 60.0), Some(tips), false));
        assert!(!raise_over_tips(f(100.0, 60.0), Some(tips), false), "apart: the z-order is left alone");
        assert!(!raise_over_tips(f(548.0, 60.0), None, false), "no tips window open");
        assert!(!raise_over_tips(f(548.0, 60.0), Some(tips), true), "never while dragged");
    }

    #[test]
    fn the_first_place_is_left_of_the_tips_panel() {
        let r = tauri::PhysicalRect { position: tauri::PhysicalPosition::new(0, 0), size: tauri::PhysicalSize::new(1920, 1040) };
        let (px, py) = crate::tips::panel_spot(&r, 1.0, 456.0);
        assert_eq!(default_spot(&r, 1.0), (px - WIDTH - 8.0, py));
        let tiny = tauri::PhysicalRect { position: tauri::PhysicalPosition::new(0, 0), size: tauri::PhysicalSize::new(400, 600) };
        assert_eq!(default_spot(&tiny, 1.0).0, 0.0);
    }

    #[test]
    fn the_view_follows_the_call() {
        let keys = crate::hotkeys::Keys::default();
        let s = json!({"state": "recording", "tips_paused": "on", "inbox_file": "C:/x/inbox.jsonl"});
        let v = view(Some(&s), true, "uk", &keys);
        assert_eq!((v["state"].as_str(), v["paused"].as_bool(), v["muted"].as_bool(), v["canPause"].as_bool()), (Some("recording"), Some(true), Some(true), Some(true)));
        assert_eq!(v["lang"], "uk");
        assert_eq!(v["keys"]["help"], "Ctrl+Alt+H");
        let v = view(Some(&json!({"state": "loading_model"})), false, "de", &keys);
        assert_eq!((v["paused"].as_bool(), v["canPause"].as_bool(), v["lang"].as_str()), (Some(false), Some(false), Some("en")));
        assert_eq!(view(None, false, "en", &keys)["state"], "");
    }

    #[test]
    fn pause_toggles_the_calls_pause_through_the_inbox() {
        let s = json!({"state": "recording", "tips_paused": "off", "inbox_file": "C:/x/inbox.jsonl"});
        let (p, l) = pause_line("10:31:40", &s).unwrap();
        assert_eq!(p, PathBuf::from("C:/x/inbox.jsonl"));
        assert_eq!(l, "{\"key\":\"tips_paused\",\"kind\":\"setting\",\"t\":\"10:31:40\",\"value\":\"on\"}");
        let (_, l) = pause_line("10:31:41", &json!({"state": "recording", "tips_paused": "on", "inbox_file": "i"})).unwrap();
        assert!(l.contains("\"value\":\"off\""));
        assert_eq!(pause_line("t", &json!({"state": "standby", "inbox_file": "i"})), None);
        assert_eq!(pause_line("t", &json!({"state": "recording", "inbox_file": ""})), None);
    }

    #[test]
    fn the_place_is_saved_in_the_lines_folder() {
        let d = std::env::temp_dir().join(format!("pn-strip-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(d.join("state")).unwrap();
        assert_eq!(saved_place(&d), None);
        save_place(&d, -1500, 220);
        assert_eq!(saved_place(&d), Some((-1500, 220)));
        let _ = fs::remove_dir_all(&d);
    }
}
