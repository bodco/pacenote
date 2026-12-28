//! W15 (parity G2, PB-12 acceptance 9): "Ask for Windows Hello before the saved session", the Mac's Touch ID or Mac
//! password lock (PacenoteAccount.unlock, setSignInLock). The switch is kept in Credential Manager
//! (`<credentialTarget>/pacenote_signin_lock`, "1"), never sent anywhere; while it is on, the saved session is not
//! used until Windows Hello (face, fingerprint or PIN) says it is the owner of this PC, once per start of the app.
//! A new sign-in with a password, a code or Google is proof too.
use std::sync::atomic::{AtomicBool, Ordering};

static UNLOCKED: AtomicBool = AtomicBool::new(false);

pub fn lock_target(identifier: &str) -> String {
    format!("{identifier}/pacenote_signin_lock")
}

pub fn unlocked() -> bool {
    UNLOCKED.load(Ordering::SeqCst)
}

pub fn set_unlocked(v: bool) {
    UNLOCKED.store(v, Ordering::SeqCst);
    crate::signin::session_moved(); // PB-445: an unlocked session opens the sign-in gate
}

/// Whether the lock is on for this line (a read error counts as on: the session waits rather than opens).
pub fn lock_on(identifier: &str) -> bool {
    #[cfg(windows)]
    {
        !matches!(crate::secret::get(&lock_target(identifier)), Ok(None))
    }
    #[cfg(not(windows))]
    {
        let _ = identifier;
        false
    }
}

/// The account requests that use the saved session (everything but signing in, which replaces it, and signing out).
pub fn uses_session(op: &str) -> bool {
    !matches!(op, "methods" | "login" | "two_factor" | "register" | "verify" | "resend" | "forgot" | "reset" | "logout")
}

/// The saved session waits: the lock is on, it was not unlocked in this run, and there is a session to open.
pub fn waits(op: &str, on: bool, unlocked: bool, has_session: bool) -> bool {
    on && !unlocked && has_session && uses_session(op)
}

#[derive(Debug, PartialEq)]
pub enum Verdict {
    Verified,
    Cancelled,
    Unavailable,
    Failed(String),
}

/// Asks Windows Hello over the given window (IUserConsentVerifierInterop, so the prompt is in front of Pacenote).
/// Blocks until the person answers: call it off the main thread.
#[cfg(windows)]
pub fn verify(hwnd: isize, reason: &str) -> Verdict {
    use windows::core::{factory, HSTRING};
    use windows::Security::Credentials::UI::{UserConsentVerificationResult, UserConsentVerifier, UserConsentVerifierAvailability};
    use windows::Win32::Foundation::HWND;
    use windows::Win32::System::WinRT::IUserConsentVerifierInterop;
    let avail = match UserConsentVerifier::CheckAvailabilityAsync().and_then(|o| o.join()) {
        Ok(a) => a,
        Err(e) => return Verdict::Failed(e.message().to_string()),
    };
    if avail != UserConsentVerifierAvailability::Available {
        return Verdict::Unavailable;
    }
    let op: windows::core::Result<windows_future::IAsyncOperation<UserConsentVerificationResult>> = factory::<UserConsentVerifier, IUserConsentVerifierInterop>()
        .and_then(|i| unsafe { i.RequestVerificationForWindowAsync(HWND(hwnd as *mut core::ffi::c_void), &HSTRING::from(reason)) });
    match op.and_then(|o| o.join()) {
        Ok(UserConsentVerificationResult::Verified) => Verdict::Verified,
        Ok(UserConsentVerificationResult::Canceled) => Verdict::Cancelled,
        Ok(UserConsentVerificationResult::DeviceNotPresent) | Ok(UserConsentVerificationResult::NotConfiguredForUser) | Ok(UserConsentVerificationResult::DisabledByPolicy) => Verdict::Unavailable,
        Ok(r) => Verdict::Failed(format!("{r:?}")),
        Err(e) => Verdict::Failed(e.message().to_string()),
    }
}

#[cfg(not(windows))]
pub fn verify(_hwnd: isize, _reason: &str) -> Verdict {
    Verdict::Unavailable
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_saved_session_waits_only_for_the_requests_that_use_it() {
        assert!(waits("status", true, false, true));
        assert!(waits("console_handoff", true, false, true));
        assert!(waits("two_factor_setup", true, false, true));
        assert!(!waits("status", true, true, true), "unlocked in this run");
        assert!(!waits("status", false, false, true), "the lock is off");
        assert!(!waits("status", true, false, false), "nothing saved to open");
        for op in ["login", "two_factor", "register", "logout", "methods"] {
            assert!(!waits(op, true, false, true), "{op} signs in or out without the saved session");
        }
    }

    #[test]
    fn the_switch_has_its_own_credential() {
        assert_eq!(lock_target("pm.bodco.pacenote.dev"), "pm.bodco.pacenote.dev/pacenote_signin_lock");
    }
}
