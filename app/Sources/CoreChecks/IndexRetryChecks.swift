import Foundation
import LiveTipsCore

/// PB-191: the same index failure is retried after 30 s, 1 min, 5 min, then stops until the components change; no run
/// while components install; one log line per state.
func indexRetryPB191() {
    let t0 = Date(timeIntervalSince1970: 1_800_000_000)
    func at(_ s: TimeInterval) -> Date { t0.addingTimeInterval(s) }
    let root = "/w/Orbit"
    var r = IndexRetry()

    expect(IndexRetry.delays == [30, 60, 300], "PB-191: backoff is 30 s, 1 min, 5 min")
    expect(r.verdict(root: root, componentsKey: "a", installing: false, now: at(0)) == .run, "PB-191: a new project runs")

    // 1st failure: wait 30 s
    let n1 = r.failed(root: root, signature: "model missing", componentsKey: "a", now: at(0))
    expect(n1 != nil, "PB-191: the first failure is logged once")
    expect(r.verdict(root: root, componentsKey: "a", installing: false, now: at(15)) == .wait(until: at(30)),
           "PB-191: the 15 s tick does not retry before 30 s")
    expect(r.verdict(root: root, componentsKey: "a", installing: false, now: at(30)) == .run, "PB-191: retry after 30 s")

    // 2nd same failure: 1 min
    _ = r.failed(root: root, signature: "model missing", componentsKey: "a", now: at(30))
    expect(r.verdict(root: root, componentsKey: "a", installing: false, now: at(89)) == .wait(until: at(90)), "PB-191: 1 min after the second")
    expect(r.verdict(root: root, componentsKey: "a", installing: false, now: at(90)) == .run, "PB-191: retry after 1 min")

    // 3rd: 5 min
    _ = r.failed(root: root, signature: "model missing", componentsKey: "a", now: at(90))
    expect(r.verdict(root: root, componentsKey: "a", installing: false, now: at(389)) == .wait(until: at(390)), "PB-191: 5 min after the third")
    expect(r.verdict(root: root, componentsKey: "a", installing: false, now: at(390)) == .run, "PB-191: retry after 5 min")

    // 4th: stops, logged once
    let n4 = r.failed(root: root, signature: "model missing", componentsKey: "a", now: at(390))
    expect(n4 != nil, "PB-191: stopping is logged")
    expect(r.verdict(root: root, componentsKey: "a", installing: false, now: at(100_000)) == .stopped, "PB-191: stopped for good while components stay")
    expect(r.failed(root: root, signature: "model missing", componentsKey: "a", now: at(100_001)) == nil, "PB-191: a stopped state logs nothing more")

    // components change: runs again, count starts over
    expect(r.verdict(root: root, componentsKey: "b", installing: false, now: at(100_002)) == .run, "PB-191: a components change lifts the stop")
    _ = r.failed(root: root, signature: "model missing", componentsKey: "b", now: at(100_002))
    expect(r.verdict(root: root, componentsKey: "b", installing: false, now: at(100_010)) == .wait(until: at(100_032)), "PB-191: after the change it is 30 s again")

    // a different error starts over at 30 s
    _ = r.failed(root: root, signature: "server down", componentsKey: "b", now: at(100_040))
    expect(r.verdict(root: root, componentsKey: "b", installing: false, now: at(100_041)) == .wait(until: at(100_070)), "PB-191: a new error restarts the ladder")

    // success and a manual Reindex clear it
    r.succeeded(root: root)
    expect(r.verdict(root: root, componentsKey: "b", installing: false, now: at(100_042)) == .run, "PB-191: success clears the state")
    _ = r.failed(root: root, signature: "x", componentsKey: "b", now: at(100_100))
    r.reset(root: root)
    expect(r.verdict(root: root, componentsKey: "b", installing: false, now: at(100_101)) == .run, "PB-191: a manual reindex clears the wait")

    // no run while components install (no 'No module named numpy'), and no failure counted
    expect(r.verdict(root: root, componentsKey: "b", installing: true, now: at(200_000)) == .installing, "PB-191: no index run during an install")
    expect(r.verdict(root: "/w/Other", componentsKey: "b", installing: true, now: at(200_000)) == .installing, "PB-191: the gate is for every project")

    // no error line captured: the ladder goes on, it does not restart
    var r3 = IndexRetry()
    _ = r3.failed(root: root, signature: "model missing", componentsKey: "a", now: at(0))
    _ = r3.failed(root: root, signature: nil, componentsKey: "a", now: at(30))
    expect(r3.verdict(root: root, componentsKey: "a", installing: false, now: at(89)) == .wait(until: at(90)),
           "PB-191: a failure without an error line continues the ladder (1 min next)")

    // a routine re-check keeps the last settled key, a real change does not
    expect(IndexRetry.componentsKey(okSteps: ["b", "a"], settled: true, previous: "") == "a,b", "PB-191: key is the sorted installed set")
    expect(IndexRetry.componentsKey(okSteps: ["a"], settled: false, previous: "a,b") == "a,b", "PB-191: a check in progress keeps the settled key")
    expect(IndexRetry.componentsKey(okSteps: ["a", "b", "c"], settled: true, previous: "a,b") == "a,b,c", "PB-191: a new component changes the key")

    // one failing project does not hold another
    var r2 = IndexRetry()
    _ = r2.failed(root: "/w/A", signature: "s", componentsKey: "k", now: at(0))
    expect(r2.verdict(root: "/w/B", componentsKey: "k", installing: false, now: at(1)) == .run, "PB-191: backoff is per project")
}
