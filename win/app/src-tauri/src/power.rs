//! W15 (parity H14a, PB-274): battery mode, the Mac's PowerWatch and BatteryMode. The power source comes from
//! `GetSystemPowerStatus`; a slow watcher sends `pn://power` when it changes, and the window's page timers
//! (`src/pagetimer.ts`) run 5 times slower on battery and not at all while the window is hidden. The tray's status line
//! slows the same way when no call runs. Windows has no per-process energy counter, so the call's energy is not shown.

use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;
use tauri::{AppHandle, Emitter};

static ON_BATTERY: AtomicBool = AtomicBool::new(false);

/// The page timers' slowdown on battery (BatteryMode.batterySlowdown).
pub const BATTERY_SLOWDOWN: u32 = 5;

/// ACLineStatus of SYSTEM_POWER_STATUS: 0 offline (battery), 1 online, 255 unknown (a desktop without a battery says 1).
pub fn battery_of(ac_line_status: u8) -> bool {
    ac_line_status == 0
}

#[cfg(windows)]
fn read() -> bool {
    use windows_sys::Win32::System::Power::{GetSystemPowerStatus, SYSTEM_POWER_STATUS};
    let mut s: SYSTEM_POWER_STATUS = unsafe { std::mem::zeroed() };
    if unsafe { GetSystemPowerStatus(&mut s) } == 0 {
        return false;
    }
    battery_of(s.ACLineStatus)
}

#[cfg(not(windows))]
fn read() -> bool {
    false
}

pub fn on_battery() -> bool {
    ON_BATTERY.load(Ordering::Relaxed)
}

/// An interval scaled for the power source: `base` on mains, `base` x 5 on battery.
pub fn scaled(base: Duration, battery: bool) -> Duration {
    if battery { base * BATTERY_SLOWDOWN } else { base }
}

/// Reads the power source now and every 20 s; a change goes to the window as `pn://power` {battery}.
pub fn watch(app: AppHandle) {
    ON_BATTERY.store(read(), Ordering::Relaxed);
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_secs(20));
        let now = read();
        if ON_BATTERY.swap(now, Ordering::Relaxed) != now {
            let _ = app.emit("pn://power", serde_json::json!({ "battery": now }));
        }
    });
}

#[tauri::command]
pub fn pn_power() -> serde_json::Value {
    serde_json::json!({ "battery": on_battery(), "slowdown": BATTERY_SLOWDOWN })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_a_battery_slows_the_timers() {
        assert!(battery_of(0));
        assert!(!battery_of(1) && !battery_of(255), "mains or unknown (a desktop) is not battery");
        assert_eq!(scaled(Duration::from_secs(10), true), Duration::from_secs(50));
        assert_eq!(scaled(Duration::from_secs(10), false), Duration::from_secs(10));
        let _ = read();
    }
}
