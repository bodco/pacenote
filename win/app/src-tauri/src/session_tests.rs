//! The saved session under steps that run side by side: the real core against a small server on 127.0.0.1 with
//! pacenote-server's refresh rule (the current token, or the previous one within the grace, gives a new pair; anything
//! else ends the device). Each test has its own Credential Manager entry and data folder. Python: PN_TEST_PYTHON, else
//! `python`.
use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::PathBuf;
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::time::Duration;

use crate::{account, hello, line::Line, secret, server};

static ONE_AT_A_TIME: Mutex<()> = Mutex::new(());
const TEAM: &str = "livetips_m0.team_calls";
/// How long a held request waits for the test, and the test for it. A step cold-starts two Python processes (the step
/// and the shell's refresh); under a loaded PC (the full core suite beside it) 60 s was not always enough. A request
/// that the deadline let go instead of the test is a failure of its own (`expired`), so the order a test checks stays
/// the order it ran in.
const HOLD: Duration = Duration::from_secs(300);

#[derive(Default, Clone)]
struct Device {
    current: String,
    previous: String,
    revoked: bool,
}

#[derive(Default)]
struct World {
    devices: Vec<Device>,
    /// access token -> (device, refused)
    access: HashMap<String, (usize, bool)>,
    issued: usize,
    /// refresh requests as the server judged them: current, previous, reuse
    refreshes: Vec<&'static str>,
    requests: usize,
    /// The next request of this path waits until `open`; a held /v1/me is then answered 401 when `refuse`.
    hold: Option<&'static str>,
    held: bool,
    open: bool,
    refuse: bool,
    /// A held request went on because the deadline passed, not because the test released it.
    expired: bool,
}

struct Fake {
    world: Mutex<World>,
    change: Condvar,
}

impl Fake {
    fn world(&self) -> MutexGuard<'_, World> {
        self.world.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn pair(w: &mut World, device: usize) -> Value {
        w.issued += 1;
        let (r, a) = (format!("pnr_{}", w.issued), format!("pna_{}", w.issued));
        w.access.insert(a.clone(), (device, false));
        w.devices[device].current = r.clone();
        json!({ "access_token": a, "refresh_token": r, "access_expires_in": 900, "refresh_expires_in": 5184000 })
    }

    fn sign_in(w: &mut World) -> Value {
        w.devices.push(Device::default());
        let d = w.devices.len() - 1;
        Self::pair(w, d)
    }

    fn answer(&self, path: &str, bearer: &str, body: &Value) -> (u16, Value) {
        let mut w = self.world();
        w.requests += 1;
        // judged when it came: a request held after that is still answered
        let who = w.access.get(bearer).copied().filter(|(d, off)| !*off && !w.devices[*d].revoked);
        let mut refuse = false;
        if w.hold == Some(path) {
            w.hold = None;
            w.held = true;
            self.change.notify_all();
            w = self.change.wait_timeout_while(w, HOLD, |w| !w.open).unwrap().0;
            w.expired |= !w.open;
            refuse = w.refuse;
        }
        match path {
            "/v1/auth/email/login" => (200, Self::sign_in(&mut w)),
            "/v1/auth/refresh" => {
                let t = body["refresh_token"].as_str().unwrap_or("").to_string();
                let Some(d) = (0..w.devices.len()).find(|d| t.starts_with("pnr_") && w.devices[*d].knows(&t)) else {
                    // a token no longer current or previous: the real server finds its device and ends it
                    w.refreshes.push("reuse");
                    if let Some(d) = w.devices.last_mut() {
                        d.revoked = true;
                    }
                    return (401, json!({ "type": "refresh_reuse" }));
                };
                if w.devices[d].revoked {
                    w.refreshes.push("revoked");
                    return (401, json!({ "type": "session_ended" }));
                }
                if w.devices[d].current == t {
                    w.devices[d].previous = t;
                    w.refreshes.push("current");
                } else {
                    w.refreshes.push("previous"); // the replay: a new current one, the previous one stays
                }
                (200, Self::pair(&mut w, d))
            }
            "/v1/me" | "/v1/auth/logout" if who.is_none() || refuse => {
                if let Some(a) = w.access.get_mut(bearer) {
                    a.1 = true;
                }
                (401, json!({ "type": "unauthorized" }))
            }
            "/v1/auth/logout" => {
                w.devices[who.unwrap().0].revoked = true;
                (200, json!({}))
            }
            "/v1/me" => (200, json!({ "user": { "id": "u-1", "email": "mike@example.com", "name": "Mike" }, "organizations": [] })),
            _ => (404, json!({})),
        }
    }

    fn serve(self: &Arc<Self>, mut c: TcpStream) {
        let mut r = BufReader::new(c.try_clone().unwrap());
        let (mut first, mut len, mut bearer) = (String::new(), 0, String::new());
        let _ = r.read_line(&mut first);
        loop {
            let mut h = String::new();
            if r.read_line(&mut h).unwrap_or(0) == 0 || h.trim().is_empty() {
                break;
            }
            let (k, v) = h.trim().split_once(':').unwrap_or(("", ""));
            match k.to_ascii_lowercase().as_str() {
                "content-length" => len = v.trim().parse().unwrap_or(0),
                "authorization" => bearer = v.trim().trim_start_matches("Bearer ").to_string(),
                _ => {}
            }
        }
        let mut body = vec![0; len];
        let _ = r.read_exact(&mut body);
        let path = first.split_whitespace().nth(1).unwrap_or("").split('?').next().unwrap_or("").to_string();
        let (code, o) = self.answer(&path, &bearer, &serde_json::from_slice(&body).unwrap_or_default());
        let o = o.to_string();
        let _ = write!(c, "HTTP/1.1 {code} X\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{o}", o.len());
    }
}

impl Device {
    fn knows(&self, t: &str) -> bool {
        self.current == t || self.previous == t
    }
}

/// One signed-in line with its own server, credential entry and data folder.
struct Rig {
    fake: Arc<Fake>,
    line: Line,
    data: PathBuf,
    _one: MutexGuard<'static, ()>,
}

impl Rig {
    fn new(name: &str) -> Rig {
        let one = ONE_AT_A_TIME.lock().unwrap_or_else(|e| e.into_inner());
        hello::set_unlocked(false);
        let fake = Arc::new(Fake { world: Mutex::new(World::default()), change: Condvar::new() });
        let l = TcpListener::bind("127.0.0.1:0").unwrap();
        let mut line = crate::line::current();
        line.api = format!("http://{}", l.local_addr().unwrap());
        line.credential_target = format!("io.github.bodco.pacenote.test-{}/{name}", std::process::id());
        let f = fake.clone();
        std::thread::spawn(move || {
            for c in l.incoming().flatten() {
                let f = f.clone();
                std::thread::spawn(move || f.serve(c));
            }
        });
        let data = std::env::temp_dir().join(format!("pn-session-{name}-{}", std::process::id()));
        std::fs::create_dir_all(data.join("state")).unwrap();
        let rig = Rig { fake, line, data, _one: one };
        let t = Fake::sign_in(&mut rig.fake.world());
        rig.save(&t);
        rig
    }

    fn save(&self, pair: &Value) {
        let s = json!({ "refresh_token": pair["refresh_token"], "email": "mike@example.com", "name": "", "user_id": "u-1", "device_id": "d-1" });
        secret::set(&account::session_target(&self.line.credential_target), "Pacenote test", &s.to_string()).unwrap();
    }

    fn saved(&self) -> Option<String> {
        secret::get(&account::session_target(&self.line.credential_target)).unwrap()
            .map(|s| serde_json::from_str::<Value>(&s).unwrap()["refresh_token"].as_str().unwrap().to_string())
    }

    fn core() -> (PathBuf, PathBuf) {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("..");
        (std::env::var_os("PN_TEST_PYTHON").map(PathBuf::from).unwrap_or_else(|| "python".into()), root)
    }

    fn account(&self, req: Value) -> Value {
        let (py, core) = Self::core();
        Self::clean(account::run(&py, &core, &self.data, &self.line, "0.0.0", &req).unwrap())
    }

    fn status(&self) -> Value {
        self.account(json!({ "op": "status" }))
    }

    /// A server step (Team calls: the organizations, one GET /v1/me).
    fn step(&self) -> Value {
        let (py, core) = Self::core();
        Self::clean(server::run(&py, &core, &self.data, &self.line, "0.0.0", TEAM, "orgs", &json!({})).unwrap())
    }

    /// No answer for the page carries a token.
    fn clean(a: Value) -> Value {
        let t = a.to_string();
        assert!(!t.contains("pnr_") && !t.contains("pna_") && a.get("session").is_none(), "a token in an answer");
        a
    }

    fn hold(&self, path: &'static str) {
        self.fake.world().hold = Some(path);
    }

    /// Waits until the held request reached the fake server. A step that answered without reaching it fails at once,
    /// with its answer, instead of after the whole HOLD.
    fn wait_held<'s>(&self, step: std::thread::ScopedJoinHandle<'s, Value>) -> std::thread::ScopedJoinHandle<'s, Value> {
        let until = std::time::Instant::now() + HOLD;
        loop {
            let w = self.fake.world();
            let (w, _) = self.fake.change.wait_timeout_while(w, Duration::from_millis(200), |w| !w.held).unwrap();
            if w.held {
                return step;
            }
            drop(w);
            if step.is_finished() {
                panic!("the step answered before it reached the server: {:?}", step.join());
            }
            assert!(std::time::Instant::now() < until, "the step did not reach the server");
        }
    }

    fn release(&self, refuse: bool) {
        let mut w = self.fake.world();
        assert!(!w.expired, "the held request went on before the test released it");
        (w.open, w.refuse) = (true, refuse);
        self.fake.change.notify_all();
    }

    /// Signed in, and the saved token is the one the server would take next.
    fn assert_alive(&self) {
        let w = self.fake.world();
        let d = w.devices.last().unwrap();
        assert!(!d.revoked, "the server ended the session: {:?}", w.refreshes);
        assert_eq!(self.saved().as_deref(), Some(d.current.as_str()), "the saved token is not the last one issued: {:?}", w.refreshes);
    }
}

impl Drop for Rig {
    fn drop(&mut self) {
        fn files(d: &std::path::Path, out: &mut Vec<PathBuf>) {
            for e in std::fs::read_dir(d).into_iter().flatten().flatten() {
                if e.path().is_dir() { files(&e.path(), out) } else { out.push(e.path()) }
            }
        }
        let mut all = vec![];
        files(&self.data, &mut all);
        let leak = all.iter().any(|p| {
            let t = String::from_utf8_lossy(&std::fs::read(p).unwrap_or_default()).into_owned();
            t.contains("pnr_") || t.contains("pna_")
        });
        hello::set_unlocked(false);
        let _ = secret::delete(&account::session_target(&self.line.credential_target));
        let _ = secret::delete(&hello::lock_target(&self.line.credential_target));
        let _ = std::fs::remove_dir_all(&self.data);
        if !std::thread::panicking() {
            assert!(!self.fake.world().expired, "a held request went on before the test released it");
            assert!(!leak, "a token in a file of the data folder");
        }
    }
}

#[test]
fn a_step_that_ends_last_does_not_bring_an_older_session_back() {
    let r = Rig::new("last");
    r.hold("/v1/me");
    std::thread::scope(|s| {
        let slow = r.wait_held(s.spawn(|| r.step()));
        assert_eq!(r.status()["signed_in"], true);
        r.release(false);
        assert_eq!(slow.join().unwrap()["ok"], true);
    });
    r.assert_alive();
    assert_eq!(r.status()["signed_in"], true, "signed out without the person signing out");
    r.assert_alive();
}

#[test]
fn steps_at_once_spend_the_refresh_token_once() {
    let r = Rig::new("many");
    std::thread::scope(|s| {
        let all: Vec<_> = (0..6).map(|i| s.spawn({ let r = &r; move || if i % 2 == 0 { r.status() } else { r.step() } })).collect();
        for t in all {
            assert_eq!(t.join().unwrap()["ok"], true);
        }
    });
    r.assert_alive();
    assert_eq!(r.fake.world().refreshes, ["current"]);
}

#[test]
fn a_long_step_gets_its_next_token_after_others_ran() {
    let r = Rig::new("long");
    r.hold("/v1/me");
    std::thread::scope(|s| {
        let long = r.wait_held(s.spawn(|| r.step()));
        assert_eq!(r.status()["signed_in"], true);
        r.release(true); // its access token ran out
        assert_eq!(long.join().unwrap()["ok"], true);
    });
    r.assert_alive();
    assert_eq!(r.status()["signed_in"], true);
    r.assert_alive();
}

#[test]
fn a_late_refusal_does_not_end_a_newer_sign_in() {
    let r = Rig::new("late");
    r.fake.world().devices[0].revoked = true;
    r.hold("/v1/auth/refresh");
    std::thread::scope(|s| {
        let old = r.wait_held(s.spawn(|| r.step()));
        let a = r.account(json!({ "op": "login", "email": "emily@example.com", "password": "test only" }));
        assert_eq!(a["ok"], true);
        r.release(false);
        assert_eq!(old.join().unwrap()["ok"], false);
    });
    r.assert_alive();
    assert_eq!(r.status()["signed_in"], true);
}

#[test]
fn a_step_that_outlives_the_sign_out_does_not_sign_in_again() {
    let r = Rig::new("out");
    r.hold("/v1/me");
    std::thread::scope(|s| {
        let slow = r.wait_held(s.spawn(|| r.step()));
        assert_eq!(r.account(json!({ "op": "logout" }))["signed_in"], false);
        assert_eq!(r.saved(), None);
        r.release(false);
        assert_eq!(slow.join().unwrap()["ok"], true);
    });
    assert_eq!(r.saved(), None);
    assert!(r.fake.world().devices[0].revoked, "the server was told");
    assert_eq!(r.status()["signed_in"], false);
}

#[test]
fn a_session_the_server_ended_is_forgotten() {
    let r = Rig::new("ended");
    r.fake.world().devices[0].revoked = true;
    let a = r.status();
    assert_eq!((&a["signed_in"], &a["ended"]), (&json!(false), &json!(true)));
    assert_eq!(r.saved(), None);
}

#[test]
fn offline_keeps_the_session() {
    let mut r = Rig::new("offline");
    let before = r.saved();
    let l = TcpListener::bind("127.0.0.1:0").unwrap();
    r.line.api = format!("http://{}", l.local_addr().unwrap());
    drop(l); // nobody listens there
    let a = r.status();
    assert_eq!((&a["signed_in"], &a["offline"]), (&json!(true), &json!(true)));
    assert_eq!(a["account"]["email"], "mike@example.com");
    assert_eq!(r.step()["offline"], true);
    assert_eq!(r.saved(), before);
}

#[test]
fn windows_hello_s_lock_holds_every_step_and_sign_out_still_works() {
    let r = Rig::new("hello");
    secret::set(&hello::lock_target(&r.line.credential_target), "Pacenote test", "1").unwrap();
    assert_eq!(r.status()["locked"], true);
    assert_eq!(r.step()["error"], "locked");
    assert_eq!(r.fake.world().requests, 0);
    assert_eq!(r.account(json!({ "op": "logout" }))["ok"], true);
    assert_eq!(r.saved(), None);
}
