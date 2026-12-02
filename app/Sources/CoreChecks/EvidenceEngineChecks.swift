import Foundation
import LiveTipsCore

/// PB-165: project memory after the app folder moved (02.12: evidence.log full of "nice: <old folder>/.venv/bin/python:
/// No such file or directory"). The old folder is built here only as test data.
func evidenceEnginePB165() {
    let old = "/Users/example/" + "work/Tools/LiveTips"       // the folder before the move (gone)
    let new = "/Users/example/code/Tools/LiveTips"            // the configured appRoot
    let bundle = "/Applications/Pacenote.app/Contents/Resources/engine/spikes/m0"
    var saved = AppConfig.Engine()
    saved.python = old + "/.venv/bin/python"; saved.sidecarPython = old + "/.venv/bin/python"; saved.sidecarDir = old + "/spikes/m0"
    let present: Set<String> = [new + "/.venv/bin/python", bundle]
    let exists = { (p: String) in present.contains(p) }

    // 1. The old path: a run uses the configured app folder's Python and the app's engine, never the saved old one
    guard case let .ready(e, repaired) = EvidenceEngine.plan(saved: saved, appRoot: new, bundleEngine: bundle, exists: exists, isExecutable: exists) else {
        expect(false, "PB-165: a moved app folder still runs"); return
    }
    expect(e.sidecarPython == new + "/.venv/bin/python" && e.sidecarDir == bundle && repaired, "PB-165: the run follows appRoot, not the saved old folder")
    let cmd = EvidenceEngine.command(python: e.sidecarPython, args: ["-m", "livetips_m0.evidence", "pass"], nice: true)
    expect(cmd.executable == "/usr/bin/nice" && cmd.arguments.prefix(3) == ["-n", "10", new + "/.venv/bin/python"]
           && !cmd.arguments.joined(separator: " ").contains("work/Tools"), "PB-165: the nice wrapper gets the resolved Python")
    expect(EvidenceEngine.command(python: "/p", args: ["a"], nice: false) == ("/p", ["a"]), "PB-165: no nice for state-only runs")
    // a saved engine that works stays as it is
    let ok: Set<String> = [old + "/.venv/bin/python", old + "/spikes/m0"]
    expect(EvidenceEngine.plan(saved: saved, appRoot: new, bundleEngine: bundle, exists: { ok.contains($0) }, isExecutable: { ok.contains($0) })
           == .ready(engine: saved, repaired: false), "PB-165: a working saved engine is kept")
    // nothing installed anywhere: missing, with the program named
    expect(EvidenceEngine.plan(saved: saved, appRoot: new, bundleEngine: bundle, exists: { $0 == bundle }, isExecutable: { _ in false })
           == .missing(path: new + "/.venv/bin/python"), "PB-165: a missing Python is reported, not started")
    expect(EvidenceEngine.plan(saved: AppConfig.Engine(), appRoot: new, bundleEngine: bundle, exists: { $0 == new + "/.venv/bin/python" },
                               isExecutable: { $0 == new + "/.venv/bin/python" }) == .missing(path: bundle), "PB-165: a missing engine folder is reported")
    expect(EvidenceEngine.niceMissedProgram(status: 127, nice: true) && !EvidenceEngine.niceMissedProgram(status: 127, nice: false)
           && !EvidenceEngine.niceMissedProgram(status: 1, nice: true), "PB-165: nice's 127 means the program was not found")

    // 2. The backoff: reported once, tried again after minutes, never on every trigger
    var b = EvidenceEngineBackoff()
    let t0 = Date(timeIntervalSince1970: 1_800_000_000)
    expect(b.allows(now: t0), "PB-165: nothing failed, the engine is tried")
    expect(b.failed(path: "/a", engine: saved, now: t0), "PB-165: the first miss is reported")
    expect(!b.allows(now: t0.addingTimeInterval(5)) && !b.allows(now: t0.addingTimeInterval(119)), "PB-165: no retry within seconds")
    expect(b.allows(now: t0.addingTimeInterval(120)), "PB-165: the first retry after 2 minutes")
    expect(!b.failed(path: "/a", engine: saved, now: t0.addingTimeInterval(120)), "PB-165: the same missing path is not reported again")
    expect(!b.allows(now: t0.addingTimeInterval(120 + 299)) && b.allows(now: t0.addingTimeInterval(120 + 300)), "PB-165: then 5 minutes")
    for _ in 0..<10 { b.failed(path: "/a", engine: saved, now: t0) }
    expect(b.nextTry == t0.addingTimeInterval(3600), "PB-165: the wait stops growing at 60 minutes")
    expect(b.failed(path: "/b", engine: saved, now: t0), "PB-165: another missing path is reported")
    var r = b
    r.retryNow()
    expect(r.allows(now: t0) && r.failures == b.failures && r.reported == "/b", "PB-165: Index now or Repair tries at once, the line stays until it starts")
    expect(b.succeeded() && b == EvidenceEngineBackoff() && !b.succeeded(), "PB-165: a started engine clears the backoff once")
    expect(EvidenceEngineBackoff.delays.allSatisfy { $0 >= 120 }, "PB-165: every wait is minutes, not seconds")
    // the gate before each run: a failed launch (nice 127, or a start that throws) waits like a missing program
    var g = EvidenceEngineBackoff()
    var fixed = saved
    fixed.sidecarPython = new + "/.venv/bin/python"
    expect(g.mayTry(saved: saved, now: t0), "PB-165: nothing failed, the gate lets the run start")
    g.failed(path: new + "/.venv/bin/python", engine: saved, now: t0)                   // the launch of `saved` failed
    expect(!g.mayTry(saved: saved, now: t0.addingTimeInterval(5)), "PB-165: a failed launch is not retried at once")
    expect(g.mayTry(saved: fixed, now: t0.addingTimeInterval(5)), "PB-165: Repair saved another engine, it is tried at once")
    g.failed(path: new + "/.venv/bin/python", engine: fixed, now: t0.addingTimeInterval(5))
    expect(!g.mayTry(saved: fixed, now: t0.addingTimeInterval(10)), "PB-165: the repaired engine failing waits too")
    expect(g.mayTry(saved: fixed, now: t0.addingTimeInterval(5 + 300)), "PB-165: and is tried after its wait")
    // fix round 4: Repair put the engine back at the same path, so the saved engine did not change
    var s = EvidenceEngineBackoff()
    expect(!s.repaired(), "PB-165: a repair with nothing failed changes nothing")
    s.failed(path: new + "/.venv/bin/python", engine: fixed, now: t0)
    expect(!s.mayTry(saved: fixed, now: t0.addingTimeInterval(5)), "PB-165: same engine, still in its wait")
    expect(s.repaired() && s.mayTry(saved: fixed, now: t0.addingTimeInterval(5)), "PB-165: Repair at the same path tries at once")
    s.failed(path: new + "/.venv/bin/python", engine: fixed, now: t0.addingTimeInterval(5))
    expect(s.failures == 2 && s.nextTry == t0.addingTimeInterval(5 + 300), "PB-165: a repair that did not help waits the next step, no loop")
    // a missing engine is not a pass, and not a status
    expect(!EvidenceSchedule.countsAsPass(EvidenceEngine.missingOutput) && EvidenceSchedule.countsAsPass([:])
           && EvidenceEngine.isMissing(EvidenceEngine.missingOutput) && !EvidenceEngine.isMissing(["ok": true]), "PB-165: a missing engine is no pass")

    // 3. The size warning
    let sizes: [String: Int64] = ["/s/x.sqlite": 3_700_000_000, "/s/x.sqlite-wal": 100_000_000, "/s/y.sqlite": 235_000_000]
    let big = EvidenceStoreSize.bytes(storePath: "/s/x.sqlite") { sizes[$0] }
    let small = EvidenceStoreSize.bytes(storePath: "/s/y.sqlite") { sizes[$0] }
    expect(big == 3_800_000_000 && small == 235_000_000, "PB-165: the store counts with its write-ahead log")
    expect(EvidenceStoreSize.warns(bytes: big) && !EvidenceStoreSize.warns(bytes: small) && !EvidenceStoreSize.warns(bytes: EvidenceStoreSize.warnBytes),
           "PB-165: above 1 GB warns, the usual sizes do not")
    expect(EvidenceStoreSize.label(big) == "3.8 GB" && EvidenceStoreSize.label(small) == "235 MB" && EvidenceStoreSize.label(EvidenceStoreSize.warnBytes) == "1.0 GB",
           "PB-165: sizes as Finder shows them")
}
