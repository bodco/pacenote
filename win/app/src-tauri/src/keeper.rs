//! The tips engine's life in a call: an engine that dies is started again once, in the background; one that dies again
//! soon after is left down and the person is told, with Try again (QA live 0.36.1: an unwritable tips file ended the
//! engine at its first line, and a 16 min call went on with no tips and no word about it).
//!
//! `step` never waits: the start itself (a key, settings, project memory, the process) takes seconds and runs in a
//! thread, so the transcript, the recording and the notes go on. The Mac restarts up to five times
//! (CallEngine.sidecarRestarts); here it is once per failure.

use crate::tips::Engine;
use std::process::Child;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, SystemTime};

/// An engine that ran this long after a restart is well again: its next death is a new failure with its own restart.
pub const CALM: Duration = Duration::from_secs(300);
/// An engine that never says it listens is taken as running after this.
const READY_AT_MOST: Duration = Duration::from_secs(60);

pub type Launch = Box<dyn FnOnce() -> Result<Child, Engine> + Send>;

enum Start {
    Going,
    /// The call ended meanwhile: the thread ends what it started.
    Cancelled,
    Done(Result<Child, Engine>),
}

fn stop(mut c: Child) {
    let _ = c.kill();
    let _ = c.wait();
}

pub struct Keeper {
    child: Option<Child>,
    start: Option<Arc<Mutex<Start>>>,
    /// The last restart, by itself or by Try again.
    restarted: Option<Instant>,
    /// The restarted engine is up but does not listen yet.
    waits: Option<(Instant, SystemTime)>,
    calm: Duration,
}

impl Keeper {
    pub fn new(calm: Duration) -> Self {
        Keeper { child: None, start: None, restarted: None, waits: None, calm }
    }

    pub fn first(&mut self, c: Child) {
        self.child = Some(c);
    }

    fn begin(&mut self, launch: Launch) -> Engine {
        self.restarted = Some(Instant::now());
        self.waits = None;
        let s = Arc::new(Mutex::new(Start::Going));
        self.start = Some(s.clone());
        std::thread::spawn(move || {
            let r = launch();
            let Ok(mut g) = s.lock() else { return };
            if matches!(*g, Start::Cancelled) {
                if let Ok(c) = r {
                    stop(c);
                }
            } else {
                *g = Start::Done(r);
            }
        });
        Engine::Restarting
    }

    /// One look at the engine; what it became when that changed. `going`: the call still records (asked only when the
    /// engine ended, because the engine ends with the call too). `retry`: the person pressed Try again. `listens`: the
    /// engine started since that time reads the call.
    pub fn step(&mut self, retry: bool, going: impl Fn() -> bool, listens: impl Fn(SystemTime) -> bool, launch: impl FnOnce() -> Launch) -> Option<Engine> {
        if let Some(s) = self.start.clone() {
            let done = match s.lock() {
                Ok(mut g) if matches!(*g, Start::Done(_)) => std::mem::replace(&mut *g, Start::Cancelled),
                _ => return None,
            };
            self.start = None;
            return match done {
                Start::Done(Ok(c)) => {
                    self.child = Some(c);
                    self.waits = Some((Instant::now(), SystemTime::now()));
                    None
                }
                Start::Done(Err(e)) => Some(e),
                _ => None,
            };
        }
        match self.child.as_mut().map(|c| c.try_wait()) {
            Some(Ok(Some(_))) => {
                if !going() {
                    return None; // the call's end: `take` hands the finished child over as before
                }
                self.child = None;
                self.waits = None;
                if self.restarted.is_some_and(|t| t.elapsed() < self.calm) {
                    return Some(Engine::Failed);
                }
                Some(self.begin(launch()))
            }
            Some(_) => {
                let (at, since) = self.waits?;
                if at.elapsed() < READY_AT_MOST && !listens(since) {
                    return None;
                }
                self.waits = None;
                Some(Engine::Running)
            }
            None if retry => Some(self.begin(launch())),
            None => None,
        }
    }

    /// The call ended: the engine to wait for. One that is still starting is ended by its own thread.
    pub fn take(&mut self) -> Option<Child> {
        if let Some(s) = self.start.take() {
            if let Ok(mut g) = s.lock() {
                if let Start::Done(Ok(c)) = std::mem::replace(&mut *g, Start::Cancelled) {
                    self.child = Some(c);
                }
            }
        }
        self.child.take()
    }
}

/// The engine touches `state\listener` once it reads the call (live.LiveRun.touch_state).
pub fn listens(state: &std::path::Path, since: SystemTime) -> bool {
    std::fs::metadata(state.join("listener")).and_then(|m| m.modified()).is_ok_and(|t| t >= since)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::{Command, Stdio};
    use std::sync::atomic::{AtomicUsize, Ordering};

    fn quiet(mut c: Command) -> Child {
        c.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).spawn().unwrap()
    }

    /// An engine that runs until it is killed.
    fn lives() -> Child {
        let mut c = Command::new("ping");
        c.args(["-n", "60", "127.0.0.1"]);
        quiet(c)
    }

    /// The engine's first write: it dies when the tips file cannot be written, else it runs.
    fn writes(f: &std::path::Path) -> Child {
        match std::fs::OpenOptions::new().append(true).open(f) {
            Ok(_) => lives(),
            Err(_) => {
                let mut c = Command::new("cmd");
                c.args(["/C", "exit 1"]);
                quiet(c)
            }
        }
    }

    /// Steps until the state changes to `want`; every other change on the way fails the test.
    fn until(k: &mut Keeper, want: Engine, retry: bool, make: impl Fn() -> Launch) {
        let t = Instant::now();
        let mut retry = retry;
        while t.elapsed() < Duration::from_secs(20) {
            if let Some(e) = k.step(std::mem::take(&mut retry), || true, |_| true, &make) {
                assert_eq!(e, want);
                return;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        panic!("no {want:?}");
    }

    fn quiet_for(k: &mut Keeper, make: impl Fn() -> Launch) {
        for _ in 0..10 {
            assert_eq!(k.step(false, || true, |_| true, &make), None);
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    #[test]
    fn a_killed_engine_is_started_once_and_a_second_death_is_told() {
        let n = Arc::new(AtomicUsize::new(0));
        let make = || -> Launch {
            let n = n.clone();
            Box::new(move || {
                n.fetch_add(1, Ordering::SeqCst);
                Ok(lives())
            })
        };
        let mut k = Keeper::new(CALM);
        k.first(lives());
        quiet_for(&mut k, make);
        k.child.as_mut().unwrap().kill().unwrap();
        until(&mut k, Engine::Restarting, false, make);
        until(&mut k, Engine::Running, false, make);
        assert_eq!(n.load(Ordering::SeqCst), 1);
        k.child.as_mut().unwrap().kill().unwrap();
        until(&mut k, Engine::Failed, false, make);
        quiet_for(&mut k, make); // no loop: nothing starts until the person asks
        assert_eq!(n.load(Ordering::SeqCst), 1);
        until(&mut k, Engine::Restarting, true, make);
        until(&mut k, Engine::Running, false, make);
        assert_eq!(n.load(Ordering::SeqCst), 2);
        stop(k.take().unwrap());
    }

    #[test]
    fn an_unwritable_tips_file_ends_in_one_restart_and_try_again_works_once_it_is_writable() {
        let d = std::env::temp_dir().join(format!("pn-keeper-{}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        let f = d.join("call.app.tips.jsonl");
        std::fs::write(&f, "{\"kind\":\"tip\"}\n").unwrap();
        let ro = |on: bool| {
            let mut p = std::fs::metadata(&f).unwrap().permissions();
            p.set_readonly(on);
            std::fs::set_permissions(&f, p).unwrap();
        };
        ro(true);
        let make = || -> Launch {
            let f = f.clone();
            Box::new(move || Ok(writes(&f)))
        };
        let mut k = Keeper::new(CALM);
        k.first(writes(&f));
        until(&mut k, Engine::Restarting, false, make);
        // a short life may be seen as running for a moment before its death is
        let t = Instant::now();
        let last = loop {
            assert!(t.elapsed() < Duration::from_secs(20));
            match k.step(false, || true, |_| false, make) {
                Some(e) => break e,
                None => std::thread::sleep(Duration::from_millis(20)),
            }
        };
        assert_eq!(last, Engine::Failed);
        quiet_for(&mut k, make);
        ro(false);
        until(&mut k, Engine::Restarting, true, make);
        until(&mut k, Engine::Running, false, make);
        assert_eq!(std::fs::read_to_string(&f).unwrap(), "{\"kind\":\"tip\"}\n", "the tips shown stay");
        stop(k.take().unwrap());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn an_engine_well_for_long_gets_a_restart_of_its_own() {
        let make = || -> Launch { Box::new(|| Ok(lives())) };
        let mut k = Keeper::new(Duration::ZERO);
        k.first(lives());
        for _ in 0..2 {
            k.child.as_mut().unwrap().kill().unwrap();
            until(&mut k, Engine::Restarting, false, make);
            until(&mut k, Engine::Running, false, make);
        }
        stop(k.take().unwrap());
    }

    #[test]
    fn a_slow_start_holds_nothing_up_and_the_calls_end_stops_it() {
        let (tx, rx) = std::sync::mpsc::channel::<u32>();
        let mut k = Keeper::new(CALM);
        k.first(lives());
        k.child.as_mut().unwrap().kill().unwrap();
        let make = move || -> Launch {
            let tx = tx.clone();
            Box::new(move || {
                std::thread::sleep(Duration::from_millis(1500));
                let c = lives();
                let _ = tx.send(c.id());
                Ok(c)
            })
        };
        let t = Instant::now();
        until(&mut k, Engine::Restarting, false, &make);
        quiet_for(&mut k, &make);
        assert!(k.take().is_none());
        assert!(t.elapsed() < Duration::from_millis(1400), "the call's loop never waits for the start");
        let pid = rx.recv_timeout(Duration::from_secs(10)).unwrap();
        let t = Instant::now();
        let alive = || String::from_utf8_lossy(&Command::new("tasklist").args(["/FI", &format!("PID eq {pid}")]).output().unwrap().stdout).contains(&pid.to_string());
        while alive() {
            assert!(t.elapsed() < Duration::from_secs(5), "an engine started after the call's end is stopped");
            std::thread::sleep(Duration::from_millis(50));
        }
    }

    #[test]
    fn an_engine_that_ends_with_the_call_is_not_started_again() {
        let mut k = Keeper::new(CALM);
        let mut c = lives();
        c.kill().unwrap();
        c.wait().unwrap();
        k.first(c);
        assert_eq!(k.step(false, || false, |_| true, || -> Launch { panic!("started") }), None);
        assert!(k.take().is_some());
    }
}
