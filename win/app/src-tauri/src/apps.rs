//! PB-454 (parity H23): Ask your computer, the Windows half of the Mac's AppsLinkService, AppsLinkSupervisor and
//! AppsKeyVault. While the person is signed in, the PC is awake and "Let apps use my AI routes" is on, ONE process of the
//! core's `livetips_m0.apps_link serve` keeps the outbound link to the server; switch off, sign-out, another account,
//! sleep and quit end it within 5 seconds (the stop line and a closed stdin at once, a kill after `TERMINATE_AFTER_S`).
//! The rules (settings, the token's string and hash, the `ai` answer) are the core's `livetips_m0.apps_shell`.
//!
//! - The vault is Credential Manager: the executor's id and private keys in `<credentialTarget>/apps/<account>/executor`,
//!   each token's request key in `<credentialTarget>/apps/<account>/rk/<token id>` (one entry each: an entry holds at
//!   most 2560 bytes). `<account>` is a hash of the account's id and email, never the email itself.
//! - Every key and token reaches the link over its stdin only, one answer line per need, in the order asked, and `{}`
//!   after `NEED_WAIT_S` (answers carry no id, so a late one is dropped). Never an argument, an environment variable,
//!   a file or a log: a log line here is one of `LOG` and names no value.
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::collections::VecDeque;
use std::sync::mpsc::{channel, Receiver, RecvTimeoutError, Sender};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};

pub const MODULE: &str = "livetips_m0.apps_shell";
pub const LINK_MODULE: &str = "livetips_m0.apps_link";
pub const PLATFORM: &str = "windows";
/// The secret names the core hides from its children (routing.HIDDEN_ENV): never in the link's environment.
pub const HIDDEN_ENV: [&str; 7] = ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_API", "ANTHROPIC_CUSTOM_HEADERS", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"];
/// The link stops when a need is not answered within 10 s (NEED_WAIT_S of the core): `{}` before that.
pub const NEED_WAIT_S: f64 = 8.0;
pub const RESTART_PAUSES: [f64; 7] = [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 60.0];
pub const STABLE_S: f64 = 30.0;
/// The stop line and a closed stdin first; the kill after this: gone within 5 s (8.2).
pub const TERMINATE_AFTER_S: f64 = 4.0;
pub const HELD_WHYS: [&str; 2] = ["consent_revoked", "replaced"];
pub const BAD_START_CODE: i32 = 2;
/// The only log lines of this file (no value ever goes into one).
pub const LOG: [&str; 6] = ["apps link: started", "apps link: not started", "apps link: no engine to start", "apps link: stop asked",
    "apps link: did not stop in time, ended", "apps link: a revoked token's key deleted"];

// ---------------------------------------------------------------- the link's lines

#[derive(Debug, Clone, PartialEq)]
pub enum Line {
    NeedAccess(bool),
    NeedKeys,
    NeedRequestKey(String),
    NeedToken(String),
    NeedPlanSwitches,
    NeedAi,
    NeedSecret(String),
    Up,
    Down(f64),
    Revoked(String),
    Stopped(Option<String>),
}

pub fn is_need(text: &str) -> bool {
    serde_json::from_str::<Value>(text).map(|v| v.get("need").is_some()).unwrap_or(false)
}

pub fn parse(text: &str) -> Option<Line> {
    let o: Value = serde_json::from_str(text).ok()?;
    let id = |k: &str| o[k].as_str().filter(|s| !s.is_empty()).map(String::from);
    if let Some(need) = o["need"].as_str() {
        return match need {
            "access" => Some(Line::NeedAccess(o["stale"] == true)),
            "keys" => Some(Line::NeedKeys),
            "request_key" => id("token_id").map(Line::NeedRequestKey),
            "token" => id("token_id").map(Line::NeedToken),
            "plan_switches" => Some(Line::NeedPlanSwitches),
            "ai" => Some(Line::NeedAi),
            "secret" => id("name").map(Line::NeedSecret),
            _ => None,
        };
    }
    match o["event"].as_str()? {
        "up" => Some(Line::Up),
        "down" => Some(Line::Down(o["retry_in"].as_f64().unwrap_or(0.0))),
        "revoked" => id("token_id").map(Line::Revoked),
        "stopped" => Some(Line::Stopped(id("why"))),
        _ => None,
    }
}

/// What Settings > Account > Apps says about the link, in one line (the Mac's AppsLink.Status, without the wait for a
/// call: Credential Manager never shows a prompt, so a call changes nothing here).
#[derive(Debug, Clone, PartialEq)]
pub enum Status {
    Off,
    NotReady,
    Connecting,
    Connected,
    Reconnecting(i64),
    Stopped(String),
    Failed,
}

impl Status {
    pub fn view(&self) -> Value {
        match self {
            Status::Off => json!({ "key": "apps.link.off" }),
            Status::NotReady => json!({ "key": "apps.link.notReady" }),
            Status::Connecting => json!({ "key": "apps.link.connecting" }),
            Status::Connected => json!({ "key": "apps.link.connected" }),
            Status::Reconnecting(s) => json!({ "key": "apps.link.reconnecting", "seconds": s }),
            Status::Stopped(w) => {
                let key = if w == "replaced" { "apps.link.stopped.replaced" } else { "apps.link.stopped.consent" };
                json!({ "key": key })
            }
            Status::Failed => json!({ "key": "apps.link.failed" }),
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum Lookup<T> {
    Found(T),
    Absent,
    Unreadable,
}

// ---------------------------------------------------------------- the pipe answers (`{}` is no answer)

pub fn answer_access(t: Option<(String, f64)>) -> Value {
    match t {
        Some((tok, secs)) if !tok.is_empty() => json!({ "access_token": tok, "for": ((secs - 60.0).floor() as i64).max(1) }),
        _ => json!({}),
    }
}

pub fn answer_keys(l: Lookup<(String, String)>) -> Value {
    match l {
        Lookup::Found((enc, seed)) => json!({ "enc_private_key": enc, "signing_seed": seed }),
        _ => json!({}),
    }
}

/// A key this executor does not have (never made here, revoked) is `null`; an entry that cannot be read is no answer.
pub fn answer_request_key(l: Lookup<String>) -> Value {
    match l {
        Lookup::Found(k) => json!({ "request_key": k }),
        Lookup::Absent => json!({ "request_key": null }),
        Lookup::Unreadable => json!({}),
    }
}

/// `state` is the settings as the core decoded them (`apps_shell.decode`): a token with no setting may use no route.
pub fn answer_token(state: &Value, token_id: &str) -> Value {
    let t = &state["tokens"][token_id];
    if !t.is_object() {
        return json!({ "token": null });
    }
    json!({ "token": { "routes": t["routes"].clone(), "app_ceiling": t["appCeiling"].clone(), "apps_may_use_keys": state["appsMayUseKeys"] == true } })
}

pub fn answer_plan_switches(state: &Value) -> Value {
    json!({ "plan_switches": { "code": state["planRoutes"]["code"] == true, "codex": state["planRoutes"]["codex"] == true } })
}

pub fn answer_ai(a: Option<Value>) -> Value {
    a.filter(|v| v.is_object()).map(|v| json!({ "ai": v })).unwrap_or_else(|| json!({}))
}

/// A key only while "Apps may use my API keys" is on; off is a known no (`""`), never a read. A name this app does not
/// know, or a key that is there but cannot be read, is no answer.
pub fn answer_secret(name: &str, state: &Value, read: impl Fn(&str) -> Lookup<String>) -> Value {
    if !["CLAUDE_API", "OPENAI_API_KEY", "GEMINI_API_KEY"].contains(&name) {
        return json!({});
    }
    if state["appsMayUseKeys"] != true {
        return json!({ "value": "" });
    }
    match read(name) {
        Lookup::Found(v) => json!({ "value": v }),
        Lookup::Absent => json!({ "value": "" }),
        Lookup::Unreadable => json!({}),
    }
}

/// One stdin line, keys sorted (serde_json's map is ordered).
pub fn line_of(v: &Value) -> String {
    format!("{v}\n")
}

/// The first stdin line: ids, paths and the version only, never a key or a token.
pub fn start_line(server: &str, executor_id: &str, state_dir: &Path, version: &str) -> Value {
    json!({ "server_url": server, "executor_id": executor_id, "state_dir": state_dir.display().to_string(), "platform": PLATFORM, "app_version": version })
}

// ---------------------------------------------------------------- the machine (AppsLinkMachine, pure)

#[derive(Debug, Clone, PartialEq)]
pub struct Conditions {
    pub signed_in: bool,
    pub switch_on: bool,
    pub awake: bool,
    /// The account (a hash of its id and email): another account is another executor and other keys.
    pub account: String,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Input {
    Conditions(Conditions),
    Refresh,
    ExecutorChecked(Lookup<String>),
    Line(u64, String),
    Exited(u64, i32),
    Timer(u64),
    TerminateDue(u64),
}

#[derive(Debug, Clone, PartialEq)]
pub enum Effect {
    CheckExecutor,
    Spawn(u64, String),
    Answer(u64, Line),
    AnswerNothing(u64),
    Stop(u64),
    ScheduleTerminate(u64, f64),
    Terminate(u64),
    Schedule(u64, f64),
    DeleteRequestKey(String),
    Status(Status),
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Phase {
    Idle,
    Checking,
    Running(u64),
    Stopping(u64),
}

#[derive(Debug)]
pub struct Machine {
    pub phase: Phase,
    pub status: Status,
    pub conditions: Option<Conditions>,
    pub held: Option<String>,
    pub broken: bool,
    pub fails: usize,
    not_ready: bool,
    up_since: Option<f64>,
    restart_timer: Option<u64>,
    timers: u64,
    gen: u64,
    run_account: String,
}

impl Default for Machine {
    fn default() -> Self {
        Machine { phase: Phase::Idle, status: Status::Off, conditions: None, held: None, broken: false, fails: 0, not_ready: false,
            up_since: None, restart_timer: None, timers: 0, gen: 0, run_account: String::new() }
    }
}

impl Machine {
    fn want(&self) -> bool {
        self.conditions.as_ref().is_some_and(|c| c.signed_in && c.switch_on && c.awake) && self.held.is_none() && !self.broken
    }

    fn set(&mut self, s: Status) -> Vec<Effect> {
        if s == self.status {
            return vec![];
        }
        self.status = s.clone();
        vec![Effect::Status(s)]
    }

    fn resting(&self) -> Status {
        match (&self.held, self.broken) {
            (Some(w), _) => Status::Stopped(w.clone()),
            (None, true) => Status::Failed,
            _ => Status::Off,
        }
    }

    fn current(&self, g: u64) -> bool {
        matches!(self.phase, Phase::Running(x) | Phase::Stopping(x) if x == g)
    }

    pub fn handle(&mut self, input: Input, now: f64) -> Vec<Effect> {
        match input {
            Input::Conditions(c) => {
                let old = self.conditions.replace(c.clone());
                // the server's word and a refused start hold until the switch goes off, a sign-out or another account
                let reset = match &old {
                    None => true,
                    Some(o) => (o.switch_on && !c.switch_on) || !c.signed_in || o.account != c.account,
                };
                if reset {
                    self.held = None;
                    self.broken = false;
                    self.fails = 0;
                }
                if old.as_ref().map(|o| (o.account.clone(), o.switch_on, o.signed_in)) != Some((c.account.clone(), c.switch_on, c.signed_in)) {
                    self.not_ready = false;
                }
                self.evaluate()
            }
            Input::Refresh => {
                self.not_ready = false;
                self.evaluate()
            }
            Input::ExecutorChecked(found) => {
                if self.phase != Phase::Checking {
                    return vec![];
                }
                self.phase = Phase::Idle;
                let id = match found {
                    Lookup::Found(x) if !x.is_empty() => x,
                    Lookup::Found(_) | Lookup::Absent => {
                        self.not_ready = true;
                        return self.evaluate();
                    }
                    Lookup::Unreadable => {
                        self.broken = true;
                        return self.evaluate();
                    }
                };
                if !self.want() {
                    return self.evaluate();
                }
                self.gen += 1;
                self.phase = Phase::Running(self.gen);
                self.run_account = self.conditions.as_ref().map(|c| c.account.clone()).unwrap_or_default();
                self.up_since = None;
                let mut e = vec![Effect::Spawn(self.gen, id)];
                e.extend(self.set(Status::Connecting));
                e
            }
            Input::Line(g, text) => {
                if !self.current(g) {
                    return vec![];
                }
                let live = self.phase == Phase::Running(g);
                let Some(l) = parse(&text) else {
                    return if live && is_need(&text) { vec![Effect::AnswerNothing(g)] } else { vec![] };
                };
                match l {
                    Line::NeedAccess(_) | Line::NeedKeys | Line::NeedRequestKey(_) | Line::NeedToken(_) | Line::NeedPlanSwitches | Line::NeedAi | Line::NeedSecret(_) => {
                        if live { vec![Effect::Answer(g, l)] } else { vec![] }
                    }
                    Line::Up => {
                        if !live {
                            return vec![];
                        }
                        self.up_since = Some(now);
                        self.set(Status::Connected)
                    }
                    Line::Down(r) => {
                        if !live {
                            return vec![];
                        }
                        if self.up_since.is_some_and(|u| now - u >= STABLE_S) {
                            self.fails = 0;
                        }
                        self.up_since = None;
                        self.set(Status::Reconnecting(r.max(0.0) as i64))
                    }
                    Line::Revoked(id) => vec![Effect::DeleteRequestKey(id)],
                    Line::Stopped(why) => {
                        if let Some(w) = why.filter(|w| live && HELD_WHYS.contains(&w.as_str())) {
                            self.held = Some(w);
                        }
                        vec![]
                    }
                }
            }
            Input::Exited(g, code) => match self.phase {
                Phase::Running(x) if x == g => {
                    self.phase = Phase::Idle;
                    if self.up_since.is_some_and(|u| now - u >= STABLE_S) {
                        self.fails = 0;
                    }
                    self.up_since = None;
                    if self.held.is_some() {
                        let r = self.resting();
                        return self.set(r);
                    }
                    if code == BAD_START_CODE {
                        self.broken = true;
                        return self.set(Status::Failed);
                    }
                    if !self.want() {
                        return self.evaluate();
                    }
                    let pause = RESTART_PAUSES[self.fails.min(RESTART_PAUSES.len() - 1)];
                    self.fails += 1;
                    self.timers += 1;
                    self.restart_timer = Some(self.timers);
                    let mut e = vec![Effect::Schedule(self.timers, pause)];
                    e.extend(self.set(Status::Reconnecting(pause as i64)));
                    e
                }
                Phase::Stopping(x) if x == g => {
                    self.phase = Phase::Idle;
                    self.up_since = None;
                    self.evaluate()
                }
                _ => vec![],
            },
            Input::Timer(t) => {
                if self.restart_timer != Some(t) {
                    return vec![];
                }
                self.restart_timer = None;
                self.evaluate()
            }
            Input::TerminateDue(g) => {
                if self.phase == Phase::Stopping(g) { vec![Effect::Terminate(g)] } else { vec![] }
            }
        }
    }

    fn evaluate(&mut self) -> Vec<Effect> {
        let Some(c) = self.conditions.clone() else { return vec![] };
        match self.phase {
            Phase::Idle => {
                if !self.want() {
                    self.restart_timer = None;
                    let r = self.resting();
                    return self.set(r);
                }
                if self.restart_timer.is_some() {
                    return vec![];
                }
                if self.not_ready {
                    return self.set(Status::NotReady);
                }
                self.phase = Phase::Checking;
                let mut e = vec![Effect::CheckExecutor];
                e.extend(self.set(Status::Connecting));
                e
            }
            Phase::Checking | Phase::Stopping(_) => vec![],
            Phase::Running(g) => {
                if self.want() && c.account == self.run_account {
                    return vec![];
                }
                self.phase = Phase::Stopping(g);
                self.up_since = None;
                let mut e = vec![Effect::Stop(g), Effect::ScheduleTerminate(g, TERMINATE_AFTER_S)];
                let s = if self.want() { Status::Connecting } else { self.resting() };
                e.extend(self.set(s));
                e
            }
        }
    }
}

// ---------------------------------------------------------------- the vault (Credential Manager)

/// The account part of the vault's names: 16 hex characters of SHA-256 of the account's email (trimmed, lower case),
/// never the email itself. Only the email: the saved session may get its user id later, which must not move the keys.
pub fn account_key(email: &str) -> String {
    use sha2::{Digest, Sha256};
    let d = Sha256::digest(email.trim().to_lowercase().as_bytes());
    d.iter().take(8).map(|b| format!("{b:02x}")).collect()
}

pub fn executor_target(identifier: &str, account: &str) -> String {
    format!("{identifier}/apps/{account}/executor")
}

pub fn request_key_target(identifier: &str, account: &str, token_id: &str) -> String {
    let t: String = token_id.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-' || *c == '_').take(80).collect();
    format!("{identifier}/apps/{account}/rk/{t}")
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
        Err("no Credential Manager".into())
    }
    pub fn delete(_t: &str) -> Result<(), String> {
        Ok(())
    }
}

fn lookup(target: &str) -> Lookup<String> {
    match store::get(target) {
        Ok(Some(v)) => Lookup::Found(v),
        Ok(None) => Lookup::Absent,
        Err(_) => Lookup::Unreadable,
    }
}

/// The executor's record (`{executorID, encKey, signSeed}`): absent when none was made yet.
pub fn executor_record(identifier: &str, account: &str) -> Lookup<Value> {
    match lookup(&executor_target(identifier, account)) {
        Lookup::Found(s) => match serde_json::from_str::<Value>(&s) {
            Ok(v) if v["executorID"].as_str().is_some_and(|x| !x.is_empty()) && v["encKey"].is_string() && v["signSeed"].is_string() => Lookup::Found(v),
            _ => Lookup::Unreadable,
        },
        Lookup::Absent => Lookup::Absent,
        Lookup::Unreadable => Lookup::Unreadable,
    }
}

pub fn executor_id(identifier: &str, account: &str) -> Lookup<String> {
    match executor_record(identifier, account) {
        Lookup::Found(v) => Lookup::Found(v["executorID"].as_str().unwrap_or("").to_string()),
        Lookup::Absent => Lookup::Absent,
        Lookup::Unreadable => Lookup::Unreadable,
    }
}

pub fn save_executor(identifier: &str, account: &str, user: &str, rec: &Value) -> Result<(), String> {
    store::set(&executor_target(identifier, account), user, &rec.to_string())
}

pub fn request_key(identifier: &str, account: &str, token_id: &str) -> Lookup<String> {
    lookup(&request_key_target(identifier, account, token_id))
}

pub fn store_request_key(identifier: &str, account: &str, user: &str, token_id: &str, key: &str) -> Result<(), String> {
    store::set(&request_key_target(identifier, account, token_id), user, key)
}

pub fn delete_request_key(identifier: &str, account: &str, token_id: &str) -> bool {
    store::delete(&request_key_target(identifier, account, token_id)).is_ok()
}

// ---------------------------------------------------------------- the driver

/// What the shell knows that the link needs: the engine, the data folder, the line, the app's version.
#[derive(Clone)]
pub struct Env {
    pub python: PathBuf,
    pub core: PathBuf,
    pub data: PathBuf,
    pub version: String,
}

enum Msg {
    Input(Input),
    Kick,
    Shutdown,
}

struct Running {
    gen: u64,
    child: Arc<Mutex<Child>>,
    stdin: Arc<Mutex<Option<ChildStdin>>>,
    needs: Sender<Line>,
}

static AWAKE: AtomicBool = AtomicBool::new(true);
static TX: OnceLock<Mutex<Sender<Msg>>> = OnceLock::new();
static STATUS: Mutex<Option<Status>> = Mutex::new(None);
/// The settings as the core decoded them, read at each start and change (the token and plan answers come from here).
static SETTINGS: Mutex<Option<Value>> = Mutex::new(None);

fn lock<T>(m: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

fn send(m: Msg) {
    if let Some(tx) = TX.get() {
        let _ = lock(tx).send(m);
    }
}

/// Settings changed (the switch, a token): the conditions are read again and the executor looked for again.
pub fn refresh() {
    send(Msg::Input(Input::Refresh));
    send(Msg::Kick);
}

/// Quit: the stop line and a closed stdin now, the kill a moment later if it is still there.
pub fn shutdown() {
    send(Msg::Shutdown);
}

pub fn status() -> Value {
    lock(&STATUS).clone().unwrap_or(Status::Off).view()
}

pub fn set_awake(on: bool) {
    AWAKE.store(on, Ordering::SeqCst);
    send(Msg::Kick);
}

fn log(data: &Path, what: &str) {
    debug_assert!(LOG.contains(&what));
    crate::tips::log_window(data, what);
}

/// The settings file's main switch (the core writes the file, decoded; anything unreadable is off).
pub fn switch_on(data: &Path) -> bool {
    std::fs::read(data.join("state").join("apps-settings.json")).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok())
        .is_some_and(|v| v["enabled"] == true)
}

/// The signed-in account's vault key; None when signed out or the saved session waits for Windows Hello.
pub fn account(line: &crate::line::Line) -> Option<String> {
    if crate::hello::lock_on(&line.credential_target) && !crate::hello::unlocked() {
        return None;
    }
    let (_, s) = crate::session::begin(line).ok()?;
    let s = s?;
    let email = s["email"].as_str().unwrap_or("");
    if email.trim().is_empty() {
        return None;
    }
    Some(account_key(email))
}

/// The switch first: with it off nothing else is read (no Credential Manager, no session).
fn conditions(env: &Env) -> Conditions {
    let on = switch_on(&env.data);
    let acct = if on { account(&crate::line::current()) } else { None };
    Conditions { signed_in: acct.is_some(), switch_on: on, awake: AWAKE.load(Ordering::SeqCst), account: acct.unwrap_or_default() }
}

/// One local op of the core's apps_shell (no session): `settings`, `change`, `ai`, `new_executor`, `clear_holds`.
pub fn local(env: &Env, req: &Value) -> Result<Value, String> {
    let mut c = core_command(env, MODULE, &["--app-version", env.version.as_str()]);
    c.stderr(Stdio::null());
    let mut child = c.spawn().map_err(|e| format!("apps: {e}"))?;
    let _ = crate::job::adopt(&child);
    if let Some(mut i) = child.stdin.take() {
        let _ = i.write_all(line_of(req).as_bytes());
    }
    let out = child.wait_with_output().map_err(|e| format!("apps: {e}"))?;
    serde_json::from_slice(&out.stdout).map_err(|_| "apps: the core did not answer".to_string())
}

/// The core with the app's environment, without any secret name and without a console.
pub fn core_command(env: &Env, module: &str, args: &[&str]) -> Command {
    let mut c = Command::new(&env.python);
    c.arg("-u").arg("-m").arg(module).args(args);
    c.current_dir(env.core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, &env.data);
    for k in HIDDEN_ENV {
        c.env_remove(k);
    }
    c.env("PYTHONDONTWRITEBYTECODE", "1");
    c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
    c
}

pub fn read_settings(env: &Env) -> Option<Value> {
    local(env, &json!({ "op": "settings" })).ok().filter(|v| v["ok"] == true).map(|v| v["state"].clone())
}

/// Starts the supervisor once, at the app's start. Off by default: with the switch off nothing is started or read.
pub fn start(env: Env) {
    let (tx, rx) = channel::<Msg>();
    if TX.set(Mutex::new(tx.clone())).is_err() {
        return;
    }
    watch_power();
    // the sign-in gate's changes (sign-out, another account) wake the supervisor at once, not at the next tick
    std::thread::spawn(move || {
        let mut seen = crate::signin::changes();
        loop {
            seen = crate::signin::wait_change(seen, Duration::from_secs(5));
            send(Msg::Kick);
        }
    });
    std::thread::spawn(move || drive(env, tx, rx));
}

fn after(tx: &Sender<Msg>, secs: f64, input: Input) {
    let tx = tx.clone();
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs_f64(secs));
        let _ = tx.send(Msg::Input(input));
    });
}

fn drive(env: Env, tx: Sender<Msg>, rx: Receiver<Msg>) {
    let t0 = Instant::now();
    let mut m = Machine::default();
    let mut run: Option<Running> = None;
    let mut last: Option<Conditions> = None;
    loop {
        let msg = match rx.recv_timeout(Duration::from_secs(2)) {
            Ok(x) => Some(x),
            Err(RecvTimeoutError::Timeout) => None,
            Err(RecvTimeoutError::Disconnected) => return,
        };
        let mut inputs: VecDeque<Input> = VecDeque::new();
        let look = !matches!(msg, Some(Msg::Input(_)));
        match msg {
            Some(Msg::Shutdown) => {
                if let Some(r) = run.take() {
                    stop_child(&r);
                    let c = r.child.clone();
                    std::thread::sleep(Duration::from_millis(300));
                    let _ = lock(&c).kill();
                }
                return;
            }
            Some(Msg::Input(i)) => inputs.push_back(i),
            Some(Msg::Kick) | None => {}
        }
        // the conditions are read on a kick (sign-in, settings, sleep and wake) and every 2 s, never on the link's lines
        if look || last.is_none() {
            let c = conditions(&env);
            if last.as_ref() != Some(&c) {
                last = Some(c.clone());
                inputs.push_front(Input::Conditions(c));
            }
        }
        while let Some(i) = inputs.pop_front() {
            if let Input::Exited(g, _) = &i {
                if run.as_ref().is_some_and(|r| r.gen == *g) {
                    run = None;
                }
            }
            let now = t0.elapsed().as_secs_f64();
            for e in m.handle(i, now) {
                perform(&env, &tx, &mut run, e, &mut inputs);
            }
        }
    }
}

fn perform(env: &Env, tx: &Sender<Msg>, run: &mut Option<Running>, e: Effect, inputs: &mut VecDeque<Input>) {
    let line = crate::line::current();
    match e {
        Effect::CheckExecutor => {
            let acct = last_account(&line);
            inputs.push_back(Input::ExecutorChecked(match acct {
                Some(a) => executor_id(&line.credential_target, &a),
                None => Lookup::Absent,
            }));
        }
        Effect::Spawn(g, id) => {
            *lock(&SETTINGS) = read_settings(env);
            match spawn(env, &line, g, &id, tx) {
                Ok(r) => {
                    *run = Some(r);
                    log(&env.data, "apps link: started");
                }
                Err(why) => {
                    log(&env.data, if why == "engine" { "apps link: no engine to start" } else { "apps link: not started" });
                    inputs.push_back(Input::Exited(g, if why == "engine" { BAD_START_CODE } else { -1 }));
                }
            }
        }
        Effect::Answer(g, l) => {
            if let Some(r) = run.as_ref().filter(|r| r.gen == g) {
                let _ = r.needs.send(l);
            }
        }
        Effect::AnswerNothing(g) => {
            if let Some(r) = run.as_ref().filter(|r| r.gen == g) {
                let _ = r.needs.send(Line::Stopped(None)); // a marker the answerer reads as `{}`
            }
        }
        Effect::Stop(g) => {
            if let Some(r) = run.as_ref().filter(|r| r.gen == g) {
                stop_child(r);
                log(&env.data, "apps link: stop asked");
            }
        }
        Effect::ScheduleTerminate(g, s) => after(tx, s, Input::TerminateDue(g)),
        Effect::Terminate(g) => {
            if let Some(r) = run.as_ref().filter(|r| r.gen == g) {
                log(&env.data, "apps link: did not stop in time, ended");
                let _ = lock(&r.child).kill();
            }
        }
        Effect::Schedule(t, s) => after(tx, s, Input::Timer(t)),
        Effect::DeleteRequestKey(id) => {
            if let Some(a) = last_account(&line) {
                if delete_request_key(&line.credential_target, &a, &id) {
                    log(&env.data, "apps link: a revoked token's key deleted");
                }
            }
        }
        Effect::Status(s) => {
            *lock(&STATUS) = Some(s.clone());
            if let Some(h) = APP.get() {
                use tauri::Emitter;
                let _ = h.emit("pn://apps-link", s.view());
            }
        }
    }
}

static APP: OnceLock<tauri::AppHandle> = OnceLock::new();

pub fn set_app(h: tauri::AppHandle) {
    let _ = APP.set(h);
}

fn last_account(line: &crate::line::Line) -> Option<String> {
    account(line)
}

fn stop_child(r: &Running) {
    if let Some(mut i) = lock(&r.stdin).take() {
        let _ = i.write_all(line_of(&json!({ "stop": true })).as_bytes());
        let _ = i.flush();
    } // dropped: stdin closed
}

fn spawn(env: &Env, line: &crate::line::Line, g: u64, executor_id: &str, tx: &Sender<Msg>) -> Result<Running, String> {
    if !env.core.join("spikes").join("m0").join("livetips_m0").join("apps_link.py").exists() {
        return Err("engine".into());
    }
    let mut child = core_command(env, LINK_MODULE, &["serve"]).spawn().map_err(|_| "spawn".to_string())?;
    let _ = crate::job::adopt(&child);
    let mut stdin = child.stdin.take().ok_or("stdin")?;
    let stdout = child.stdout.take().ok_or("stdout")?;
    let start = start_line(&line.api, executor_id, &env.data.join("state"), &env.version);
    stdin.write_all(line_of(&start).as_bytes()).map_err(|_| "start".to_string())?;
    let _ = stdin.flush();
    let child = Arc::new(Mutex::new(child));
    let stdin = Arc::new(Mutex::new(Some(stdin)));
    let (ntx, nrx) = channel::<Line>();
    // the answerer: one need at a time, in the order asked, `{}` at NEED_WAIT_S (a late answer is dropped)
    {
        let (env, stdin, line) = (env.clone(), stdin.clone(), line.clone());
        std::thread::spawn(move || {
            let step = crate::session::begin(&line).ok().map(|(s, _)| Arc::new(Mutex::new(s)));
            for need in nrx {
                let (atx, arx) = channel::<Value>();
                let (env2, line2, step2) = (env.clone(), line.clone(), step.clone());
                std::thread::spawn(move || {
                    let _ = atx.send(answer(&env2, &line2, step2, need));
                });
                let a = arx.recv_timeout(Duration::from_secs_f64(NEED_WAIT_S)).unwrap_or_else(|_| json!({}));
                let mut g = lock(&stdin);
                let failed = match g.as_mut() {
                    Some(i) => i.write_all(line_of(&a).as_bytes()).and_then(|_| i.flush()).is_err(),
                    None => break,
                };
                if failed {
                    *g = None;
                }
            }
        });
    }
    // the reader: every stdout line to the machine, then the exit code once
    {
        let (tx, child) = (tx.clone(), child.clone());
        std::thread::spawn(move || {
            for l in BufReader::new(stdout).lines().map_while(Result::ok) {
                if !l.trim().is_empty() {
                    let _ = tx.send(Msg::Input(Input::Line(g, l)));
                }
            }
            let code = loop {
                if let Ok(Some(s)) = lock(&child).try_wait() {
                    break s.code().unwrap_or(-1);
                }
                std::thread::sleep(Duration::from_millis(50));
            };
            let _ = tx.send(Msg::Input(Input::Exited(g, code)));
        });
    }
    Ok(Running { gen: g, child, stdin, needs: ntx })
}

fn answer(env: &Env, line: &crate::line::Line, step: Option<Arc<Mutex<crate::session::Step>>>, need: Line) -> Value {
    let id = &line.credential_target;
    let acct = account(line);
    let settings = lock(&SETTINGS).clone().unwrap_or_else(|| json!({}));
    match need {
        Line::NeedAccess(stale) => {
            let Some(step) = step else { return json!({}) };
            let ctx = crate::session::Ctx { python: &env.python, core: &env.core, data: &env.data, line, version: &env.version };
            let a = crate::session::access_for(&ctx, &mut lock(&step), stale);
            // session.rs keeps the token a minute short of its end already: its `for` is passed on as it is
            match (a["access_token"].as_str(), a["for"].as_u64()) {
                (Some(t), Some(f)) if !t.is_empty() => json!({ "access_token": t, "for": f.max(1) }),
                _ => json!({}),
            }
        }
        Line::NeedKeys => {
            let Some(a) = acct else { return json!({}) };
            answer_keys(match executor_record(id, &a) {
                Lookup::Found(v) => Lookup::Found((v["encKey"].as_str().unwrap_or("").to_string(), v["signSeed"].as_str().unwrap_or("").to_string())),
                Lookup::Absent => Lookup::Absent,
                Lookup::Unreadable => Lookup::Unreadable,
            })
        }
        Line::NeedRequestKey(t) => acct.map(|a| answer_request_key(request_key(id, &a, &t))).unwrap_or_else(|| json!({})),
        Line::NeedToken(t) => answer_token(&settings, &t),
        Line::NeedPlanSwitches => answer_plan_switches(&settings),
        Line::NeedAi => answer_ai(local(env, &json!({ "op": "ai" })).ok().filter(|v| v["ok"] == true).map(|v| v["ai"].clone())),
        Line::NeedSecret(name) => answer_secret(&name, &settings, |n| {
            let t = match n {
                "CLAUDE_API" => Some(crate::secret::target(id)),
                "OPENAI_API_KEY" => crate::ai::target(id, "openai"),
                "GEMINI_API_KEY" => crate::ai::target(id, "gemini"),
                _ => None,
            };
            t.map(|t| lookup(&t)).unwrap_or(Lookup::Absent)
        }),
        _ => json!({}),
    }
}

// ---------------------------------------------------------------- Settings > Account > Apps (`pn_apps`)

fn server_op(env: &Env, line: &crate::line::Line, op: &str, args: &Value) -> Result<Value, String> {
    crate::server::run_step(&env.python, &env.core, &env.data, line, &env.version, MODULE, op, args)
}

fn change(env: &Env, ch: Value) -> Result<Value, String> {
    let r = local(env, &json!({ "op": "change", "change": ch }))?;
    *lock(&SETTINGS) = Some(r["state"].clone());
    refresh();
    Ok(r)
}

/// What the page may see of an answer: never a key (the new token's string goes to the page once, from `create`).
pub fn for_page(mut v: Value) -> Value {
    if let Some(o) = v.as_object_mut() {
        for k in ["request_key", "executor", "session", "enc_private_key", "signing_seed"] {
            o.remove(k);
        }
    }
    v
}

/// Windows Hello before a token is made or revoked (the Mac's Touch ID, 8.1); without Hello the answer is no.
pub type Confirm<'a> = &'a dyn Fn() -> crate::hello::Verdict;

pub fn op(env: &Env, line: &crate::line::Line, op: &str, args: &Value, confirm: Confirm) -> Result<Value, String> {
    let id = &line.credential_target;
    let user = &line.product_name;
    match op {
        "status" => Ok(json!({ "ok": true, "link": status() })),
        "view" => {
            let mut v = local(env, &json!({ "op": "settings" }))?;
            let ex = account(line).map(|a| executor_id(id, &a)).and_then(|l| if let Lookup::Found(x) = l { Some(x) } else { None });
            v["executor_id"] = json!(ex.unwrap_or_default());
            v["link"] = status();
            Ok(for_page(v))
        }
        "change" => {
            let ch = args["change"].clone();
            if ch["what"] == "enabled" {
                let on = ch["on"] == true;
                if !on {
                    // off first: the link stops whatever the server says
                    let r = change(env, ch)?;
                    let _ = server_op(env, line, "set_consent", &json!({ "enabled": false }));
                    return Ok(for_page(r));
                }
                let c = server_op(env, line, "set_consent", &json!({ "enabled": true }))?;
                if c["ok"] != true {
                    return Ok(json!({ "ok": false, "error": "switch_failed" }));
                }
            }
            Ok(for_page(change(env, ch)?))
        }
        "consent" => {
            let c = server_op(env, line, "consent", &json!({}))?;
            // the server is the person's switch: a switch it says is off cannot keep a link open here
            if c["ok"] == true && (c["enabled"] != true || c["allowed_by_organization"] == false) && switch_on(&env.data) {
                change(env, json!({ "what": "enabled", "on": false }))?;
            }
            Ok(for_page(c))
        }
        "tokens" => {
            let t = server_op(env, line, "tokens", &json!({}))?;
            if t["ok"] == true {
                let keep: Vec<Value> = t["items"].as_array().into_iter().flatten().map(|i| i["id"].clone()).collect();
                change(env, json!({ "what": "prune", "keep": keep }))?;
            }
            Ok(for_page(t))
        }
        "create" => {
            let Some(acct) = account(line) else { return Ok(json!({ "ok": false, "error": "signed_out" })) };
            if args["name"].as_str().map(|n| n.trim().is_empty() || n.trim().chars().count() > 80).unwrap_or(true) {
                return Ok(json!({ "ok": false, "error": "bad_name" }));
            }
            if let Some(no) = refused(confirm()) {
                return Ok(no);
            }
            let rec = match executor_record(id, &acct) {
                Lookup::Found(r) => r,
                Lookup::Unreadable => return Ok(json!({ "ok": false, "error": "vault" })),
                Lookup::Absent => {
                    let n = local(env, &json!({ "op": "new_executor" }))?;
                    let r = n["executor"].clone();
                    if n["ok"] != true || save_executor(id, &acct, user, &r).is_err() {
                        return Ok(json!({ "ok": false, "error": "vault" }));
                    }
                    r
                }
            };
            let made = server_op(env, line, "create", &json!({ "name": args["name"], "executor": rec }))?;
            if made["ok"] != true {
                return Ok(for_page(made));
            }
            let tid = made["token_id"].as_str().unwrap_or("").to_string();
            // the server set the id, so the key can only be kept now; without it the token could never be used
            if store_request_key(id, &acct, user, &tid, made["request_key"].as_str().unwrap_or("")).is_err() {
                let _ = server_op(env, line, "revoke", &json!({ "token_id": tid }));
                return Ok(json!({ "ok": false, "error": "vault" }));
            }
            change(env, json!({ "what": "add_token", "id": tid }))?;
            Ok(json!({ "ok": true, "token_id": tid, "token_string": made["token_string"] }))
        }
        "revoke" => {
            let Some(acct) = account(line) else { return Ok(json!({ "ok": false, "error": "signed_out" })) };
            let tid = args["token_id"].as_str().unwrap_or("").to_string();
            if tid.is_empty() {
                return Ok(json!({ "ok": false, "error": "bad_token" }));
            }
            if let Some(no) = refused(confirm()) {
                return Ok(no);
            }
            // the key first: from now on every request of the token is refused here, even when the server still relays it
            let gone = delete_request_key(id, &acct, &tid);
            let r = server_op(env, line, "revoke", &json!({ "token_id": tid }))?;
            if r["ok"] == true {
                change(env, json!({ "what": "remove_token", "id": tid }))?;
            }
            if r["ok"] == true && !gone {
                return Ok(json!({ "ok": false, "error": "vault" }));
            }
            Ok(for_page(r))
        }
        "clear_holds" => local(env, &json!({ "op": "clear_holds" })),
        _ => Err("Unknown step".into()),
    }
}

fn refused(v: crate::hello::Verdict) -> Option<Value> {
    match v {
        crate::hello::Verdict::Verified => None,
        crate::hello::Verdict::Cancelled => Some(json!({ "ok": false, "error": "not_confirmed", "cancelled": true })),
        crate::hello::Verdict::Unavailable => Some(json!({ "ok": false, "error": "not_confirmed", "unavailable": true })),
        crate::hello::Verdict::Failed(_) => Some(json!({ "ok": false, "error": "not_confirmed" })),
    }
}

// ---------------------------------------------------------------- sleep and wake

#[cfg(windows)]
fn watch_power() {
    use windows_sys::Win32::System::Power::{PowerRegisterSuspendResumeNotification, DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS};
    const DEVICE_NOTIFY_CALLBACK: u32 = 2;
    unsafe extern "system" fn on_power(_ctx: *const core::ffi::c_void, kind: u32, _s: *const core::ffi::c_void) -> u32 {
        if let Some(awake) = awake_after(kind) {
            set_awake(awake);
        }
        0
    }
    // the parameters must outlive the registration, which lasts as long as the app
    let params: &'static mut DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS =
        Box::leak(Box::new(DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS { Callback: Some(on_power), Context: std::ptr::null_mut() }));
    let mut handle: *mut core::ffi::c_void = std::ptr::null_mut();
    unsafe {
        PowerRegisterSuspendResumeNotification(DEVICE_NOTIFY_CALLBACK, params as *mut _ as _, &mut handle);
    }
}

#[cfg(not(windows))]
fn watch_power() {}

/// PBT_APMSUSPEND (4) is sleep; PBT_APMRESUMESUSPEND (7) and PBT_APMRESUMEAUTOMATIC (18) are wake.
pub fn awake_after(kind: u32) -> Option<bool> {
    match kind {
        4 => Some(false),
        7 | 18 => Some(true),
        _ => None,
    }
}

// ---------------------------------------------------------------- tests

#[cfg(test)]
mod tests {
    use super::*;

    fn on(account: &str) -> Conditions {
        Conditions { signed_in: true, switch_on: true, awake: true, account: account.into() }
    }

    /// The machine up to a running process with gen 1.
    fn running() -> Machine {
        let mut m = Machine::default();
        assert_eq!(m.handle(Input::Conditions(on("a")), 0.0), vec![Effect::CheckExecutor, Effect::Status(Status::Connecting)]);
        assert_eq!(m.handle(Input::ExecutorChecked(Lookup::Found("ex_01".into())), 0.1), vec![Effect::Spawn(1, "ex_01".into())]);
        assert_eq!(m.handle(Input::Line(1, r#"{"event": "up"}"#.into()), 0.5), vec![Effect::Status(Status::Connected)]);
        m
    }

    #[test]
    fn off_by_default_nothing_is_started_or_read() {
        let mut m = Machine::default();
        let off = Conditions { switch_on: false, ..on("a") };
        assert_eq!(m.handle(Input::Conditions(off), 0.0), vec![]);
        assert_eq!(m.phase, Phase::Idle);
        assert_eq!(m.status, Status::Off);
    }

    #[test]
    fn switch_off_sign_out_another_account_and_sleep_stop_it_within_5_seconds() {
        for change in [
            Conditions { switch_on: false, ..on("a") },
            Conditions { signed_in: false, account: String::new(), ..on("a") },
            on("b"),
            Conditions { awake: false, ..on("a") },
        ] {
            let mut m = running();
            let e = m.handle(Input::Conditions(change.clone()), 10.0);
            assert_eq!(e[..2], [Effect::Stop(1), Effect::ScheduleTerminate(1, TERMINATE_AFTER_S)], "{change:?}");
            assert!(TERMINATE_AFTER_S < 5.0);
            assert_eq!(m.handle(Input::TerminateDue(1), 14.0), vec![Effect::Terminate(1)]);
            let after = m.handle(Input::Exited(1, 1), 14.1);
            if change.account == "b" {
                assert_eq!(after, vec![Effect::CheckExecutor], "another account: its own executor"); // status already connecting
            } else {
                assert_eq!(m.status, Status::Off);
                assert!(!after.iter().any(|x| matches!(x, Effect::CheckExecutor | Effect::Spawn(..))));
            }
        }
    }

    #[test]
    fn no_executor_yet_is_not_ready_until_a_token_is_made() {
        let mut m = Machine::default();
        m.handle(Input::Conditions(on("a")), 0.0);
        assert_eq!(m.handle(Input::ExecutorChecked(Lookup::Absent), 0.1), vec![Effect::Status(Status::NotReady)]);
        assert_eq!(m.handle(Input::Refresh, 1.0), vec![Effect::CheckExecutor, Effect::Status(Status::Connecting)]);
    }

    #[test]
    fn a_dead_process_comes_back_after_a_growing_pause_and_a_refused_start_or_the_servers_word_holds() {
        let mut m = running();
        assert_eq!(m.handle(Input::Exited(1, 1), 1.0), vec![Effect::Schedule(1, 1.0), Effect::Status(Status::Reconnecting(1))]);
        assert_eq!(m.handle(Input::Timer(1), 2.0), vec![Effect::CheckExecutor, Effect::Status(Status::Connecting)]);
        m.handle(Input::ExecutorChecked(Lookup::Found("ex_01".into())), 2.1);
        assert_eq!(m.handle(Input::Exited(2, 1), 3.0)[0], Effect::Schedule(2, 2.0));
        // the server's word: not started again until the switch goes off and on
        let mut m = running();
        m.handle(Input::Line(1, r#"{"event": "stopped", "why": "replaced"}"#.into()), 1.0);
        assert_eq!(m.handle(Input::Exited(1, 0), 1.1), vec![Effect::Status(Status::Stopped("replaced".into()))]);
        assert_eq!(m.handle(Input::Conditions(on("a")), 2.0), vec![]);
        m.handle(Input::Conditions(Conditions { switch_on: false, ..on("a") }), 3.0);
        assert_eq!(m.handle(Input::Conditions(on("a")), 4.0)[0], Effect::CheckExecutor);
        // a start the process refused (exit 2)
        let mut m = running();
        assert_eq!(m.handle(Input::Exited(1, BAD_START_CODE), 1.0), vec![Effect::Status(Status::Failed)]);
    }

    #[test]
    fn needs_are_answered_only_while_running_and_an_unknown_need_gets_nothing() {
        let mut m = running();
        assert_eq!(m.handle(Input::Line(1, r#"{"need": "keys"}"#.into()), 1.0), vec![Effect::Answer(1, Line::NeedKeys)]);
        assert_eq!(m.handle(Input::Line(1, r#"{"need": "something_new"}"#.into()), 1.0), vec![Effect::AnswerNothing(1)]);
        assert_eq!(m.handle(Input::Line(9, r#"{"need": "keys"}"#.into()), 1.0), vec![], "another run's line");
        assert_eq!(m.handle(Input::Line(1, r#"{"event": "revoked", "token_id": "tok_mike"}"#.into()), 1.0), vec![Effect::DeleteRequestKey("tok_mike".into())]);
        m.handle(Input::Conditions(Conditions { switch_on: false, ..on("a") }), 2.0);
        assert_eq!(m.handle(Input::Line(1, r#"{"need": "keys"}"#.into()), 2.1), vec![], "stopping: no answer");
    }

    fn fill(v: &Value, vals: &Value) -> Value {
        match v {
            Value::String(s) if s.starts_with('<') && s.ends_with('>') => vals[&s[1..s.len() - 1]].clone(),
            Value::Object(o) => Value::Object(o.iter().map(|(k, x)| (k.clone(), fill(x, vals))).collect()),
            Value::Array(a) => Value::Array(a.iter().map(|x| fill(x, vals)).collect()),
            x => x.clone(),
        }
    }

    /// The Mac's shared fixture: the lines the supervisor writes for each need from the stores there. The token and
    /// plan answers read the settings as the core decodes them (`apps_shell.decode`), so the fixture's settings are
    /// given here decoded, with the routes in the core's order.
    #[test]
    fn the_pipe_answers_are_the_shared_fixtures_lines() {
        let fix: Value = serde_json::from_str(include_str!("../../../../Fixtures/pb385_link_answers.json")).unwrap();
        let stores = &fix["stores"];
        let vals = json!({ "access": "acc-canary", "enc": "ZW5j", "seed": "c2VlZA==", "request_key": "cms=", "claude_key": "canary-claude-key", "ai": stores["ai"] });
        let mut decoded = stores["settings"].clone();
        decoded["tokens"]["tok_mike"]["routes"] = json!(["code", "local"]);
        for c in fix["cases"].as_array().unwrap() {
            let need = &c["need"];
            let got = match parse(&need.to_string()) {
                Some(Line::NeedAccess(_)) => answer_access(Some(("acc-canary".into(), 900.0))),
                Some(Line::NeedKeys) => answer_keys(Lookup::Found(("ZW5j".into(), "c2VlZA==".into()))),
                Some(Line::NeedRequestKey(t)) => answer_request_key(if t == "tok_mike" { Lookup::Found("cms=".into()) } else { Lookup::Absent }),
                Some(Line::NeedToken(t)) => answer_token(&decoded, &t),
                Some(Line::NeedPlanSwitches) => answer_plan_switches(&decoded),
                Some(Line::NeedAi) => answer_ai(Some(stores["ai"].clone())),
                Some(Line::NeedSecret(n)) => answer_secret(&n, &decoded, |_| Lookup::Found("canary-claude-key".into())),
                _ => json!({}),
            };
            assert_eq!(got, fill(&c["answer"], &vals), "{need}");
        }
        // with "Apps may use my API keys" on, the key; a key that cannot be read is no answer
        decoded["appsMayUseKeys"] = json!(true);
        assert_eq!(answer_secret("CLAUDE_API", &decoded, |_| Lookup::Found("k".into())), json!({ "value": "k" }));
        assert_eq!(answer_secret("CLAUDE_API", &decoded, |_| Lookup::Unreadable), json!({}));
        assert_eq!(answer_access(None), json!({}));
    }

    #[test]
    fn the_start_line_says_windows_and_carries_no_key() {
        let s = start_line("https://api.example.com", "ex_01", Path::new("C:/data/state"), "0.37.0");
        assert_eq!(s["platform"], "windows");
        let mut keys = s.as_object().unwrap().keys().cloned().collect::<Vec<_>>();
        keys.sort();
        assert_eq!(keys, ["app_version", "executor_id", "platform", "server_url", "state_dir"]);
    }

    #[test]
    fn the_vault_names_hold_no_email_and_log_lines_no_value() {
        let a = account_key("Mike@Example.com ");
        assert_eq!(a, account_key("mike@example.com"));
        assert_eq!(a.len(), 16);
        let t = executor_target("pm.bodco.pacenote.dev", &a);
        assert!(!t.contains("mike") && !t.contains('@'));
        assert_eq!(request_key_target("x", &a, "tok/../1"), format!("x/apps/{a}/rk/tok1"));
        assert_ne!(account_key("emily@example.com"), a);
        for l in LOG {
            assert!(!l.contains('{') && l.starts_with("apps link: "), "{l}");
        }
    }

    #[test]
    fn the_link_runs_without_any_secret_in_its_environment_or_a_console() {
        let env = Env { python: "python".into(), core: "C:/core".into(), data: "C:/data".into(), version: "0".into() };
        let c = core_command(&env, LINK_MODULE, &["serve"]);
        let removed: Vec<String> = c.get_envs().filter(|(_, v)| v.is_none()).map(|(k, _)| k.to_string_lossy().into_owned()).collect();
        for k in HIDDEN_ENV {
            assert!(removed.contains(&k.to_string()), "{k}");
        }
        assert_eq!(c.get_args().map(|a| a.to_string_lossy().into_owned()).collect::<Vec<_>>(), ["-u", "-m", LINK_MODULE, "serve"]);
    }

    #[test]
    fn the_page_never_gets_a_key_and_a_token_needs_windows_hello() {
        let v = for_page(json!({ "ok": true, "token_id": "tok_1", "request_key": "cms=", "executor": { "encKey": "ZQ==" }, "session": {} }));
        assert_eq!(v, json!({ "ok": true, "token_id": "tok_1" }));
        assert_eq!(refused(crate::hello::Verdict::Verified), None);
        assert_eq!(refused(crate::hello::Verdict::Unavailable).unwrap()["unavailable"], true);
        assert_eq!(refused(crate::hello::Verdict::Cancelled).unwrap()["cancelled"], true);
        // without Windows Hello nothing is made: the answer comes before any vault or server step
        // a test entry of its own: the test never reads the session saved on this computer
        let env = Env { python: "no-python-here".into(), core: "C:/none".into(), data: std::env::temp_dir(), version: "0".into() };
        let mut line = crate::line::current();
        line.credential_target = format!("io.github.bodco.pacenote.test-{}/apps-hello", std::process::id());
        let no = || crate::hello::Verdict::Unavailable;
        assert_eq!(account(&line), None);
        assert_eq!(op(&env, &line, "create", &json!({ "name": "Mike" }), &no).unwrap()["error"], "signed_out");
        #[cfg(windows)]
        {
            let target = crate::account::session_target(&line.credential_target);
            let s = json!({ "refresh_token": "test-only", "email": "mike@example.com", "name": "", "user_id": "u-1", "device_id": "d-1" });
            crate::secret::set(&target, "Pacenote test", &s.to_string()).unwrap();
            let signed_in = account(&line);
            let made = op(&env, &line, "create", &json!({ "name": "Mike" }), &no);
            let blank = op(&env, &line, "create", &json!({ "name": " " }), &no);
            crate::secret::delete(&target).unwrap();
            assert_eq!(signed_in, Some(account_key("mike@example.com")));
            assert_eq!(made.unwrap()["error"], "not_confirmed");
            assert_eq!(blank.unwrap()["error"], "bad_name");
        }
    }

    #[test]
    fn sleep_and_wake_are_read_from_the_power_events() {
        assert_eq!(awake_after(4), Some(false));
        assert_eq!(awake_after(7), Some(true));
        assert_eq!(awake_after(18), Some(true));
        assert_eq!(awake_after(10), None);
    }

    #[test]
    #[cfg(windows)]
    fn a_request_key_round_trips_through_credential_manager_and_a_missing_one_is_absent() {
        let id = format!("io.github.bodco.pacenote.test-{}", std::process::id());
        let a = account_key("mike@example.com");
        assert_eq!(request_key(&id, &a, "tok_1"), Lookup::Absent);
        assert_eq!(executor_id(&id, &a), Lookup::Absent);
        store_request_key(&id, &a, "Pacenote test", "tok_1", "cms=").unwrap();
        assert_eq!(request_key(&id, &a, "tok_1"), Lookup::Found("cms=".into()));
        assert!(delete_request_key(&id, &a, "tok_1"));
        assert!(delete_request_key(&id, &a, "tok_1"), "gone already is gone");
        assert_eq!(request_key(&id, &a, "tok_1"), Lookup::Absent);
        save_executor(&id, &a, "Pacenote test", &json!({ "executorID": "ex_01", "encKey": "ZQ==", "signSeed": "cw==" })).unwrap();
        assert_eq!(executor_id(&id, &a), Lookup::Found("ex_01".into()));
        crate::secret::delete(&executor_target(&id, &a)).unwrap();
    }
}
