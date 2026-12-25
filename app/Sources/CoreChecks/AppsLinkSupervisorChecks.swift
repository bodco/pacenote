import Foundation
import LiveTipsCore

/// PB-385 (PB-162 T15): the Mac's supervisor of the link process of Ask your Mac. The machine on every case of the card
/// (exactly one process, off by default, switch off / sign-out / account change / sleep end it, wake starts it, a dead
/// process comes back with a growing pause, the server's stop holds, revoked deletes the key, no Keychain read that could
/// prompt during a call), then the driver on a fake process: every need answered from the right store with the lines of
/// Fixtures/pb385_link_answers.json (spikes/m0/tests/test_apps_link_supervisor_pb385.py answers the real `serve` with
/// the same lines), a slow store answered `{}` before the process's 10 s, the stop line, SIGTERM and SIGKILL in 5 s,
/// nothing on the main thread, no secret in the spawn or a log line.
func appsLinkSupervisorPB385() {
    typealias M = AppsLinkMachine
    typealias E = AppsLinkMachine.Effect
    let on = M.Conditions(signedIn: true, switchOn: true, awake: true, account: "mike@example.com")
    func with(_ c: M.Conditions, _ f: (inout M.Conditions) -> Void) -> M.Conditions { var x = c; f(&x); return x }
    func spawns(_ e: [E]) -> [Int] { e.compactMap { if case .spawn(let g, _) = $0 { return g }; return nil } }
    func started(_ m: inout M, _ now: Double = 0) -> Int {
        _ = m.handle(.conditions(on), now: now)
        return spawns(m.handle(.executorChecked(.found("ex_01")), now: now)).first ?? -1
    }

    // MARK: off by default
    var m = M()
    var e = m.handle(.conditions(with(on) { $0.switchOn = false }), now: 0)
    expect(e.isEmpty && m.phase == .idle && m.status == .off, "PB-385: the switch off: no process, no Keychain read, nothing at all: \(e)")
    e = m.handle(.conditions(with(on) { $0.signedIn = false }), now: 0)
    expect(e.isEmpty, "PB-385: signed out: nothing is looked at")

    // MARK: exactly one process
    m = M()
    e = m.handle(.conditions(on), now: 0)
    expect(e == [.checkExecutor(interactive: true), .status(.connecting)], "PB-385: signed in, awake and on: the executor is looked for (never made): \(e)")
    expect(m.handle(.conditions(on), now: 0).isEmpty && m.handle(.refresh, now: 0).isEmpty, "PB-385: while it is looked for, nothing more starts")
    e = m.handle(.executorChecked(.found("ex_01")), now: 0)
    expect(e == [.spawn(gen: 1, executorID: "ex_01")], "PB-385: one process for this executor: \(e)")
    expect(m.handle(.conditions(on), now: 1).isEmpty && m.handle(.refresh, now: 1).isEmpty && m.hasProcess, "PB-385: a running link is never started twice")
    e = m.handle(.line(gen: 1, #"{"event": "up"}"#), now: 2)
    expect(e == [.status(.connected)] && m.status == .connected, "PB-385: up is connected")

    // MARK: switch off, sign-out, sleep, account change end it
    for (name, c) in [("switch off", with(on) { $0.switchOn = false }), ("sign-out", with(on) { $0.signedIn = false }),
                      ("sleep", with(on) { $0.awake = false })] {
        var x = M()
        let g = started(&x)
        let s = x.handle(.conditions(c), now: 5)
        expect(s.contains(.stop(gen: g)) && s.contains(.scheduleTerminate(gen: g, after: AppsLink.terminateAfterSeconds)),
               "PB-385: \(name) sends the stop line and closes stdin at once, SIGTERM after 4 s: \(s)")
        expect(AppsLink.terminateAfterSeconds + AppsLink.killAfterTerminateSeconds < AppsLink.stopWithinSeconds, "PB-385: gone within 5 s")
        expect(x.handle(.terminateDue(gen: g), now: 9) == [.terminate(gen: g)], "PB-385: \(name): a process still there at 4 s is ended")
        let after = x.handle(.exited(gen: g, code: 0), now: 9)
        expect(spawns(after).isEmpty && !after.contains { if case .schedule = $0 { return true }; return false } && x.status == .off,
               "PB-385: \(name): nothing starts again: \(after)")
        expect(x.handle(.terminateDue(gen: g), now: 10).isEmpty, "PB-385: \(name): a process that ended is not signalled")
    }
    var w = M()
    var g = started(&w)
    _ = w.handle(.conditions(with(on) { $0.awake = false }), now: 1)
    _ = w.handle(.exited(gen: g, code: 0), now: 2)
    e = w.handle(.conditions(on), now: 3)
    expect(e.contains(.checkExecutor(interactive: true)), "PB-385: wake starts it again: \(e)")
    expect(spawns(w.handle(.executorChecked(.found("ex_01")), now: 3)) == [g + 1], "PB-385: wake: a new process")

    var a = M()
    g = started(&a)
    e = a.handle(.conditions(with(on) { $0.account = "emily@example.com" }), now: 1)
    expect(e.contains(.stop(gen: g)) && spawns(e).isEmpty, "PB-385: another account stops the old link first: \(e)")
    expect(a.handle(.conditions(with(on) { $0.account = "emily@example.com" }), now: 1).isEmpty, "PB-385: no second process while the old one stops")
    e = a.handle(.exited(gen: g, code: 0), now: 2)
    expect(e.contains(.checkExecutor(interactive: true)), "PB-385: then the new account's executor is looked for: \(e)")
    expect(spawns(a.handle(.executorChecked(.found("ex_02")), now: 2)) == [g + 1], "PB-385: and its own process starts")

    // a quick off and on while it stops: still one process
    var q = M()
    g = started(&q)
    _ = q.handle(.conditions(with(on) { $0.switchOn = false }), now: 1)
    e = q.handle(.conditions(on), now: 1.5)
    expect(spawns(e).isEmpty && !e.contains(.checkExecutor(interactive: true)), "PB-385: on again while the old one stops: wait for its end")
    e = q.handle(.exited(gen: g, code: 0), now: 2)
    expect(e.contains(.checkExecutor(interactive: true)), "PB-385: then one new process")

    // MARK: a process that died comes back with a growing pause
    var d = M()
    g = started(&d)
    var pauses: [Double] = []
    var now = 10.0
    for _ in 0..<9 {
        let out = d.handle(.exited(gen: g, code: 1), now: now)
        guard case let .schedule(t, p)? = out.first else { expect(false, "PB-385: an exit nobody asked for schedules a start: \(out)"); break }
        pauses.append(p)
        expect(d.status == .reconnecting(seconds: Int(p)), "PB-385: the status says the next try")
        expect(d.handle(.timer(t - 1), now: now).isEmpty || t == 1, "PB-385: an old timer does nothing")
        now += p
        expect(d.handle(.timer(t), now: now).contains(.checkExecutor(interactive: true)), "PB-385: the pause over: start again")
        g = spawns(d.handle(.executorChecked(.found("ex_01")), now: now)).first ?? -1
    }
    expect(pauses == [1, 2, 4, 8, 16, 30, 60, 60, 60], "PB-385: the pause grows 1, 2, 4 ... 60 s and stays at 60: \(pauses)")
    _ = d.handle(.line(gen: g, #"{"event": "up"}"#), now: now)
    now += AppsLink.stableSeconds
    if case let .schedule(_, p)? = d.handle(.exited(gen: g, code: 1), now: now).first {
        expect(p == 1, "PB-385: after 30 s up the pause starts at 1 s again: \(p)")
    } else { expect(false, "PB-385: a stable process that died is started again") }
    // switching off cancels a waiting start
    var c2 = M()
    g = started(&c2)
    guard case let .schedule(t2, _)? = c2.handle(.exited(gen: g, code: 1), now: 1).first else { expect(false, "PB-385: schedule"); return }
    _ = c2.handle(.conditions(with(on) { $0.switchOn = false }), now: 1.5)
    expect(c2.handle(.timer(t2), now: 2).isEmpty && c2.status == .off, "PB-385: off cancels the waiting start")

    // MARK: the server's stop holds; an old process's word does not
    for why in ["consent_revoked", "replaced"] {
        var h = M()
        g = started(&h)
        expect(h.handle(.line(gen: g, #"{"event": "stopped", "why": "\#(why)"}"#), now: 1).isEmpty, "PB-385: stopped \(why) is read")
        e = h.handle(.exited(gen: g, code: 0), now: 1)
        expect(e == [.status(.stopped(why: why))] && h.held == why, "PB-385: \(why): no start again by itself: \(e)")
        expect(h.handle(.conditions(with(on) { $0.awake = false }), now: 2).allSatisfy { if case .status = $0 { return true }; return false }
               && spawns(h.handle(.conditions(on), now: 3)).isEmpty && !h.handle(.conditions(on), now: 3).contains(.checkExecutor(interactive: true)),
               "PB-385: \(why): sleep and wake do not start it")
        _ = h.handle(.conditions(with(on) { $0.switchOn = false }), now: 4)
        expect(h.handle(.conditions(on), now: 5).contains(.checkExecutor(interactive: true)), "PB-385: \(why): the switch off and on starts it again")
    }
    var r = M()
    g = started(&r)
    _ = r.handle(.conditions(with(on) { $0.account = "emily@example.com" }), now: 1)        // our own restart
    _ = r.handle(.line(gen: g, #"{"event": "stopped", "why": "replaced"}"#), now: 1)
    _ = r.handle(.exited(gen: g, code: 0), now: 1)
    expect(r.held == nil && r.phase == .checking, "PB-385: a stop word of a process being stopped does not hold the next one")
    // a start the process refused (exit 2): not again by itself
    var b = M()
    g = started(&b)
    e = b.handle(.exited(gen: g, code: 2), now: 1)
    expect(e == [.status(.failed)] && b.broken, "PB-385: a refused start is not retried in a loop: \(e)")
    _ = b.handle(.conditions(with(on) { $0.switchOn = false }), now: 2)
    expect(b.handle(.conditions(on), now: 3).contains(.checkExecutor(interactive: true)), "PB-385: the switch off and on tries again")

    // MARK: lines
    var l = M()
    g = started(&l)
    let needs: [(String, AppsLink.Line)] = [(#"{"need": "access", "stale": true}"#, .needAccess(stale: true)), (#"{"need": "keys"}"#, .needKeys),
                                           (#"{"need": "request_key", "token_id": "tok_mike"}"#, .needRequestKey(tokenID: "tok_mike")),
                                           (#"{"need": "token", "token_id": "tok_mike"}"#, .needToken(tokenID: "tok_mike")),
                                           (#"{"need": "plan_switches"}"#, .needPlanSwitches), (#"{"need": "ai"}"#, .needAI),
                                           (#"{"need": "secret", "name": "CLAUDE_API"}"#, .needSecret(name: "CLAUDE_API"))]
    for (text, line) in needs { expect(l.handle(.line(gen: g, text), now: 1) == [.answer(gen: g, line)], "PB-385: the need \(text) is answered") }
    expect(l.handle(.line(gen: g, #"{"need": "something_new"}"#), now: 1) == [.answerNothing(gen: g)], "PB-385: a need it cannot read gets {}")
    expect(l.handle(.line(gen: g, "not json"), now: 1).isEmpty && l.handle(.line(gen: g, #"{"event": "later"}"#), now: 1).isEmpty,
           "PB-385: a line that is no need gets no answer (it would be read as the next need's answer)")
    expect(l.handle(.line(gen: g + 7, #"{"need": "keys"}"#), now: 1).isEmpty, "PB-385: a line of another process is not answered")
    expect(l.handle(.line(gen: g, #"{"event": "revoked", "token_id": "tok_mike"}"#), now: 1) == [.deleteRequestKey("tok_mike")], "PB-385: revoked deletes the request key")
    expect(l.handle(.line(gen: g, #"{"event": "down", "why": "offline", "retry_in": 4}"#), now: 2) == [.status(.reconnecting(seconds: 4))], "PB-385: down says the next try")

    // MARK: a call: no Keychain read that could prompt
    var k = M()
    e = k.handle(.conditions(with(on) { $0.inCall = true }), now: 0)
    expect(e == [.status(.waitingForCall)], "PB-385: started during a call before any Keychain read this run: it waits: \(e)")
    e = k.handle(.conditions(on), now: 1)
    expect(e.contains(.checkExecutor(interactive: true)), "PB-385: the call over: the executor is read")
    expect(spawns(k.handle(.executorChecked(.found("ex_01")), now: 1)).count == 1, "PB-385: and the link starts")
    // a call that starts while it runs changes nothing for the process, and a restart during the call reads without a prompt
    var k2 = M()
    g = started(&k2)
    expect(k2.handle(.conditions(with(on) { $0.inCall = true }), now: 1).isEmpty, "PB-385: a call that starts changes nothing for the link")
    guard case let .schedule(t3, _)? = k2.handle(.exited(gen: g, code: 1), now: 2).first else { expect(false, "PB-385: schedule"); return }
    expect(k2.handle(.timer(t3), now: 3).contains(.checkExecutor(interactive: false)), "PB-385: a restart during a call reads the Keychain with no prompt")

    // MARK: no executor yet
    var n = M()
    _ = n.handle(.conditions(on), now: 0)
    e = n.handle(.executorChecked(.absent), now: 0)
    expect(e == [.status(.notReady)] && n.phase == .idle, "PB-385: no app token made yet: nothing to connect: \(e)")
    expect(n.handle(.conditions(on), now: 1).isEmpty, "PB-385: not looked for again in a loop")
    expect(n.handle(.refresh, now: 2).contains(.checkExecutor(interactive: true)), "PB-385: a new token makes the supervisor look again")

    // MARK: an unreadable Keychain item is not "no executor"
    var u = M()
    g = started(&u)
    _ = u.handle(.conditions(with(on) { $0.inCall = true }), now: 1)
    guard case let .schedule(tu, _)? = u.handle(.exited(gen: g, code: 1), now: 2).first else { expect(false, "PB-385: schedule"); return }
    _ = u.handle(.timer(tu), now: 3)
    e = u.handle(.executorChecked(.unreadable), now: 3)
    expect(e == [.status(.waitingForCall)], "PB-385: a read with no prompt that failed in a call waits for the call's end: \(e)")
    expect(u.handle(.conditions(on), now: 4).contains(.checkExecutor(interactive: true)), "PB-385: the call over: read again")
    e = u.handle(.executorChecked(.unreadable), now: 4)
    expect(e == [.status(.failed)] && u.broken, "PB-385: refused outside a call: not asked again in a loop: \(e)")

    // MARK: status texts in en and uk
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func catalog(_ lang: String) -> [String: String] {
        let d = (try? Data(contentsOf: app.appendingPathComponent("Resources/i18n/\(lang).json"))) ?? Data()
        return ((try? JSONSerialization.jsonObject(with: d)) as? [String: String]) ?? [:]
    }
    let en = catalog("en"), uk = catalog("uk")
    let statuses: [AppsLink.Status] = [.off, .waitingForCall, .notReady, .connecting, .connected, .reconnecting(seconds: 4),
                                       .stopped(why: "consent_revoked"), .stopped(why: "replaced"), .failed]
    for s in statuses {
        let t = s.text
        expect(en[t.key] != nil && uk[t.key] != nil && en[t.key] != uk[t.key], "PB-385: \(t.key) is in en and uk")
        for (k, _) in t.args { expect((en[t.key] ?? "").contains("{\(k)}") && (uk[t.key] ?? "").contains("{\(k)}"), "PB-385: \(t.key) shows {\(k)}") }
    }

    appsLinkDriverPB385()
}

/// The driver on a fake process, a fake vault and a fake clock.
private func appsLinkDriverPB385() {
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let raw = try? Data(contentsOf: repo.appendingPathComponent("Fixtures/pb385_link_answers.json")),
          let fix = (try? JSONSerialization.jsonObject(with: raw)) as? [String: Any],
          let stores = fix["stores"] as? [String: Any], let cases = fix["cases"] as? [[String: Any]] else {
        expect(false, "PB-385: the link answers fixture reads"); return
    }
    let enc = Data(repeating: 0x11, count: 32), seed = Data(repeating: 0x22, count: 32), req = Data(repeating: 0x33, count: 32)
    let access = "canary-access-7c2e"
    let ai = stores["ai"] as? [String: Any] ?? [:]
    let values: [String: Any] = ["access": access, "enc": enc.base64EncodedString(), "seed": seed.base64EncodedString(),
                                 "request_key": req.base64EncodedString(), "ai": ai, "claude_key": "canary-claude-key-0a1b"]
    func fill(_ v: Any) -> Any {
        if let s = v as? String, s.hasPrefix("<"), s.hasSuffix(">") { return values[String(s.dropFirst().dropLast())] ?? s }
        if let o = v as? [String: Any] { return o.mapValues(fill) }
        if let a = v as? [Any] { return a.map(fill) }
        return v
    }
    let settingsData = (try? JSONSerialization.data(withJSONObject: stores["settings"] ?? [:])) ?? Data()
    let settings = AppsSettings.decode(settingsData)
    expect(settings.enabled && settings.tokens["tok_mike"] != nil, "PB-385: the fixture's settings decode")

    final class Box: @unchecked Sendable {
        let lock = NSLock()
        var reads = 0, offMain = true, interactive: [Bool] = [], deleted: [String] = [], secretReads = 0, accessCalls = 0
        var launches = 0, logs: [String] = [], statuses: [AppsLink.Status] = []
        var timers: [(at: Double, block: () -> Void)] = []
        var clock = 0.0
        var accessHold: ((((token: String, seconds: Double)?)) -> Void)?
        var slowAccess = false
        func note(_ f: () -> Void) { lock.lock(); f(); lock.unlock() }
    }
    let box = Box()
    final class Vault: AppsLinkVault {
        let box: Box, enc: Data, seed: Data, req: Data
        var executor: String? = "ex_01"
        init(_ b: Box, _ e: Data, _ s: Data, _ r: Data) { box = b; enc = e; seed = s; req = r }
        private func touch() { box.note { box.reads += 1; if Thread.isMainThread { box.offMain = false } } }
        func executorIDLookup() -> AppsLink.Lookup<String> { touch(); return executor.map { .found($0) } ?? .absent }
        func requestKeyLookup<T>(tokenID: String, _ body: (Data) -> T) -> AppsLink.Lookup<T> {
            touch(); return tokenID == "tok_mike" ? .found(body(req)) : .absent
        }
        func existingExecutorSecrets<T>(_ body: (Data, Data) -> T) -> AppsLink.Lookup<T> { touch(); return .found(body(enc, seed)) }
        func deleteRequestKey(tokenID: String) -> Bool { touch(); box.note { box.deleted.append(tokenID) }; return true }
    }
    let vault = Vault(box, enc, seed, req)
    final class Child: AppsLinkChild {
        var lines: [[String: Any]] = [], raw: [String] = [], closed = false, terminated = false, killed = false
        let lock = NSLock()
        func write(_ data: Data) {
            lock.lock(); defer { lock.unlock() }
            guard !closed else { return }
            let s = String(data: data, encoding: .utf8) ?? ""
            raw.append(s)
            lines.append(((try? JSONSerialization.jsonObject(with: data)) as? [String: Any]) ?? ["<bad>": s])
        }
        func closeInput() { lock.lock(); closed = true; lock.unlock() }
        func terminate() { terminated = true }
        func kill() { killed = true }
        var last: [String: Any]? { lock.lock(); defer { lock.unlock() }; return lines.last }
        var count: Int { lock.lock(); defer { lock.unlock() }; return lines.count }
    }
    final class Launcher: AppsLinkLauncher {
        let box: Box
        var child: Child?, onLine: ((String) -> Void)?, onExit: ((Int32) -> Void)?, spawn: SX3Engine.Spawn?
        init(_ b: Box) { box = b }
        func launch(_ s: SX3Engine.Spawn, onLine: @escaping (String) -> Void, onExit: @escaping (Int32) -> Void) throws -> AppsLinkChild {
            box.note { box.launches += 1; if Thread.isMainThread { box.offMain = false } }
            let c = Child()
            child = c; self.onLine = onLine; self.onExit = onExit; spawn = s
            return c
        }
    }
    let launcher = Launcher(box)
    let base = ["PATH": "/usr/bin", "HOME": "/tmp/pb385-home", "CLAUDE_API": "canary-env-key", "OPENAI_API_KEY": "canary-env-openai"]
    let ports = AppsLinkSupervisor.Ports(
        vault: { i in box.note { box.interactive.append(i) }; return vault },
        settings: { settings },
        secret: { _, i in box.note { box.secretReads += 1; box.interactive.append(i) }; return .found("canary-claude-key-0a1b") },
        access: { _, done in
            box.note { box.accessCalls += 1 }
            if box.slowAccess { box.note { box.accessHold = done } } else { done((access, 900)) }
        },
        ai: { done in done(ai) },
        launch: { id in
            (AppsLink.spawn(python: "/engine/python/bin/python3", coreDir: "/engine/spikes/m0", support: "/support", base: base),
             AppsLink.startLine(serverURL: "https://api.pacenote.example", executorID: id, stateDir: "/support/state",
                                appVersion: "0.36.1", timeZone: "America/New_York"))
        },
        launcher: launcher,
        after: { s, blk in box.note { box.timers.append((box.clock + s, blk)) } },
        now: { box.clock },
        onStatus: { s in box.note { box.statuses.append(s) } },
        log: { s in box.note { box.logs.append(s) } })
    let sup = AppsLinkSupervisor(ports: ports)
    func advance(_ s: Double) {
        box.lock.lock(); box.clock += s; let due = box.timers.filter { $0.at <= box.clock }; box.timers.removeAll { $0.at <= box.clock }; box.lock.unlock()
        for t in due { t.block() }
        sup.settle(); sup.settle()           // a timer queues its input; an answer hops through the queue once more
    }
    func say(_ text: String) { launcher.onLine?(text); sup.settle(); sup.settle() }
    let on = AppsLinkMachine.Conditions(signedIn: true, switchOn: true, awake: true, account: "mike@example.com")

    // off by default: no process, no request, no Keychain read
    sup.update(AppsLinkMachine.Conditions(signedIn: true, switchOn: false, awake: true, account: "mike@example.com"))
    sup.settle()
    expect(box.reads == 0 && box.launches == 0 && box.accessCalls == 0 && box.secretReads == 0, "PB-385: off by default: nothing is read or started")

    // on: one process, the engine's Python, the start line first
    sup.update(on)
    sup.settle()
    expect(box.launches == 1 && box.offMain, "PB-385: one process, started off the main thread")
    let sp = launcher.spawn
    expect(sp?.arguments == ["-u", "-m", "livetips_m0.apps_link", "serve"] && sp?.executable == "/engine/python/bin/python3"
           && sp?.directory == "/engine/spikes/m0" && sp?.environment["LT_SUPPORT_DIR"] == "/support",
           "PB-385: python -u -m livetips_m0.apps_link serve with the engine's Python in the core's folder")
    expect(AppsLink.hiddenEnv.allSatisfy { sp?.environment[$0] == nil } && sp?.clean(of: ["canary-env-key", "canary-env-openai", access]) == true,
           "PB-385: no secret name or value in the process's environment or arguments")
    let first = launcher.child?.lines.first ?? [:]
    expect(Set(first.keys) == ["server_url", "executor_id", "state_dir", "platform", "app_version", "tz"] && first["executor_id"] as? String == "ex_01",
           "PB-385: the first stdin line is the start: ids, paths and the version only")

    // every need gets the fixture's answer, from the right store
    for cs in cases {
        guard let need = cs["need"] as? [String: Any], let want = cs["answer"] else { continue }
        let text = String(data: (try? JSONSerialization.data(withJSONObject: need, options: [.sortedKeys])) ?? Data(), encoding: .utf8) ?? ""
        let before = launcher.child?.count ?? 0
        say(text)
        let got = launcher.child?.last ?? [:]
        expect((launcher.child?.count ?? 0) == before + 1, "PB-385: exactly one answer line for \(text)")
        expect(NSDictionary(dictionary: got).isEqual(to: fill(want) as? [String: Any] ?? [:]), "PB-385: the answer to \(text) is the fixture's: \(got.keys.sorted())")
    }
    expect(box.secretReads == 0, "PB-385: with Apps may use my API keys off, no key is read from the Keychain")
    expect(box.offMain, "PB-385: every Keychain read ran off the main thread")

    // a key only when the person allowed it
    var allowed = settings
    allowed.appsMayUseKeys = true
    expect(AppsLink.Answer.secret(name: "CLAUDE_API", settings: allowed, read: { _ in .found("k") })["value"] as? String == "k"
           && AppsLink.Answer.secret(name: "CLAUDE_API", settings: allowed, read: { _ in .absent })["value"] as? String == ""
           && AppsLink.Answer.secret(name: "CLAUDE_API", settings: allowed, read: { _ in .unreadable }).isEmpty,
           "PB-385: an allowed key is given, a missing one is empty, an unreadable one is no answer")
    expect(AppsLink.Answer.requestKey(.unreadable).isEmpty && AppsLink.Answer.keys(.absent).isEmpty && AppsLink.Answer.access(nil).isEmpty,
           "PB-385: an unreadable item or no session is no answer, never a guess")

    // a slow store: `{}` before the process's 10 s, the late answer dropped, the next need waits its turn
    box.note { box.slowAccess = true }
    let n0 = launcher.child?.count ?? 0
    say(#"{"need": "access", "stale": true}"#)
    say(#"{"need": "plan_switches"}"#)
    expect((launcher.child?.count ?? 0) == n0, "PB-385: the next need waits for the answer of the one before (answers carry no id)")
    expect(AppsLink.needWaitSeconds < 10, "PB-385: the supervisor's deadline is under the process's 10 s")
    advance(AppsLink.needWaitSeconds)
    let after = launcher.child?.lines.suffix(2).map { $0 } ?? []
    expect(after.count == 2 && after[0].isEmpty && after[1]["plan_switches"] != nil, "PB-385: the slow need got {}, then the next one its answer")
    box.accessHold?((access, 900))
    sup.settle()
    expect((launcher.child?.count ?? 0) == n0 + 2, "PB-385: a late answer is never written (it would answer the wrong need)")
    box.note { box.slowAccess = false }

    // revoked deletes the request key
    say(#"{"event": "revoked", "token_id": "tok_mike"}"#)
    expect(box.deleted == ["tok_mike"], "PB-385: revoked deletes that token's request key")

    // a call: the Keychain is read with no prompt
    sup.update(AppsLinkMachine.Conditions(signedIn: true, switchOn: true, awake: true, account: "mike@example.com", inCall: true))
    sup.settle()
    box.note { box.interactive = [] }
    say(#"{"need": "keys"}"#)
    expect(box.interactive == [false], "PB-385: during a call the vault is read with no Keychain prompt")
    sup.update(on)

    // switch off: the stop line, stdin closed, SIGTERM at 4 s, SIGKILL half a second later
    sup.update(AppsLinkMachine.Conditions(signedIn: true, switchOn: false, awake: true, account: "mike@example.com"))
    sup.settle()
    let ch = launcher.child
    expect(ch?.raw.last == "{\"stop\":true}\n" && ch?.closed == true, "PB-385: switching off sends the stop line and closes stdin")
    advance(AppsLink.terminateAfterSeconds)
    expect(ch?.terminated == true, "PB-385: still there at 4 s: SIGTERM")
    advance(AppsLink.killAfterTerminateSeconds)
    expect(ch?.killed == true, "PB-385: still there half a second later: SIGKILL, within 5 s")
    launcher.onExit?(-9)
    sup.settle()
    expect(box.launches == 1 && sup.state.phase == .idle && box.statuses.last == .off, "PB-385: switched off: nothing runs and nothing starts again")

    // a process that died: started again after the pause, as a new process
    sup.update(on)
    sup.settle()
    expect(box.launches == 2, "PB-385: on again: one new process")
    launcher.onExit?(1)
    sup.settle()
    expect(box.statuses.last == .reconnecting(seconds: 1) && box.launches == 2, "PB-385: a dead process: the next try in 1 s")
    advance(1)
    expect(box.launches == 3, "PB-385: and it starts again")

    // quit: the stop line and a closed stdin
    let last = launcher.child
    sup.shutdown()
    sup.settle()
    expect(last?.raw.last == "{\"stop\":true}\n" && last?.closed == true, "PB-385: quit sends the stop line and closes stdin")

    // the logs: event words only
    let secrets = [access, enc.base64EncodedString(), seed.base64EncodedString(), req.base64EncodedString(), "canary-claude-key-0a1b", "tok_mike", "ex_01"]
    expect(!box.logs.isEmpty && !box.logs.contains { l in secrets.contains { l.contains($0) } }, "PB-385: no key, token or id in a log line: \(box.logs)")

    // the fixture's ai answer is what aiAnswer builds from those settings (the pytest gives its cfg to apps_ask.ask_provider)
    let fixCfg = ai["cfg"] as? [String: Any] ?? [:]
    let built = AppsLink.aiAnswer(sidecarAI: fixCfg["ai"] as? [String: Any] ?? [:], providerCaps: [:], model: "claude-sonnet-5-5",
                                  chain: ["local"], chosenAsk: "local", connected: ["local"], localModel: "gemma4:26b",
                                  budgets: AppConfig.ProviderBudgets())
    expect(NSDictionary(dictionary: built).isEqual(to: ai), "PB-385: the fixture's ai answer is what AppsLink.aiAnswer builds")

    // the ai answer: the routes block, the caps, no OpenAI or Gemini (their keys never reach the link)
    var budgets = AppConfig.ProviderBudgets()
    budgets.claude.monthlyUSD = 20
    let aiA = AppsLink.aiAnswer(sidecarAI: ["routes": ["prep": "code"]], providerCaps: ["claude": 20], model: "claude-sonnet-5-5",
                                chain: ["code", "api", "openai", "local"], chosenAsk: "code", connected: ["code", "api", "openai", "gemini", "local"],
                                localModel: "", budgets: budgets)
    expect(aiA["connected"] as? [String] == ["api", "code", "local"], "PB-385: OpenAI and Gemini are not offered through the link")
    expect((aiA["cfg"] as? [String: Any])?["api_key_env"] as? String == "CLAUDE_API" && aiA["local_model"] is NSNull
           && ((aiA["caps"] as? [String: Any])?["claude"] as? [String: Any])?["monthly_usd"] as? Double == 20
           && (aiA["caps"] as? [String: Any])?["openai"] == nil, "PB-385: the ai answer holds the config, the caps set and no empty model")
    expect(AppsLink.Answer.access((access, 900))["for"] as? Int == 840 && AppsLink.Answer.access((access, 30))["for"] as? Int == 1,
           "PB-385: the access token lives a minute short of its end, at least 1 s")
}
