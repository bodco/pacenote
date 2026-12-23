import Foundation
import LiveTipsCore

/// PB-338: telemetry after a 429. The server's Retry-After holds every send, kept on disk across a restart; the events
/// stay in the queue (same files, same batch ids: no loss, no duplicate); sign-in sends nothing; a signed-in batch is tagged
/// with the account that made it and never goes with another account's token; the log says how many events wait.
func telemetryQueuePB338() {
    typealias A = Analytics
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()       // the repository
    let t0 = Date(timeIntervalSince1970: 1_796_000_000)

    // 1. the wait: Retry-After wins (kept between 1 minute and 6 hours), a 429 without it waits an hour
    expect(A.retryWait(status: 429, retryAfter: "3600", failures: 1, now: t0) == 3600, "PB-338: Retry-After 3600 is an hour")
    expect(A.retryWait(status: 429, retryAfter: nil, failures: 1, now: t0) == 3600
           && A.retryWait(status: 429, retryAfter: "soon", failures: 1, now: t0) == 3600, "PB-338: a 429 without a usable Retry-After waits an hour")
    expect(A.retryWait(status: 503, retryAfter: nil, failures: 3, now: t0) == 240, "PB-338: other failures keep the 1, 2, 4 minutes")
    expect(A.retryWait(status: 429, retryAfter: "5", failures: 1, now: t0) == 60
           && A.retryWait(status: 429, retryAfter: "999999", failures: 1, now: t0) == 6 * 3600, "PB-338: the wait is kept between 1 minute and 6 hours")
    let inTwoHours = "Tue, 15 Dec 2026 05:00:00 GMT"
    let base = DateFormatter(); base.locale = Locale(identifier: "en_US_POSIX"); base.timeZone = TimeZone(identifier: "GMT")
    base.dateFormat = "EEE, dd MMM yyyy HH:mm:ss zzz"
    let dateNow = (base.date(from: inTwoHours) ?? t0).addingTimeInterval(-7200)
    expect(A.retryWait(status: 429, retryAfter: inTwoHours, failures: 1, now: dateNow) == 7200, "PB-338: Retry-After as an HTTP date")

    // 2. sign-in sends nothing, the organizations notice at most every 10 minutes
    expect(!A.flushWanted(why: "sign_in", sinceLastSend: 99_999) && A.flushWanted(why: "hour", sinceLastSend: 0)
           && A.flushWanted(why: "sign_out", sinceLastSend: 0) && !A.flushWanted(why: "orgs", sinceLastSend: 30)
           && A.flushWanted(why: "orgs", sinceLastSend: 601), "PB-338: sign-in sends nothing, orgs is spaced")

    // 3. the queue: events of two accounts and the anonymous ones seal apart; the owner is beside the body, never in it
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent("pn-tq-\(UUID().uuidString)")
    let q = A.Queue(dir: dir)
    defer { q.clear(); try? FileManager.default.removeItem(at: URL(fileURLWithPath: dir.path + ".hold")) }
    let h = A.Header(install: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", machine: nil, appVersion: "0.34.3", build: "1",
                     osVersion: "14.6", arch: "arm64", uiLang: "en", rulesVersion: "0.3.0")
    func ev(_ n: Int, _ e: String = "sign_in") -> A.Event { A.Event(e: e, t: t0, s: "s1", seq: n, scr: nil, p: [:], ms: nil, o: nil) }
    q.append(ev(1), signedIn: true, owner: "user-mike")
    q.append(ev(2, "sign_out"), signedIn: true, owner: "user-mike")
    q.append(ev(3), signedIn: true, owner: "user-emily")
    q.append(ev(4), signedIn: false)
    expect(q.seal(h, now: t0) == 3 && q.batches.count == 3, "PB-338: one batch per account and one anonymous")
    let all = q.batches.compactMap { u in q.read(u).map { (u, $0) } }
    let mike = all.first { $0.1.owner == "user-mike" }, emily = all.first { $0.1.owner == "user-emily" }
    let anon = all.first { $0.1.route == "batch" }
    expect((mike?.1.body["events"] as? [Any])?.count == 2 && (emily?.1.body["events"] as? [Any])?.count == 1
           && anon?.1.owner == "" && mike?.1.route == "events", "PB-338: each account's events stay in its own batch")
    let sent = mike.flatMap { try? JSONSerialization.data(withJSONObject: $0.1.body) }.flatMap { String(data: $0, encoding: .utf8) } ?? ""
    expect(!sent.contains("user-mike") && !sent.contains("_own"), "PB-338: the owner never goes to the server")
    expect(A.canSend(route: "events", owner: "user-mike", signedIn: true, current: "user-mike")
           && !A.canSend(route: "events", owner: "user-mike", signedIn: true, current: "user-emily")
           && !A.canSend(route: "events", owner: "user-mike", signedIn: false, current: nil)
           && A.canSend(route: "events", owner: "", signedIn: true, current: "user-emily")
           && A.canSend(route: "batch", owner: "", signedIn: false, current: nil),
           "PB-338: a signed-in batch goes only with its own account's token; an older untagged one and the anonymous one as before")
    expect(A.foreign(owner: "user-mike", current: "user-emily") && A.foreign(owner: "user-mike", current: nil)
           && !A.foreign(owner: "", current: "user-emily") && !A.foreign(owner: "user-mike", current: "user-mike"), "PB-338: foreign batches")

    // 4. a 429: nothing is lost, the same files and batch ids wait, the hold is on disk and obeyed after a restart
    guard let (mikeURL, mikeBatch) = mike else { expect(false, "PB-338: no batch to send"); return }
    let id = mikeBatch.body["batch"] as? String
    let step = q.settle(mikeURL, status: 429, retryAfter: "3600", failures: 1, now: t0)
    expect(step == .stop(3600), "PB-338: a 429 stops the send for the Retry-After")
    expect(q.batches.count == 3 && FileManager.default.fileExists(atPath: mikeURL.path)
           && (q.read(mikeURL)?.body["batch"] as? String) == id && ((q.read(mikeURL)?.body["events"] as? [Any])?.count == 2),
           "PB-338: after a 429 the batch is untouched (same file, same batch id, same events)")
    let restarted = A.Queue(dir: dir)
    expect(restarted.holdUntil(now: t0.addingTimeInterval(1800)) == t0.addingTimeInterval(3600), "PB-338: the hold survives a restart")
    expect(restarted.holdUntil(now: t0.addingTimeInterval(3601)) == nil && restarted.holdUntil(now: t0.addingTimeInterval(10)) == nil,
           "PB-338: the hold ends at the Retry-After (and an ended hold is forgotten)")
    restarted.hold(until: t0.addingTimeInterval(3600))
    restarted.clear()
    expect(restarted.holdUntil(now: t0) != nil && restarted.batches.isEmpty, "PB-338: clear() empties the queue but keeps the hold")
    restarted.hold(until: t0)      // leave nothing behind for the next block

    // 5. the later 202 takes each batch once; a batch is never sent twice and never merged
    let dir2 = FileManager.default.temporaryDirectory.appendingPathComponent("pn-tq2-\(UUID().uuidString)")
    let q2 = A.Queue(dir: dir2)
    defer { q2.clear(); try? FileManager.default.removeItem(at: URL(fileURLWithPath: dir2.path + ".hold")) }
    q2.append(ev(1), signedIn: true, owner: "user-mike"); q2.append(ev(2), signedIn: true, owner: "user-mike")
    _ = q2.seal(h, now: t0)
    q2.append(ev(3), signedIn: true, owner: "user-mike")      // a second seal makes a second batch, the first is not reopened
    _ = q2.seal(h, now: t0.addingTimeInterval(5))
    let files = q2.batches
    let ids = files.compactMap { q2.read($0)?.body["batch"] as? String }
    expect(files.count == 2 && Set(ids).count == 2 && q2.waiting() == (2, 3), "PB-338: events wait in sealed batches, counted \(q2.waiting())")
    expect(q2.settle(files[0], status: 429, retryAfter: "3600", failures: 1, now: t0) == .stop(3600)
           && q2.waiting() == (2, 3), "PB-338: still 3 events after the 429")
    expect(q2.settle(files[0], status: 202, retryAfter: nil, failures: 0, now: t0.addingTimeInterval(3601)) == .next
           && q2.settle(files[1], status: 202, retryAfter: nil, failures: 0, now: t0.addingTimeInterval(3601)) == .next
           && q2.waiting() == (0, 0), "PB-338: the later 202 takes each batch once")
    let q3dir = FileManager.default.temporaryDirectory.appendingPathComponent("pn-tq3-\(UUID().uuidString)")
    let q3 = A.Queue(dir: q3dir)
    defer { q3.clear() }
    q3.append(ev(1), signedIn: false); _ = q3.seal(h, now: t0)
    let only = q3.batches[0]
    expect(q3.settle(only, status: 503, retryAfter: nil, failures: 2, now: t0) == .stop(120) && q3.holdUntil(now: t0) == nil && q3.batches.count == 1,
           "PB-338: a 5xx without Retry-After waits by backoff, in memory, and keeps the batch")
    expect(q3.settle(only, status: 401, retryAfter: nil, failures: 1, now: t0) == .stop(60) && q3.batches.count == 1, "PB-338: 401 keeps the batch")
    expect(q3.settle(only, status: 400, retryAfter: nil, failures: 0, now: t0) == .next && q3.batches.isEmpty, "PB-338: 400 still drops the batch")

    // 6. consent rules stay per account: the filter sees the owner, so another account's batch can be left alone or dropped
    let q4dir = FileManager.default.temporaryDirectory.appendingPathComponent("pn-tq4-\(UUID().uuidString)")
    let q4 = A.Queue(dir: q4dir)
    defer { q4.clear() }
    q4.append(ev(1), signedIn: true, owner: "user-mike"); q4.append(ev(2), signedIn: true, owner: "user-emily"); q4.append(ev(3), signedIn: true)
    _ = q4.seal(h, now: t0)
    let gone = q4.filter { _, owner, _ in A.foreign(owner: owner, current: "user-emily") }      // the sharing-off clear, as the tracker does it
    let left = q4.batches.compactMap { q4.read($0)?.owner }
    expect(gone == 2 && left == ["user-mike"], "PB-338: sharing off for the signed-in account leaves another account's batch alone \(left)")
    q4.filter { route, owner, _ in !(route == "events" && owner.isEmpty) }
    expect(q4.batches.count == 1, "PB-338: sign-out drops only untagged signed-in events")

    // 7. the log says how many events wait (counts only)
    let wl = A.waitingLine(batches: 2, events: 41, holdUntil: t0.addingTimeInterval(3000), now: t0)
    expect(wl == "telemetry queue: waiting events=41 batches=2 hold_s=3000", "PB-338: the waiting line \(wl)")
    expect(A.waitingLine(batches: 0, events: 0, holdUntil: t0.addingTimeInterval(-5), now: t0) == "telemetry queue: waiting events=0 batches=0",
           "PB-338: no hold, no hold_s")

    // 8. the tracker wires it: no forced send past the hold, the account tag, the log line, one send at sign-out
    let tracker = (try? String(contentsOf: root.appendingPathComponent("app/Sources/LiveTips/AnalyticsTracker.swift"), encoding: .utf8)) ?? ""
    expect(tracker.contains("Analytics.flushWanted(why: why") && tracker.contains("q.holdUntil(now: now)") && tracker.contains("queue.settle(u,")
           && tracker.contains("Analytics.waitingLine(") && tracker.contains("owner: currentOwner)") && tracker.contains("Analytics.canSend(route: b.route"),
           "PB-338: the tracker holds, tags, settles and logs through the Core rules")
    expect(tracker.contains("flush(why: \"sign_out\", force: true, signedOnly: true)") && !tracker.contains("queue.filter { route, _ in route != \"events\" }"),
           "PB-338: sign-out is one try for the leaving account and no longer drops what could not go")
}
