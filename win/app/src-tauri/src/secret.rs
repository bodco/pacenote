//! The Claude key in Windows Credential Manager (W4 step 7), the counterpart of SecretStore (Keychain) on the Mac:
//! one generic credential per line, `<credentialTarget>/claude_api` (win/lines), for this user on this computer. The key leaves it only
//! into the environment of the tips engine (CLAUDE_API); it is never written to a file, a log or the page.

#[cfg(windows)]
mod win {
    use windows_sys::Win32::Foundation::{GetLastError, ERROR_NOT_FOUND};
    use windows_sys::Win32::Security::Credentials::{
        CredDeleteW, CredFree, CredReadW, CredWriteW, CREDENTIALW, CRED_PERSIST_LOCAL_MACHINE, CRED_TYPE_GENERIC,
    };

    /// PB-454 r5: one Credential Manager call at a time in this process. With calls from several threads at once,
    /// CredReadW sometimes says ERROR_NOT_FOUND for an entry CredWriteW has just saved (about 1 in 500 with four
    /// threads), so a saved session or a key looked absent: a step signed out, a request key or the executor lost.
    /// Every get, set and delete of the app holds this lock; a call takes milliseconds and waits on nothing else.
    static ONE_CALL: std::sync::Mutex<()> = std::sync::Mutex::new(());

    fn one_call() -> std::sync::MutexGuard<'static, ()> {
        ONE_CALL.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    pub fn get(target: &str) -> Result<Option<String>, String> {
        let t = wide(target);
        let mut p: *mut CREDENTIALW = std::ptr::null_mut();
        let _one = one_call();
        unsafe {
            if CredReadW(t.as_ptr(), CRED_TYPE_GENERIC, 0, &mut p) == 0 {
                let e = GetLastError();
                return if e == ERROR_NOT_FOUND { Ok(None) } else { Err(format!("Credential Manager: error {e}")) };
            }
            let c = &*p;
            let bytes = std::slice::from_raw_parts(c.CredentialBlob, c.CredentialBlobSize as usize).to_vec();
            CredFree(p as *const _);
            Ok(Some(String::from_utf8(bytes).map_err(|_| "Credential Manager: the saved key is not text")?))
        }
    }

    pub fn set(target: &str, user: &str, value: &str) -> Result<(), String> {
        let (t, u) = (wide(target), wide(user));
        let mut blob = value.as_bytes().to_vec();
        let mut c: CREDENTIALW = unsafe { std::mem::zeroed() };
        c.Type = CRED_TYPE_GENERIC;
        c.TargetName = t.as_ptr() as *mut u16;
        c.UserName = u.as_ptr() as *mut u16;
        c.CredentialBlobSize = blob.len() as u32;
        c.CredentialBlob = blob.as_mut_ptr();
        c.Persist = CRED_PERSIST_LOCAL_MACHINE;
        let ok = {
            let _one = one_call();
            unsafe { CredWriteW(&c, 0) }
        };
        blob.iter_mut().for_each(|b| *b = 0);
        if ok == 0 {
            return Err(format!("Credential Manager: error {}", unsafe { GetLastError() }));
        }
        Ok(())
    }

    pub fn delete(target: &str) -> Result<(), String> {
        let t = wide(target);
        let _one = one_call();
        unsafe {
            if CredDeleteW(t.as_ptr(), CRED_TYPE_GENERIC, 0) == 0 {
                let e = GetLastError();
                if e != ERROR_NOT_FOUND {
                    return Err(format!("Credential Manager: error {e}"));
                }
            }
        }
        Ok(())
    }
}

pub fn target(identifier: &str) -> String {
    format!("{identifier}/claude_api")
}

/// A Claude API key as people paste it: trimmed, one line, the sk-ant- form. The message names no part of the value.
pub fn clean_key(raw: &str) -> Result<String, String> {
    let k: String = raw.trim().trim_matches('"').trim().to_string();
    if k.is_empty() {
        return Err("Paste the key".into());
    }
    if k.chars().any(|c| c.is_whitespace() || c.is_control()) || !k.starts_with("sk-ant-") || k.len() < 20 {
        return Err("This does not look like a Claude API key (it starts with sk-ant-)".into());
    }
    Ok(k)
}

#[cfg(windows)]
pub use win::{delete, get, set};

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keys_are_checked_without_echoing_them() {
        let k = format!("sk-ant-api03-{}", "x".repeat(20));
        assert_eq!(clean_key(&format!("  \"{k}\"\r\n")).unwrap(), k);
        let e = clean_key("hello world secret").unwrap_err();
        assert!(!e.contains("secret"));
        assert!(clean_key("").is_err());
        assert!(clean_key(&format!("{k} {k}")).is_err());
    }

    #[test]
    fn a_key_round_trips_through_credential_manager() {
        let t = format!("io.github.bodco.pacenote.test-{}/claude_api", std::process::id());
        assert_eq!(get(&t).unwrap(), None);
        set(&t, "Pacenote", "sk-ant-test-value-1234567890").unwrap();
        assert_eq!(get(&t).unwrap().as_deref(), Some("sk-ant-test-value-1234567890"));
        set(&t, "Pacenote", "sk-ant-test-value-other").unwrap();
        assert_eq!(get(&t).unwrap().as_deref(), Some("sk-ant-test-value-other"));
        delete(&t).unwrap();
        delete(&t).unwrap();
        assert_eq!(get(&t).unwrap(), None);
    }

    /// PB-454 r5: entries written, read and deleted from several threads at once are all read back (the saved
    /// session, a request key and the executor's keys are saved while other steps read and write theirs). Without the
    /// one-call lock about 1 in 500 reads said absent right after the write.
    #[test]
    fn entries_written_side_by_side_are_all_read_back() {
        let base = format!("io.github.bodco.pacenote.test-{}/side-by-side", std::process::id());
        let lost: usize = std::thread::scope(|s| {
            let all: Vec<_> = (0..4)
                .map(|n| {
                    let base = &base;
                    s.spawn(move || {
                        let mut lost = 0;
                        for i in 0..50 {
                            let t = format!("{base}/{n}/{i}");
                            assert_eq!(get(&format!("{base}/missing/{n}")).unwrap(), None);
                            set(&t, "Pacenote test", "v").unwrap();
                            if get(&t).unwrap().as_deref() != Some("v") {
                                lost += 1;
                            }
                            delete(&t).unwrap();
                        }
                        lost
                    })
                })
                .collect();
            all.into_iter().map(|h| h.join().unwrap()).sum()
        });
        assert_eq!(lost, 0, "{lost} entries read as absent right after they were saved");
    }
}
