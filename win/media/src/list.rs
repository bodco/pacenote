//! The screens and windows a recording can take (RecTargets on the Mac): the monitors, and the normal on-screen windows
//! of other apps that are large enough to be a call. Pacenote's own windows are left out (its process and the ids in
//! --exclude-pid).

use crate::json_str;
use windows::core::{BOOL, PWSTR};
use windows::Win32::Foundation::{CloseHandle, HWND, LPARAM, RECT};
use windows::Win32::Graphics::Dwm::{DwmGetWindowAttribute, DWMWA_CLOAKED, DWMWA_EXTENDED_FRAME_BOUNDS};
use windows::Win32::Graphics::Gdi::{EnumDisplayMonitors, GetMonitorInfoW, HDC, HMONITOR, MONITORINFO, MONITORINFOEXW};
use windows::Win32::System::Threading::{OpenProcess, QueryFullProcessImageNameW, PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION};
use windows::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GetAncestor, GetWindow, GetWindowLongW, GetWindowTextW, GetWindowThreadProcessId, IsIconic, IsWindowVisible,
    GA_ROOT, GWL_EXSTYLE, GW_OWNER, WS_EX_TOOLWINDOW,
};

#[derive(Debug, Clone)]
pub struct Display {
    pub id: String,
    pub monitor: isize,
    pub primary: bool,
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

#[derive(Debug, Clone)]
pub struct Window {
    pub hwnd: isize,
    pub pid: u32,
    pub exe: String,
    pub app: String,
    pub title: String,
    pub w: i32,
    pub h: i32,
}

fn wide(s: &[u16]) -> String {
    let n = s.iter().position(|&c| c == 0).unwrap_or(s.len());
    String::from_utf16_lossy(&s[..n])
}

unsafe extern "system" fn on_monitor(m: HMONITOR, _: HDC, _: *mut RECT, data: LPARAM) -> BOOL {
    let out = &mut *(data.0 as *mut Vec<Display>);
    let mut mi = MONITORINFOEXW::default();
    mi.monitorInfo.cbSize = std::mem::size_of::<MONITORINFOEXW>() as u32;
    if GetMonitorInfoW(m, &mut mi as *mut _ as *mut MONITORINFO).as_bool() {
        let r = mi.monitorInfo.rcMonitor;
        out.push(Display {
            id: wide(&mi.szDevice),
            monitor: m.0 as isize,
            primary: mi.monitorInfo.dwFlags & 1 != 0,
            x: r.left,
            y: r.top,
            w: r.right - r.left,
            h: r.bottom - r.top,
        });
    }
    BOOL(1)
}

pub fn displays() -> Vec<Display> {
    let mut out: Vec<Display> = vec![];
    unsafe {
        let _ = EnumDisplayMonitors(None, None, Some(on_monitor), LPARAM(&mut out as *mut _ as isize));
    }
    out.sort_by_key(|d| (!d.primary, d.x, d.y));
    out
}

/// The display a setting names ("" or "display:" the primary one; a display that is gone falls back to it).
pub fn display_for(id: &str) -> Option<Display> {
    let list = displays();
    let want = id.strip_prefix("display:").unwrap_or(id);
    list.iter().find(|d| !want.is_empty() && d.id == want).or_else(|| list.iter().find(|d| d.primary)).or(list.first()).cloned()
}

pub fn exe_of(pid: u32) -> String {
    unsafe {
        let Ok(h) = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) else { return String::new() };
        let mut buf = [0u16; 1024];
        let mut n = buf.len() as u32;
        let ok = QueryFullProcessImageNameW(h, PROCESS_NAME_WIN32, PWSTR(buf.as_mut_ptr()), &mut n).is_ok();
        let _ = CloseHandle(h);
        if ok {
            String::from_utf16_lossy(&buf[..n as usize])
        } else {
            String::new()
        }
    }
}

/// A readable app name for an exe (the picker shows it; the rest keep the file name).
pub fn app_name(exe: &str) -> String {
    let file = exe.rsplit(['\\', '/']).next().unwrap_or(exe);
    let stem = file.strip_suffix(".exe").or_else(|| file.strip_suffix(".EXE")).unwrap_or(file);
    match stem.to_ascii_lowercase().as_str() {
        "zoom" => "Zoom".into(),
        "ms-teams" | "teams" => "Microsoft Teams".into(),
        "chrome" => "Google Chrome".into(),
        "msedge" => "Microsoft Edge".into(),
        "firefox" => "Firefox".into(),
        "slack" => "Slack".into(),
        "discord" => "Discord".into(),
        "webex" | "ciscocollabhost" => "Webex".into(),
        "powerpnt" => "PowerPoint".into(),
        _ => stem.to_string(),
    }
}

struct Ctx {
    out: Vec<Window>,
    skip: Vec<u32>,
}

unsafe extern "system" fn on_window(h: HWND, data: LPARAM) -> BOOL {
    let c = &mut *(data.0 as *mut Ctx);
    if !IsWindowVisible(h).as_bool() || IsIconic(h).as_bool() || GetAncestor(h, GA_ROOT) != h {
        return BOOL(1);
    }
    if GetWindow(h, GW_OWNER).is_ok_and(|o| !o.is_invalid()) {
        return BOOL(1);
    }
    if (GetWindowLongW(h, GWL_EXSTYLE) as u32) & WS_EX_TOOLWINDOW.0 != 0 {
        return BOOL(1);
    }
    let mut cloaked = 0u32;
    if DwmGetWindowAttribute(h, DWMWA_CLOAKED, &mut cloaked as *mut _ as *mut _, 4).is_ok() && cloaked != 0 {
        return BOOL(1);
    }
    let mut t = [0u16; 512];
    let n = GetWindowTextW(h, &mut t);
    if n <= 0 {
        return BOOL(1);
    }
    let mut r = RECT::default();
    if DwmGetWindowAttribute(h, DWMWA_EXTENDED_FRAME_BOUNDS, &mut r as *mut _ as *mut _, std::mem::size_of::<RECT>() as u32).is_err() {
        return BOOL(1);
    }
    let (w, hh) = (r.right - r.left, r.bottom - r.top);
    if w < 200 || hh < 120 {
        return BOOL(1);
    }
    let mut pid = 0u32;
    GetWindowThreadProcessId(h, Some(&mut pid));
    if c.skip.contains(&pid) {
        return BOOL(1);
    }
    let exe = exe_of(pid);
    c.out.push(Window { hwnd: h.0 as isize, pid, app: app_name(&exe), exe, title: String::from_utf16_lossy(&t[..n as usize]), w, h: hh });
    BOOL(1)
}

pub fn windows(exclude: &[u32]) -> Vec<Window> {
    let mut c = Ctx { out: vec![], skip: exclude.to_vec() };
    c.skip.push(std::process::id());
    unsafe {
        let _ = EnumWindows(Some(on_window), LPARAM(&mut c as *mut _ as isize));
    }
    c.out
}

pub fn json(ds: &[Display], ws: &[Window]) -> String {
    let d: Vec<String> = ds
        .iter()
        .enumerate()
        .map(|(i, d)| {
            format!(
                "{{\"id\":{},\"name\":{},\"primary\":{},\"width\":{},\"height\":{},\"x\":{},\"y\":{}}}",
                json_str(&d.id),
                json_str(&format!("Display {}", i + 1)),
                d.primary,
                d.w,
                d.h,
                d.x,
                d.y
            )
        })
        .collect();
    let w: Vec<String> = ws
        .iter()
        .map(|w| {
            format!(
                "{{\"hwnd\":{},\"pid\":{},\"exe\":{},\"app\":{},\"title\":{},\"width\":{},\"height\":{}}}",
                w.hwnd,
                w.pid,
                json_str(&w.exe),
                json_str(&w.app),
                json_str(&w.title),
                w.w,
                w.h
            )
        })
        .collect();
    format!("{{\"ok\":true,\"displays\":[{}],\"windows\":[{}]}}", d.join(","), w.join(","))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn app_names_are_readable() {
        assert_eq!(app_name("C:\\Users\\Mike\\AppData\\Roaming\\Zoom\\bin\\Zoom.exe"), "Zoom");
        assert_eq!(app_name("C:\\Program Files\\WindowsApps\\MSTeams\\ms-teams.exe"), "Microsoft Teams");
        assert_eq!(app_name("notepad.exe"), "notepad");
        assert_eq!(app_name(""), "");
    }

    #[test]
    #[ignore]
    fn real_list_has_the_primary_display() {
        let d = displays();
        println!("{}", json(&d, &windows(&[])));
        assert!(d.iter().any(|d| d.primary));
    }
}
