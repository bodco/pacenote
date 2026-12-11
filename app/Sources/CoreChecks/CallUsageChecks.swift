import Foundation
import LiveTipsCore

/// PB-170: call_usage, the per-role token numbers of a call (payload shape, no-text guard, opt-out).
func callUsagePB170() {
    typealias U = CallUsageEvents
    let tag = CallTag.of(stem: "2026-12-04-1000-weekly.app")
    // engine log rows as the engine writes them, with every text field it has: none may reach the event
    let llm: [[String: Any]] = [
        ["role": "classify", "model": "claude-haiku-5-5", "input": 1800, "cache_read": 9000, "cache_write_5m": 0, "cache_write_1h": 600,
         "output": 40, "text_head": "Mike asked about the Q3 renewal price", "tail": "Emily: send me the contract", "text": "secret answer"],
        ["role": "classify", "model": "claude-haiku-5-5", "input": 1700, "cache_read": 9000, "cache_write_5m": 0, "cache_write_1h": 0, "output": 35],
        ["role": "tip", "model": "claude-haiku-5-5", "input": 2500, "cache_read": 10500, "cache_write_1h": 1200, "output": 300, "text_head": "Offer the 10 percent plan"],
        ["role": "situation", "model": "claude-haiku-5-5", "input": 3000, "output": 350, "text_head": "state json"],
        ["role": "hedge_extra", "model": "claude-haiku-5-5", "input": 1800, "cache_read": 9000, "output": 20],
        ["role": "tip_prep", "model": "claude-sonnet-5-5", "input": 9999, "output": 999],           // a typed question: not a live role
        ["role": "deep_lookup", "q": "what is the price of the pro plan", "secs": 4.1],
    ]
    let ledger: [[String: Any]] = [
        ["job": "after_notes", "call": tag, "model": "claude-sonnet-5-5", "input": 18000, "output": 5000, "cache_read": 0, "cache_write": 0],
        ["job": "after_notes", "call": tag, "model": "claude-sonnet-5-5", "input": 19000, "output": 4800, "cache_read": 0, "cache_write": 0],
        ["job": "after_notion", "call": tag, "model": "claude-haiku-5-5", "input": 2000, "output": 500, "cache_read": 100, "cache_write": 50],
        ["job": "judge", "call": tag, "model": "claude-sonnet-5-5", "input": 15800, "output": 2100],  // the judge is call_quality's
        ["job": "after_notes", "call": "ffffffffffff", "model": "claude-sonnet-5-5", "input": 5, "output": 5],  // another call
    ]
    // fix round 1 (B1): the preparation, from the numbers-only sidecar a successful run writes and a refresh adds to
    let prepMeta: [String: Any] = ["tokens": ["input": 40000, "output": 29800, "cache_read": 1_890_000, "cache_write": 190_000],
                                   "model": "Claude-Sonnet-5-5", "turns": 31, "title": "Renewal with Mike", "read": ["contract.pdf"],
                                   "context": ["files": 3], "route": "plan"]
    let run1 = U.prepUsage(meta: prepMeta, keepModel: true, previous: nil)
    expect(run1["runs"] as? Int == 1 && run1["input"] as? Int == 40000 && run1["cache_read"] as? Int == 1_890_000
           && run1["cache_write"] as? Int == 190_000 && run1["model"] as? String == "claude-sonnet-5-5",
           "pb170: a preparation run's sidecar holds its tokens and the lowercased model")
    expect(Set(run1.keys) == ["runs", "input", "output", "cache_read", "cache_write", "model"],
           "pb170: the prep sidecar keeps numbers and the model only (no title, no file names)")
    let refreshed = U.prepUsage(meta: ["tokens": ["input": 1000, "output": 200], "model": "claude-haiku-5-5"], keepModel: true, previous: run1)
    expect(refreshed["runs"] as? Int == 2 && refreshed["input"] as? Int == 41000 && refreshed["output"] as? Int == 30000
           && refreshed["cache_read"] as? Int == 1_890_000 && refreshed["model"] as? String == "claude-haiku-5-5",
           "pb170: a refresh adds its numbers and a run to the preparation it refreshed")
    let local = U.prepUsage(meta: ["tokens": ["input": 5, "output": 6], "model": "my-own-llama:8b"], keepModel: false, previous: nil)
    expect(local["model"] == nil && local["input"] as? Int == 5, "pb170: a local model's name is never kept")
    let withPrep = U.params(prep: refreshed, llm: [], ledger: [], tag: tag, minutes: 30)
    expect(withPrep["prep_req"] as? Int == 2 && withPrep["prep_in"] as? Int == 41000 && withPrep["prep_out"] as? Int == 30000
           && withPrep["prep_cr"] as? Int == 1_890_000 && withPrep["prep_cw"] as? Int == 190_000 && withPrep["prep_model"] as? String == "claude-haiku-5-5"
           && U.hasRoles(withPrep), "pb170: prep fields (req = preparation runs)")
    expect(U.params(prep: ["runs": 0, "input": 9], llm: [], ledger: [], tag: tag, minutes: 1)["prep_req"] == nil, "pb170: no run, no prep role")
    let fromText = U.params(prep: prepMeta.merging(["runs": 1]) { a, _ in a }, llm: [], ledger: [], tag: tag, minutes: 1)
    expect(!String(describing: fromText).contains("Mike") && !String(describing: fromText).contains("contract"),
           "pb170: a prep file with text in it still gives numbers only")
    expect(U.roles.first == "prep", "pb170: prep is a role")

    let p = U.params(prep: run1, llm: llm, ledger: ledger, tag: tag, minutes: 60)
    expect(p["minutes"] as? Int == 60 && p["prep_req"] as? Int == 1, "pb170: minutes and prep")
    expect(p["classify_req"] as? Int == 2 && p["classify_in"] as? Int == 3500 && p["classify_out"] as? Int == 75
           && p["classify_cr"] as? Int == 18000 && p["classify_cw"] as? Int == 600 && p["classify_model"] as? String == "claude-haiku-5-5",
           "pb170: classify sums")
    expect(p["tips_req"] as? Int == 1 && p["tips_in"] as? Int == 2500 && p["tips_out"] as? Int == 300 && p["tips_cr"] as? Int == 10500
           && p["tips_cw"] as? Int == 1200, "pb170: tips sums")
    expect(p["picture_req"] as? Int == 1 && p["picture_in"] as? Int == 3000 && p["picture_out"] as? Int == 350 && p["picture_cr"] as? Int == 0,
           "pb170: the call picture is the situation role")
    expect(p["hedge_req"] as? Int == 1 && p["hedge_in"] as? Int == 1800, "pb170: the hedge extra is its own group, not tips")
    expect(p["wrapup_req"] as? Int == 3 && p["wrapup_in"] as? Int == 39000 && p["wrapup_out"] as? Int == 10300
           && p["wrapup_cr"] as? Int == 100 && p["wrapup_cw"] as? Int == 50 && p["wrapup_model"] as? String == "claude-sonnet-5-5",
           "pb170: wrap-up is this call's after_* ledger rows only (no judge, no other call), the model used most")
    // the no-text guard: only integers and a model id, every parameter in the catalog, nothing dropped
    for (k, v) in p {
        expect((v is Int) || (k.hasSuffix("_model") && v is String), "pb170: \(k) is a number or a model id")
    }
    let c = Analytics.clean("call_usage", p, scr: nil)
    expect(c != nil && c?.dropped == 0 && c?.p.count == p.count, "pb170: every parameter passes the catalog")
    let blob = String(describing: p)
    for leak in ["Mike", "Emily", "renewal", "secret", "contract", "10 percent", "pro plan", "state json"] {
        expect(!blob.contains(leak), "pb170: no text from the log reaches the event (\(leak))")
    }
    expect(U.params(llm: [], ledger: [], tag: tag, minutes: 5)["classify_req"] == nil && !U.hasRoles(U.params(llm: [], ledger: [], tag: tag, minutes: 5)),
           "pb170: no request, no role and nothing to send")
    expect(!U.hasRoles(U.params(llm: [["role": "tip_prep", "model": "x", "input": 1]], ledger: [], tag: tag, minutes: 5)), "pb170: a typed question alone is no role")
    // a model id outside the catalog's pattern (codex names none it takes) is left out, the numbers stay
    let odd = U.params(llm: [["role": "tip", "model": "codex/default", "input": 7, "output": 1]], ledger: [], tag: tag, minutes: 1)
    expect(odd["tips_in"] as? Int == 7 && odd["tips_model"] == nil, "pb170: a model id outside the catalog is not sent")

    // the opt-out: only the personal switch (and the organization's rule) allows it, and the file is closed either way
    expect(U.allowed(personalOn: true, mayGo: true) && !U.allowed(personalOn: false, mayGo: true) && !U.allowed(personalOn: true, mayGo: false),
           "pb170: Help improve Pacenote off means nothing is sent")
    expect(CallQualityEvents.needsPersonal(["e": "call_usage", "p": [String: Any]()]), "pb170: an organization's policy does not keep call_usage")
    let dir = NSTemporaryDirectory() + "pb170-" + UUID().uuidString
    let fm = FileManager.default
    try? fm.createDirectory(atPath: dir, withIntermediateDirectories: true)
    defer { try? fm.removeItem(atPath: dir) }
    func setup(_ name: String) -> (q: String, ledger: String) {
        let q = dir + "/" + name + ".quality.json", l = dir + "/ledger-" + name + ".jsonl"
        let qj = #"{"format_version":1,"call":{"minutes":60},"eligibility":{"eligible":false,"why":"short"},"sent":{"call_quality":"2026-12-04T10:00:00Z","tip_scored":0}}"#
        try? qj.write(toFile: q, atomically: true, encoding: .utf8)
        let t = CallTag.of(stem: name)
        try? (llm.compactMap { try? JSONSerialization.data(withJSONObject: $0) }.compactMap { String(data: $0, encoding: .utf8) }.joined(separator: "\n"))
            .write(toFile: U.llmPath(quality: q), atomically: true, encoding: .utf8)
        let row = #"{"job":"after_notes","call":"\#(t)","model":"claude-sonnet-5-5","input":10,"output":20,"cache_read":0,"cache_write":0}"#
        try? row.write(toFile: l, atomically: true, encoding: .utf8)
        try? #"{"runs":1,"input":300,"output":40,"cache_read":9000,"cache_write":700,"model":"claude-sonnet-5-5"}"#
            .write(toFile: U.prepPath(quality: q), atomically: true, encoding: .utf8)
        return (q, l)
    }
    func led(_ path: String) -> () -> [[String: Any]] { { U.rows(path) } }
    var sentEvents: [(String, [String: Any])] = []
    let a = setup("2026-12-04-1000-a.app")
    expect(!U.sendOnce(path: a.q, ledger: led(a.ledger), personalOn: false, mayGo: true, now: Date()) { sentEvents.append(($0, $1)) } && sentEvents.isEmpty,
           "pb170: switch off, nothing tracked")
    let closed = (try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: a.q)))) as? [String: Any]
    expect(U.alreadySent(closed ?? [:]) && ((closed?["sent"] as? [String: Any])?["call_quality"]) != nil,
           "pb170: the file is closed for call_usage (and keeps sent.call_quality), so it never goes after the switch is turned on")
    expect(!U.sendOnce(path: a.q, ledger: led(a.ledger), personalOn: true, mayGo: true, now: Date()) { sentEvents.append(($0, $1)) } && sentEvents.isEmpty,
           "pb170: a closed file is not sent later")
    let b = setup("2026-12-04-1000-b.app")
    expect(U.sendOnce(path: b.q, ledger: led(b.ledger), personalOn: true, mayGo: true, now: Date()) { sentEvents.append(($0, $1)) },
           "pb170: switch on, a final file goes")
    expect(sentEvents.count == 1 && sentEvents[0].0 == "call_usage" && sentEvents[0].1["wrapup_req"] as? Int == 1
           && sentEvents[0].1["tips_req"] as? Int == 1 && sentEvents[0].1["minutes"] as? Int == 60
           && sentEvents[0].1["prep_req"] as? Int == 1 && sentEvents[0].1["prep_cr"] as? Int == 9000,
           "pb170: the event carries the call's roles (the prep from its sidecar) and minutes")
    expect(!U.sendOnce(path: b.q, ledger: led(b.ledger), personalOn: true, mayGo: true, now: Date()) { sentEvents.append(($0, $1)) } && sentEvents.count == 1,
           "pb170: once only")
    // not final (the judge still running): wait
    let c2 = dir + "/2026-12-04-1000-c.app.quality.json"
    try? #"{"format_version":1,"call":{"minutes":9},"eligibility":{"eligible":true,"why":"judged"},"judge":{"state":"running"}}"#.write(toFile: c2, atomically: true, encoding: .utf8)
    expect(!U.sendOnce(path: c2, ledger: led(b.ledger), personalOn: true, mayGo: true, now: Date()) { sentEvents.append(($0, $1)) }
           && !U.alreadySent((try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: c2)))) as? [String: Any] ?? [:]),
           "pb170: a file that is not final yet waits")
    // call's quality file turns final long before its wrap-up ends: the send waits until the call is old enough
    let now = Date(), iso = ISO8601DateFormatter()
    func fresh(_ name: String, endedAgo: TimeInterval) -> String {
        let f = dir + "/" + name + ".quality.json"
        let j = "{\"format_version\":1,\"call\":{\"minutes\":30,\"ended\":\"" + iso.string(from: now.addingTimeInterval(-endedAgo))
            + "\"},\"eligibility\":{\"eligible\":false,\"why\":\"short\"}}"
        try? j.write(toFile: f, atomically: true, encoding: .utf8)
        return f
    }
    let young = fresh("2026-12-04-1000-y.app", endedAgo: 120)
    expect(!U.sendOnce(path: young, ledger: led(b.ledger), personalOn: true, mayGo: true, now: now) { sentEvents.append(($0, $1)) }
           && !U.alreadySent((try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: young)))) as? [String: Any] ?? [:]),
           "pb170: a call that ended 2 minutes ago waits (its notes are still being written) and is not marked")
    let old = fresh("2026-12-04-1000-o.app", endedAgo: U.settleSeconds + 60)
    try? #"{"role":"tip","model":"claude-haiku-5-5","input":5,"output":1}"#.write(toFile: U.llmPath(quality: old), atomically: true, encoding: .utf8)
    let before = sentEvents.count
    expect(U.sendOnce(path: old, ledger: led(b.ledger), personalOn: true, mayGo: true, now: now) { sentEvents.append(($0, $1)) },
           "pb170: once settled the file goes")
    expect(U.alreadySent((try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: old)))) as? [String: Any] ?? [:])
           && sentEvents.count == before + 1 && sentEvents.last?.1["tips_req"] as? Int == 1,
           "pb170: once settled the file is closed and sent exactly once")
    // the real names: from a transcript path through the app's own sidecar rules, to the engine's llm file and the call tag
    for t in ["/live/2026-12-04-weekly/2026-12-04-1000-weekly.app.md", "/live/2026-12-04-1000-weekly.app.md"] {
        let qp = CallQualityEvents.path(transcript: t)
        expect(U.llmPath(quality: qp) == CallLayout.sidecar(of: t, ".llm.jsonl"), "pb170: the llm file is found from the quality file (\(t))")
        expect(CallTag.of(stem: U.stem(quality: qp)) == CallTag.of(t), "pb170: the call tag from the quality file is the tag the jobs wrote")
    }
    let named = CallQualityEvents.path(transcript: "/live/2026-12-04-1000-weekly.app.named.md")
    expect(CallTag.of(stem: U.stem(quality: named)) == CallTag.of("/live/2026-12-04-1000-weekly.app.named.md"), "pb170: a .named copy keeps the tag")
    // call_quality's marker keeps sent.call_usage
    let m = CallQualityEvents.markSent(["sent": ["call_usage": "x"]], tipScored: 2, now: Date())
    expect((m["sent"] as? [String: Any])?["call_usage"] as? String == "x" && ((m["sent"] as? [String: Any])?["tip_scored"] as? Int) == 2,
           "pb170: markSent keeps the call_usage marker")
    storageModePB122()   // run here: main.swift belongs to another chain (breakdown 3.1)
}

/// PB-177: call_ended.asks is the count call_quality has (quality.py `asks` over the whole tips file), taken from the
/// file at the end of the call, not from what the tips window saw (a closed or never opened window gave 0). The fixture
/// is shared with spikes/m0/tests/test_call_ended_asks_pb177.py.
func callAsksPB177() {
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent()
    let fx = (try? Data(contentsOf: repo.appendingPathComponent("spikes/m0/tests/fixtures/call_asks_pb177.json")))
        .flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] } ?? [:]
    let lines = fx["lines"] as? [String] ?? [], want = fx["asks"] as? Int ?? -1
    expect(lines.count == 5 && want == 3, "pb177: the shared fixture is read")
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent("pb177-\(UUID().uuidString)")
    try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: dir) }
    let tips = dir.appendingPathComponent("2026-12-04-1539-weekly-sync.app.tips.jsonl").path
    try? lines.joined(separator: "\n").write(toFile: tips, atomically: true, encoding: .utf8)
    let asks = CallAsks.count(tipsFile: tips)
    expect(asks == want, "pb177: the whole tips file is counted as quality.py counts it (distinct, no updates, bad lines skipped)")
    let p = Analytics.callEnded(minutes: 28, tips: 0, rated: 0, asks: asks, recorded: true, lines: 412, brief: "chosen")
    expect(p["asks"] as? Int == 3 && p["tips"] as? Int == 0, "pb177: call_ended carries the file's asks with no tips window")
    expect(CallAsks.count(tipsFile: dir.appendingPathComponent("none.tips.jsonl").path) == 0, "pb177: no tips file is 0 asks")
    // the engine is still writing: a tail cut inside a two-byte character spoils that line only
    var cut = Data((lines.prefix(4).joined(separator: "\n") + "\n").utf8)
    cut.append(Data(#"{"kind": "situation", "asks": [{"what": "Mike, "#.utf8) + [0xD0])
    try? cut.write(to: URL(fileURLWithPath: tips))
    expect(CallAsks.count(tipsFile: tips) == 3, "pb177: a tail cut mid-character does not zero the count")
    let q = Analytics.callEnded(minutes: 2000, tips: 1, rated: 1, asks: -1, recorded: false, stopMs: 9_000_000, resumed: 2)
    expect(q["minutes"] as? Int == 1440 && q["asks"] as? Int == 0 && q["stop_ms"] as? Int == 3_600_000
           && q["resumed"] as? Int == 2 && q["lines"] == nil && q["brief"] == nil, "pb177: the payload keeps the clamps call_ended had")

    // The app target is not linked into CoreChecks: pin that the end of the call passes the file and the tracker counts it.
    let src = repo.appendingPathComponent("app/Sources/LiveTips")
    let engine = (try? String(contentsOf: src.appendingPathComponent("CallEngine.swift"), encoding: .utf8)) ?? ""
    let tracker = (try? String(contentsOf: src.appendingPathComponent("AnalyticsTracker.swift"), encoding: .utf8)) ?? ""
    expect(engine.contains(#"tipsFile: file.map { CallLayout.sidecar(of: $0, ".tips.jsonl") }"#),
           "pb177: CallEngine hands call_ended the tips file quality.py reads")
    expect(tracker.contains("CallAsks.count(tipsFile: $0)") && tracker.contains("Analytics.callEnded(") && !tracker.contains("asks += 1"),
           "pb177: the tracker counts the file, not the window or the typed questions")
}
