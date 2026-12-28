//! The saved Pacenote session and the only place that spends its refresh token.
//!
//! The server turns the refresh token over on every use and ends the whole session when an older one comes back
//! (`/v1/auth/refresh`: the current token, or the previous one within 15 minutes). Steps of the core run side by side
//! (Settings alone starts several), so none of them gets the refresh token: a step gets the session's name and ids,
//! asks for an access token on its pipes when it needs one (`livetips_m0.shell_access`), and this file answers.
//!
//! - One refresh at a time (`turn`): read the saved session, `pn_account` op `refresh`, save the new one. The access
//!   token is kept in memory until about a minute before its end and given to every step, so most steps refresh nothing.
//! - `turn` is held only for that one request. The step itself (an upload for hours, a sign-in in the browser) runs with
//!   no lock, and a sign-out or a sign-in never waits for a refresh.
//! - `epoch` counts sign-ins, sign-outs and any other change of the entry that this file did not make. A step belongs to
//!   the epoch it began in: after a sign-out or another sign-in it gets no token, and nothing it says is saved.
//! - The entry is deleted on a 401 only when the refused token is still the saved one.
//!
//! The tokens are in Credential Manager, in this memory and on the pipes of the app's own children, never on a command
//! line, in a file, a log or an answer to the page.
use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::Path;
use std::process::Command;
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant};

/// What a step needs to run the core, and where the session is.
#[derive(Clone, Copy)]
pub struct Ctx<'a> {
    pub python: &'a Path,
    pub core: &'a Path,
    pub data: &'a Path,
    pub line: &'a crate::line::Line,
    pub version: &'a str,
}

#[cfg(windows)]
mod store {
    pub use crate::secret::{delete, get, set};
}
#[cfg(not(windows))]
mod store {
    pub fn get(_t: &str) -> Result<Option<String>, String> {
        Ok(None)
    }
    pub fn set(_t: &str, _u: &str, _v: &str) -> Result<(), String> {
        Ok(())
    }
    pub fn delete(_t: &str) -> Result<(), String> {
        Ok(())
    }
}

#[derive(Default)]
struct State {
    epoch: u64,
    /// The refresh token of the saved session as this file last saw or wrote it.
    known: Option<String>,
    access: Option<(String, Instant)>,
    /// The last refresh that did not reach the server: the steps that were already waiting then take its answer.
    offline: Option<(Instant, String)>,
    /// A new session Credential Manager refused to save, and the token the entry still has: used and saved again.
    unsaved: Option<(String, String)>,
}

#[derive(Default)]
struct Keeper {
    turn: Mutex<()>,
    state: Mutex<State>,
}

static KEEPERS: Mutex<Option<HashMap<String, Arc<Keeper>>>> = Mutex::new(None);

fn lock<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

/// One keeper per Credential Manager entry (the app has one line, so one).
fn keeper(target: &str) -> Arc<Keeper> {
    lock(&KEEPERS).get_or_insert_with(HashMap::new).entry(target.to_string()).or_default().clone()
}

fn refresh_token(s: &Value) -> Option<String> {
    s["refresh_token"].as_str().filter(|t| !t.is_empty()).map(String::from)
}

impl State {
    /// The saved session now. An entry changed by anything but a refresh starts a new epoch.
    fn read(&mut self, target: &str, user: &str) -> Result<Option<Value>, String> {
        let mut saved = store::get(target)?.and_then(|s| serde_json::from_str::<Value>(&s).ok()).filter(|s| refresh_token(s).is_some());
        if let Some((old, new)) = self.unsaved.clone() {
            if saved.as_ref().and_then(refresh_token).as_deref() == Some(old.as_str()) {
                saved = serde_json::from_str(&new).ok();
                if store::set(target, user, &new).is_ok() {
                    self.unsaved = None;
                }
            } else {
                self.unsaved = None;
            }
        }
        let token = saved.as_ref().and_then(refresh_token);
        if token != self.known {
            self.moved(token);
        }
        Ok(saved)
    }

    fn moved(&mut self, token: Option<String>) {
        crate::signin::session_moved(); // PB-445: the sign-in gate reads again (sign-in, sign-out, a session the server ended)
        self.epoch += 1;
        self.known = token;
        self.access = None;
        self.offline = None;
        self.unsaved = None;
    }
}

/// A step's place in the session: the epoch it began in and the access token it got last.
pub struct Step {
    target: String,
    epoch: u64,
    given: Option<String>,
    /// The server ended the session while this step ran.
    pub ended: bool,
}

/// The session as a step gets it: who signed in, never the refresh token, and the mark to ask the shell.
fn for_step(saved: &Value) -> Value {
    let mut m = saved.as_object().cloned().unwrap_or_default();
    m.remove("refresh_token");
    m.remove("refresh_expires");
    m.insert("access".into(), json!("shell"));
    Value::Object(m)
}

/// Begins a step: its place in the session, and the session for its request (None when signed out).
pub fn begin(line: &crate::line::Line) -> Result<(Step, Option<Value>), String> {
    let target = crate::account::session_target(&line.credential_target);
    let k = keeper(&target);
    let mut st = lock(&k.state);
    let saved = st.read(&target, &line.product_name)?;
    Ok((Step { epoch: st.epoch, target: target.clone(), given: None, ended: false }, saved.as_ref().map(for_step)))
}

/// PB-445: whether a session is saved (the sign-in gate's question; no request, no token leaves this file).
pub fn saved(line: &crate::line::Line) -> Result<bool, String> {
    let target = crate::account::session_target(&line.credential_target);
    let k = keeper(&target);
    let mut st = lock(&k.state);
    Ok(st.read(&target, &line.product_name)?.is_some())
}

/// Signed in or out by anything else since the step began.
pub fn moved_on(line: &crate::line::Line, step: &Step) -> bool {
    let k = keeper(&step.target);
    let mut st = lock(&k.state);
    st.read(&step.target, &line.product_name).is_ok() && st.epoch != step.epoch
}

/// A new sign-in: its session replaces whatever was saved.
pub fn sign_in(line: &crate::line::Line, session: &Value) -> Result<(), String> {
    let target = crate::account::session_target(&line.credential_target);
    let token = refresh_token(session).ok_or("no session to save")?;
    let k = keeper(&target);
    let mut st = lock(&k.state);
    store::set(&target, &line.product_name, &session.to_string())?;
    st.moved(Some(token));
    Ok(())
}

/// Signing out: the session the step began with goes; one signed in since stays.
pub fn sign_out(line: &crate::line::Line, step: &Step) -> Result<(), String> {
    let k = keeper(&step.target);
    let mut st = lock(&k.state);
    st.read(&step.target, &line.product_name)?;
    if st.epoch == step.epoch {
        store::delete(&step.target)?;
        st.moved(None);
    }
    Ok(())
}

/// A step's answer without its session part. The name, email and id it read from the server go into the saved session
/// of the same sign-in; the refresh token there is never touched from an answer.
pub fn settle(line: &crate::line::Line, step: &Step, mut answer: Value) -> Value {
    let told = answer.as_object_mut().and_then(|o| o.remove("session"));
    if let Some(told) = told {
        let k = keeper(&step.target);
        let mut st = lock(&k.state);
        if let Ok(Some(mut saved)) = st.read(&step.target, &line.product_name) {
            let mut changed = false;
            for f in ["email", "name", "user_id"] {
                if let Some(v) = told[f].as_str().filter(|v| !v.is_empty() && saved[f].as_str() != Some(v)) {
                    saved[f] = json!(v);
                    changed = true;
                }
            }
            if changed && st.epoch == step.epoch && st.unsaved.is_none() {
                let _ = store::set(&step.target, &line.product_name, &saved.to_string());
            }
        }
    }
    answer
}

/// One `pn_account` op `refresh` with the saved session: the only request that carries the refresh token.
fn refresh(ctx: &Ctx, saved: &Value) -> Result<Value, String> {
    let keys = serde_json::to_value(&ctx.line.entitlement_keys).unwrap_or_default();
    let mut child = crate::account::command(ctx.python, ctx.core, ctx.data, &ctx.line.api, &keys, ctx.version).spawn().map_err(|e| format!("account: {e}"))?;
    let _ = crate::job::adopt(&child);
    if let Some(mut i) = child.stdin.take() {
        i.write_all(format!("{}\n", json!({ "op": "refresh", "session": saved })).as_bytes()).map_err(|e| format!("account: {e}"))?;
    }
    let out = child.wait_with_output().map_err(|e| format!("account: {e}"))?;
    serde_json::from_slice(&out.stdout).map_err(|_| "account: the core did not answer".to_string())
}

/// The answer to a step that asks for an access token (the lines of `livetips_m0.shell_access`). `stale`: the server
/// refused the one it has.
fn access(ctx: &Ctx, step: &mut Step, stale: bool) -> Value {
    let asked = Instant::now();
    let user = &ctx.line.product_name;
    let k = keeper(&step.target);
    let _turn = lock(&k.turn);
    let saved = {
        let mut st = lock(&k.state);
        let saved = match st.read(&step.target, user) {
            Ok(s) => s,
            Err(e) => return json!({ "error": e }),
        };
        let Some(saved) = saved.filter(|_| st.epoch == step.epoch) else {
            return json!({ "signed_in": false });
        };
        if let Some((t, until)) = &st.access {
            let left = until.saturating_duration_since(Instant::now());
            // refused, and nobody has a newer one yet: a new one; else the newest there is
            if !left.is_zero() && !(stale && step.given.as_deref() == Some(t.as_str())) {
                step.given = Some(t.clone());
                return json!({ "access_token": t, "for": left.as_secs() });
            }
        }
        if let Some((_, why)) = st.offline.as_ref().filter(|(at, _)| *at > asked) {
            return json!({ "offline": why });
        }
        saved
    };
    let answer = refresh(ctx, &saved);
    let mut st = lock(&k.state);
    if let Err(e) = st.read(&step.target, user) {
        return json!({ "error": e });
    }
    if st.epoch != step.epoch {
        return json!({ "signed_in": false }); // signed out or in while the refresh ran: its result is nobody's
    }
    let answer = match answer {
        Ok(a) => a,
        Err(e) => return json!({ "error": e }),
    };
    if answer["ended"] == true {
        let gone = store::delete(&step.target);
        st.moved(None);
        step.ended = true;
        crate::analytics::remember_policy(&json!({}));
        return if let Err(e) = gone { json!({ "error": e }) } else { json!({ "ended": true }) };
    }
    if let Some(why) = answer["offline"].as_str() {
        st.offline = Some((Instant::now(), why.to_string()));
        return json!({ "offline": why });
    }
    let (Some(new), Some(t)) = (refresh_token(&answer["session"]), answer["access_token"].as_str()) else {
        return json!({ "answer": answer });
    };
    let text = answer["session"].to_string();
    st.unsaved = match store::set(&step.target, user, &text) {
        Ok(()) => None,
        Err(_) => refresh_token(&saved).map(|old| (old, text)),
    };
    let secs = answer["for"].as_u64().unwrap_or(60);
    st.known = Some(new);
    st.access = Some((t.to_string(), Instant::now() + Duration::from_secs(secs)));
    step.given = Some(t.to_string());
    json!({ "access_token": t, "for": secs })
}

/// PB-454: the answer to the Ask your computer link's `access` need (`apps.rs`), with the same rules as a step's.
pub fn access_for(ctx: &Ctx, step: &mut Step, stale: bool) -> Value {
    access(ctx, step, stale)
}

/// Runs a step of the core: the request on stdin, which stays open for the answers to its access requests, and every
/// other JSON line to `on_line`. Answers the last line.
pub fn run(ctx: &Ctx, what: &str, mut cmd: Command, req: &Value, step: &mut Step, mut on_line: impl FnMut(&Value)) -> Result<Value, String> {
    let mut child = cmd.spawn().map_err(|e| format!("{what}: {e}"))?;
    let _ = crate::job::adopt(&child);
    let mut stdin = child.stdin.take().ok_or_else(|| format!("{what}: no input"))?;
    let out = child.stdout.take().ok_or_else(|| format!("{what}: no output"))?;
    let err = child.stderr.take().map(|mut e| {
        std::thread::spawn(move || {
            let mut b = Vec::new();
            let _ = e.read_to_end(&mut b);
            String::from_utf8_lossy(&b).into_owned()
        })
    });
    // a step that needs no input may be gone before it is written: what it printed still counts
    let _ = stdin.write_all(format!("{req}\n").as_bytes()).and_then(|_| stdin.flush());
    let mut last = None;
    for l in BufReader::new(out).lines().map_while(Result::ok) {
        let Ok(v) = serde_json::from_str::<Value>(&l) else { continue };
        if v["need"] == "access" {
            let a = access(ctx, step, v["stale"] == true);
            let _ = stdin.write_all(format!("{a}\n").as_bytes()).and_then(|_| stdin.flush());
        } else if v.is_object() {
            on_line(&v);
            last = Some(v);
        }
    }
    drop(stdin);
    let _ = child.wait();
    let err = err.and_then(|t| t.join().ok()).unwrap_or_default();
    // stderr may hold a Python trace: it names files, never the request
    last.ok_or_else(|| format!("{what}: the core did not answer ({})", err.lines().last().unwrap_or("no output")))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_step_gets_who_signed_in_and_never_the_refresh_token() {
        let s = for_step(&json!({ "refresh_token": "pnr_1", "refresh_expires": "x", "email": "mike@example.com", "device_id": "d" }));
        assert_eq!(s, json!({ "email": "mike@example.com", "device_id": "d", "access": "shell" }));
    }

    #[test]
    #[cfg(windows)]
    fn a_session_that_was_not_saved_is_used_and_saved_again() {
        let t = format!("io.github.bodco.pacenote.test-{}/unsaved", std::process::id());
        let (old, new) = (json!({ "refresh_token": "pnr_1" }), json!({ "refresh_token": "pnr_2" }));
        store::set(&t, "Pacenote test", &old.to_string()).unwrap();
        let mut st = State { known: Some("pnr_2".into()), unsaved: Some(("pnr_1".into(), new.to_string())), ..Default::default() };
        let got = st.read(&t, "Pacenote test");
        let entry = store::get(&t);
        // a sign-in since then wins over the unsaved one
        st.unsaved = Some(("pnr_1".into(), new.to_string()));
        store::set(&t, "Pacenote test", &json!({ "refresh_token": "pnr_9" }).to_string()).unwrap();
        let later = st.read(&t, "Pacenote test");
        store::delete(&t).unwrap();
        assert_eq!(got.unwrap(), Some(new.clone()));
        assert_eq!(entry.unwrap(), Some(new.to_string()));
        assert_eq!((later.unwrap().unwrap()["refresh_token"].as_str(), st.epoch), (Some("pnr_9"), 1));
    }
}
