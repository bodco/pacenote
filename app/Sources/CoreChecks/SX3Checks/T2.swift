import Foundation
import LiveTipsCore

// PB-122 (SX3): the CoreChecks of app-T2 engine bridge (breakdown 2.5, 3.1). Failing first: the token never appears in
// the process arguments, the environment or the log. A /bin/sh fake worker records its own argv and environment and
// echoes what it got on stdin into stderr and a log event, so a leak would reach the log sink. Only TEST-ONLY sentinels;
// the real Keychain is never touched here.
func sx3CheckT2() async {
    sx3T2SpawnHasNoSecret()
    sx3T2Protocol()
    sx3T2PauseRules()
    sx3T2UploadPauses()
    sx3T2DedupKey()
    await sx3T2TokenAccessor()
    await sx3T2Refusals()
    await sx3T2FakeWorker()
    await sx3T2PauseBeforeStart()
}

private let t2Token1 = "TEST-ONLY-access-token-1"
private let t2Token2 = "TEST-ONLY-access-token-2"
private let t2Dedup = Data("TEST-ONLY-dedup-key-0123456789ab".utf8).base64EncodedString()

private func t2Wait(_ seconds: Double, _ cond: () -> Bool) async -> Bool {
    let end = Date().addingTimeInterval(seconds)
    while Date() < end {
        if cond() { return true }
        try? await Task.sleep(nanoseconds: 20_000_000)
    }
    return cond()
}

/// The row's failing-first check, on the spawn and on a configured Process.
func sx3T2SpawnHasNoSecret() {
    let secrets = [t2Token1, t2Dedup]
    let base = ["PATH": "/usr/bin:/bin", "HOME": "/Users/example", "PACENOTE_ACCESS": t2Token1, "X_" + t2Dedup: "1"]
    let s = SX3Engine.spawn(python: "/usr/bin/python3", coreDir: "/tmp/core", support: "/tmp/support", base: base, secrets: secrets)
    expect(s.arguments == ["-u", "-m", "livetips_m0.sx3.worker"], "SX3 T2: the worker runs as python -u -m livetips_m0.sx3.worker")
    expect(s.clean(of: secrets), "SX3 T2: the spawn carries no token or dedup key")
    expect(s.environment["PATH"] == "/usr/bin:/bin" && s.environment["PACENOTE_ACCESS"] == nil && s.environment["X_" + t2Dedup] == nil,
           "SX3 T2: an environment entry that holds a secret (by value or name) is dropped, the rest stays")
    expect(s.environment["LT_SUPPORT_DIR"] == "/tmp/support" && s.directory == "/tmp/core", "SX3 T2: support folder and core folder")
    // what the Process itself will be started with
    let p = Process()
    s.configure(p)
    let argv = [p.executableURL?.path ?? ""] + (p.arguments ?? [])
    let env = p.environment ?? [:]
    expect(!argv.contains { a in secrets.contains { a.contains($0) } }, "SX3 T2: no secret in the Process arguments")
    expect(!env.contains { kv in secrets.contains { kv.key.contains($0) || kv.value.contains($0) } }, "SX3 T2: no secret in the Process environment")
    // negative control: a leaky spawn is caught by the same test
    var leaky = s; leaky.arguments += ["--token", t2Token1]
    expect(!leaky.clean(of: secrets), "SX3 T2: a token in the arguments is detected")
    var leakyEnv = s; leakyEnv.environment["SX3_TOKEN"] = t2Token1
    expect(!leakyEnv.clean(of: secrets), "SX3 T2: a token in the environment is detected")
}

func sx3T2Protocol() {
    func obj(_ d: Data) -> [String: Any] {
        expect(d.last == 10 && !d.dropLast().contains(10), "SX3 T2: one JSON object per line")
        return ((try? JSONSerialization.jsonObject(with: d)) as? [String: Any]) ?? [:]
    }
    let h = obj(SX3Engine.hello(api: "https://api.example.com", token: t2Token1, dedupKey: t2Dedup))
    expect(h["op"] as? String == "hello" && h["v"] as? Int == 1 && h["token"] as? String == t2Token1 && h["dedup_key"] as? String == t2Dedup
           && h["api"] as? String == "https://api.example.com", "SX3 T2: the hello carries the api, the token and the dedup key")
    expect(obj(SX3Engine.encode(.token(t2Token2)))["token"] as? String == t2Token2, "SX3 T2: a fresh token line")
    let st = obj(SX3Engine.encode(.start(project: "orbit", dryRun: true)))
    expect(st["op"] as? String == "start" && st["project"] as? String == "orbit" && st["dry_run"] as? Bool == true, "SX3 T2: start with dry run")
    expect(obj(SX3Engine.encode(.pause(.battery)))["reason"] as? String == "battery", "SX3 T2: pause names the reason")
    expect(obj(SX3Engine.encode(.resume))["op"] as? String == "resume" && obj(SX3Engine.encode(.stop))["op"] as? String == "stop", "SX3 T2: resume, stop")

    func ev(_ s: String) -> SX3Engine.Event? { SX3Engine.event(Data(s.utf8)) }
    expect(ev(#"{"event":"ready","v":1}"#) == .ready(version: 1), "SX3 T2: ready")
    expect(ev(#"{"event":"progress","files_done":1,"files_total":4,"bytes_done":100,"bytes_total":400,"extra":"x"}"#)
           == .progress(.init(filesDone: 1, filesTotal: 4, bytesDone: 100, bytesTotal: 400)), "SX3 T2: progress, extra field ignored")
    expect(ev(#"{"event":"progress","files_done":true,"bytes_done":-5}"#) == .progress(.init()), "SX3 T2: a bool or negative count reads 0")
    expect(ev(#"{"event":"state","state":"paused","reason":"metered"}"#) == .state("paused", reason: "metered"), "SX3 T2: state")
    expect(ev(#"{"event":"need_token"}"#) == .needToken && ev(#"{"event":"needs_fetch","ref":"calls/a.m4a"}"#) == .needsFetch(ref: "calls/a.m4a"),
           "SX3 T2: need_token, needs_fetch")
    expect(ev(#"{"event":"brand_new"}"#) == nil && ev("not json") == nil && ev("") == nil && ev(#"{"state":"done"}"#) == nil
           && ev(#"{"event":"state"}"#) == nil, "SX3 T2: an unknown or broken line is ignored")

    var s = SX3Engine.Status()
    expect(s.phase == .idle, "SX3 T2: idle at first")
    s.apply(.ready(version: 1)); expect(s.phase == .running, "SX3 T2: ready means running")
    s.apply(.progress(.init(filesDone: 1, filesTotal: 4, bytesDone: 100, bytesTotal: 400)))
    expect(abs(s.progress.fraction - 0.25) < 1e-9, "SX3 T2: progress by bytes")
    expect(abs(SX3Engine.Progress(filesDone: 1, filesTotal: 2).fraction - 0.5) < 1e-9 && SX3Engine.Progress().fraction == 0
           && SX3Engine.Progress(bytesDone: 900, bytesTotal: 400).fraction == 1, "SX3 T2: progress by files, none, capped")
    s.apply(.state("paused", reason: "battery")); expect(s.phase == .paused(.battery), "SX3 T2: paused for the battery")
    s.apply(.state("paused", reason: "weird")); expect(s.phase == .paused(.call), "SX3 T2: an unknown pause reason still shows paused")
    s.apply(.state("dancing", reason: nil)); expect(s.phase == .paused(.call), "SX3 T2: an unknown state changes nothing")
    s.apply(.needsFetch(ref: "a")); s.apply(.needsFetch(ref: "a")); expect(s.needsFetch == ["a"], "SX3 T2: needs_fetch listed once")
    s.apply(.state("done", reason: nil)); s.exited(status: 0); expect(s.phase == .done, "SX3 T2: done stays done after exit")
    var k = SX3Engine.Status(); k.apply(.ready(version: 1)); k.exited(status: 9)
    expect(k.phase == .failed("exited 9"), "SX3 T2: an exit without done is a stop the UI shows")
    expect(SX3Engine.PauseReason.allCases.map(\.textKey) == ["storage.migrate.paused.call", "storage.migrate.paused.battery", "storage.migrate.paused.metered"],
           "SX3 T2: the pause texts are the app-T1 keys")
}

/// Spec 8.2 step 2: paused during a call, on battery under 20%, on a metered network.
func sx3T2PauseRules() {
    typealias C = SX3Engine.Conditions
    expect(SX3Engine.pauseReason(C()) == nil, "SX3 T2: nothing in the way runs")
    expect(SX3Engine.pauseReason(C(inCall: true)) == .call, "SX3 T2: a call pauses")
    expect(SX3Engine.pauseReason(C(onBattery: true, batteryPercent: 19)) == .battery, "SX3 T2: 19% on battery pauses")
    expect(SX3Engine.pauseReason(C(onBattery: true, batteryPercent: 20)) == nil, "SX3 T2: 20% on battery runs")
    expect(SX3Engine.pauseReason(C(onBattery: false, batteryPercent: 5)) == nil, "SX3 T2: a low battery on power runs")
    expect(SX3Engine.pauseReason(C(onBattery: true, batteryPercent: nil)) == nil, "SX3 T2: an unknown level runs")
    expect(SX3Engine.pauseReason(C(metered: true)) == .metered, "SX3 T2: a metered network pauses")
    expect(SX3Engine.pauseReason(C(inCall: true, onBattery: true, batteryPercent: 3, metered: true)) == .call
           && SX3Engine.pauseReason(C(onBattery: true, batteryPercent: 3, metered: true)) == .battery, "SX3 T2: call, then battery, then network")
}

/// PB-279: the pauses reach the upload pass. The level, the `paused` answer and the app feeding all three conditions.
func sx3T2UploadPauses() {
    expect(SX3Engine.batteryPercent(current: 19, max: 100) == 19 && SX3Engine.batteryPercent(current: 4000, max: 8000) == 50
           && SX3Engine.batteryPercent(current: 120, max: 100) == 100, "SX3 T2 PB-279: the level is a whole percent of the capacity")
    expect(SX3Engine.batteryPercent(current: nil, max: 100) == nil && SX3Engine.batteryPercent(current: 5, max: nil) == nil
           && SX3Engine.batteryPercent(current: 5, max: 0) == nil && SX3Engine.batteryPercent(current: -1, max: 100) == nil,
           "SX3 T2 PB-279: an unknown level is nil, so it never pauses")
    func msg(_ s: String) -> SX3Engine.Message? { SX3Engine.message(Data(s.utf8)) }
    if case let .pending(p)? = msg(#"{"event":"pending","id":"u1","project":"srv-1","files":4,"calls":1,"confirmed":0,"oldest":null,"paused":"battery"}"#)?.event {
        expect(p.paused == SX3Engine.PauseReason.battery.rawValue && p.files == 4 && p.confirmed == 0, "SX3 T2 PB-279: a paused pass answer carries the reason")
    } else { expect(false, "SX3 T2 PB-279: a paused pending answer decodes") }
    if case let .pending(p)? = msg(#"{"event":"pending","id":"u1","project":"srv-1","files":0,"calls":0,"confirmed":2,"oldest":null}"#)?.event {
        expect(p.paused == nil, "SX3 T2 PB-279: a pass that ran has no pause")
    } else { expect(false, "SX3 T2 PB-279: a normal pending answer decodes") }
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let svc = src("SX3Service.swift"), win = src("StorageSwitchWindow.swift"), power = src("PowerWatch.swift"), engine = src("CallEngine.swift")
    expect(svc.contains("SX3Engine.Conditions(inCall: CallEngine.shared.isRunning, onBattery: PowerState.onBattery")
           && svc.contains("batteryPercent: PowerWatch.percent, metered: metered") && svc.contains("startConditionWatch()")
           && svc.contains("func setMetered(_ m: Bool)"), "SX3 T2 PB-279: the service feeds the call, the battery with its level and the network")
    expect(power.contains("SX3Service.shared.refreshConditions()") && power.contains("kIOPSCurrentCapacityKey"),
           "SX3 T2 PB-279: a change of the power source or of the level reaches the worker")
    expect(engine.contains("SX3Service.shared.setMetered(metered)") && engine.contains("path.isExpensive || path.isConstrained")
           && engine.contains("if r.paused != nil { pausedPass = true; break }"), "SX3 T2 PB-279: a metered network pauses; a paused pass stops the loop")
    expect(!win.contains("SX3Engine.Conditions()") && !win.contains("feedConditions"),
           "SX3 T2 PB-279: the end of a move never clears a pause that still holds")
}

func sx3T2DedupKey() {
    expect(SecretStore.Key.sx3DedupKey.rawValue == "sx3_dedup_key", "SX3 T2: the Keychain key name")
    expect(!KeyScope.copyable.contains("sx3_dedup_key"), "SX3 T2: the dedup key is never copied to another account")
    expect(SX3Engine.validDedupKey(t2Dedup) && !SX3Engine.validDedupKey("abc") && !SX3Engine.validDedupKey(nil)
           && !SX3Engine.validDedupKey(Data(count: 16).base64EncodedString()), "SX3 T2: a dedup key is 32 bytes in base64")
    let r1 = SX3Engine.randomDedupKey(), r2 = SX3Engine.randomDedupKey()
    expect(SX3Engine.validDedupKey(r1) && SX3Engine.validDedupKey(r2) && r1 != r2,
           "SX3 T2: a new key is random and valid")
    var saved: String?, sets = 0
    let made = SX3Engine.dedupKey(has: { false }, get: { nil }, set: { saved = $0; sets += 1; return true }, random: { t2Dedup })
    expect(made == .key(t2Dedup) && saved == t2Dedup && sets == 1, "SX3 T2: no key yet: one is made and saved")
    sets = 0
    expect(SX3Engine.dedupKey(has: { true }, get: { t2Dedup }, set: { _ in sets += 1; return true }) == .key(t2Dedup) && sets == 0,
           "SX3 T2: a stored key is used as it is")
    expect(SX3Engine.dedupKey(has: { true }, get: { nil }, set: { _ in sets += 1; return true }) == .unreadable && sets == 0,
           "SX3 T2: a stored key that cannot be read is never replaced")
    expect(SX3Engine.dedupKey(has: { true }, get: { "short" }, set: { _ in sets += 1; return true }) == .unreadable && sets == 0,
           "SX3 T2: a damaged stored key is never replaced")
    expect(SX3Engine.dedupKey(has: { false }, get: { nil }, set: { _ in false }, random: { t2Dedup }) == .saveFailed,
           "SX3 T2: a key that cannot be saved is not used")
    expect(SX3Engine.dedupKey(has: { false }, get: { nil }, set: { _ in true }, random: { nil }) == .saveFailed, "SX3 T2: no randomness, no key")
}

func sx3T2TokenAccessor() async {
    let before = PacenoteServer.accessTokenProvider
    defer { PacenoteServer.accessTokenProvider = before }
    PacenoteServer.accessTokenProvider = nil
    let none = await PacenoteServer.workerAccessToken()
    expect(none == nil, "SX3 T2: no provider, no token")
    PacenoteServer.accessTokenProvider = { "pna_TEST-ONLY" }
    let good = await PacenoteServer.workerAccessToken()
    expect(good == "pna_TEST-ONLY", "SX3 T2: the provider's access token")
    PacenoteServer.accessTokenProvider = { "something-else" }
    let other = await PacenoteServer.workerAccessToken()
    expect(other == nil, "SX3 T2: only a Pacenote access token")
    struct Out: Error {}
    PacenoteServer.accessTokenProvider = { throw Out() }
    let thrown = await PacenoteServer.workerAccessToken()
    expect(thrown == nil, "SX3 T2: signed out gives no token")
}

func sx3T2Refusals() async {
    let sh = SX3Engine.Spawn(executable: "/bin/sh", arguments: ["-c", "exit 0"], environment: [:])
    func worker(_ s: SX3Engine.Spawn, token: String?, dedup: String = t2Dedup) -> SX3Worker {
        SX3Worker(spawn: s, api: "https://api.example.com", dedupKey: dedup, token: { token }, queue: DispatchQueue(label: "t2r"),
                  log: { _ in }, onStatus: { _ in })
    }
    func err(_ w: SX3Worker, flag: Bool) async -> SX3Worker.StartError? {
        do { try await w.start(flagOn: flag); w.terminate(); return nil } catch { return error as? SX3Worker.StartError }
    }
    let off = await err(worker(sh, token: t2Token1), flag: false)
    expect(off == .flagOff, "SX3 T2: the flag sx3 off starts nothing")
    let noToken = await err(worker(sh, token: nil), flag: true)
    expect(noToken == .noToken, "SX3 T2: no token starts nothing")
    let noKey = await err(worker(sh, token: t2Token1, dedup: "x"), flag: true)
    expect(noKey == .noDedupKey(.unreadable), "SX3 T2: no dedup key starts nothing")
    var leaky = sh; leaky.arguments.append(t2Token1)
    let leak = await err(worker(leaky, token: t2Token1), flag: true)
    expect(leak == .launch("a secret in the spawn"), "SX3 T2: a spawn with the token is refused")
    expect(SX3Engine.redact("a \(t2Token1) b pna_abc.DEF c Bearer xyz", secrets: [t2Token1]) == "a [redacted] b [redacted] c [redacted]",
           "SX3 T2: redaction of a given value, a pna_ token and a Bearer value")
}

private let t2FakeWorker = #"""
out="$1"
printf '%s\n' "$0" "$@" > "$out/argv"
env > "$out/env"
IFS= read -r hello
printf '%s\n' "$hello" > "$out/hello"
printf 'careless worker got: %s\n' "$hello" >&2
echo '{"event":"ready","v":1}'
echo '{"event":"progress","files_done":1,"files_total":4,"bytes_done":100,"bytes_total":400}'
echo '{"event":"need_token"}'
IFS= read -r tok
printf '%s\n' "$tok" > "$out/token"
printf 'careless worker refreshed: %s\n' "$tok" >&2
echo '{"event":"log","message":"echo TEST-ONLY-access-token-2 into a log event"}'
IFS= read -r c1
echo '{"event":"state","state":"paused","reason":"call"}'
IFS= read -r c2
printf '%s\n%s\n' "$c1" "$c2" > "$out/cmd"
echo '{"event":"state","state":"running"}'
echo '{"event":"state","state":"done"}'
"""#

/// The whole bridge against a fake worker: secrets over stdin only, a token refresh on need_token, pause and resume,
/// the status for the UI, and nothing secret in the log.
func sx3T2FakeWorker() async {
    let fm = FileManager.default
    let dir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("sx3-t2-\(UUID().uuidString)")
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: dir) }
    let script = dir.appendingPathComponent("fake_worker.sh")
    try? Data(t2FakeWorker.utf8).write(to: script)
    func read(_ n: String) -> String { (try? String(contentsOf: dir.appendingPathComponent(n), encoding: .utf8)) ?? "" }

    let secrets = [t2Token1, t2Token2, t2Dedup]
    let env = SX3Engine.environment(base: ["PATH": "/usr/bin:/bin", "LEAK": t2Token1], support: dir.path, secrets: [t2Token1, t2Dedup])
    let spawn = SX3Engine.Spawn(executable: "/bin/sh", arguments: [script.path, dir.path], environment: env, directory: dir.path)
    let lock = NSLock()
    var logs: [String] = [], statuses: [SX3Engine.Status] = []
    var tokens = [t2Token1, t2Token2]
    let w = SX3Worker(spawn: spawn, api: "https://api.example.com", dedupKey: t2Dedup,
                      token: { lock.withLock { tokens.isEmpty ? nil : tokens.removeFirst() } },
                      queue: DispatchQueue(label: "t2-fake"),
                      log: { l in lock.withLock { logs.append(l) } },
                      onStatus: { s in lock.withLock { statuses.append(s) } })
    defer { w.terminate() }
    do { try await w.start(flagOn: true) } catch { expect(false, "SX3 T2: the fake worker starts (\(error))"); return }

    let refreshed = await t2Wait(10) { !read("token").isEmpty }
    expect(refreshed, "SX3 T2: the worker asked for a token and got one")
    w.update(.init(inCall: true))
    w.update(.init(inCall: true))         // no change: nothing sent
    w.update(.init())
    let finished = await t2Wait(10) { lock.withLock { statuses.last?.phase == .done } }
    expect(finished, "SX3 T2: the run ends done")
    _ = await t2Wait(5) { !w.running }
    _ = await t2Wait(2) { lock.withLock { logs.contains { $0.contains("exited") } } }

    let argv = read("argv"), procEnv = read("env"), hello = read("hello"), tok = read("token"), cmd = read("cmd")
    for s in secrets {
        expect(!argv.contains(s), "SX3 T2: the worker's own argv holds no secret")
        expect(!procEnv.contains(s), "SX3 T2: the worker's own environment holds no secret")
    }
    expect(argv.contains("fake_worker.sh"), "SX3 T2: the fake worker recorded its argv")
    expect(hello.contains(t2Token1) && hello.contains(t2Dedup) && hello.contains(#""op":"hello""#), "SX3 T2: token and dedup key came over stdin")
    expect(tok.contains(#""op":"token""#) && tok.contains(t2Token2), "SX3 T2: need_token is answered with a fresh token over stdin")
    let lines = cmd.split(separator: "\n").map(String.init)
    expect(lines.count == 2 && lines[0].contains(#""op":"pause""#) && lines[0].contains(#""reason":"call""#) && lines[1].contains(#""op":"resume""#),
           "SX3 T2: a call pauses, its end resumes, a repeat sends nothing")

    let (allLogs, seen) = lock.withLock { (logs.joined(separator: "\n"), statuses) }
    for s in secrets { expect(!allLogs.contains(s), "SX3 T2: the log never holds a token or the dedup key") }
    expect(allLogs.contains("careless worker got") && allLogs.contains("[redacted]"), "SX3 T2: the worker's stderr reaches the log, redacted")
    expect(seen.contains { $0.phase == .paused(.call) } && seen.contains { abs($0.progress.fraction - 0.25) < 1e-9 },
           "SX3 T2: the UI saw the pause and the progress")
    expect(seen.last?.phase == .done, "SX3 T2: the last status after the exit is done, never a stale failed")
}

private let t2PausedWorker = #"""
out="$1"
IFS= read -r hello
IFS= read -r first
printf '%s\n' "$first" > "$out/first"
echo '{"event":"error","code":"TEST-ONLY-access-token-1","message":"x"}'
echo '{"event":"state","state":"failed","reason":"server said TEST-ONLY-access-token-1"}'
"""#

/// A call that began before the start pauses the worker at once; the worker's own failure words reach the UI redacted.
func sx3T2PauseBeforeStart() async {
    let fm = FileManager.default
    let dir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("sx3-t2p-\(UUID().uuidString)")
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: dir) }
    let script = dir.appendingPathComponent("paused_worker.sh")
    try? Data(t2PausedWorker.utf8).write(to: script)
    let lock = NSLock()
    var statuses: [SX3Engine.Status] = []
    let w = SX3Worker(spawn: SX3Engine.Spawn(executable: "/bin/sh", arguments: [script.path, dir.path], environment: ["PATH": "/usr/bin:/bin"]),
                      api: "https://api.example.com", dedupKey: t2Dedup, token: { t2Token1 }, queue: DispatchQueue(label: "t2-paused"),
                      log: { _ in }, onStatus: { s in lock.withLock { statuses.append(s) } })
    defer { w.terminate() }
    w.update(.init(inCall: true))
    do { try await w.start(flagOn: true) } catch { expect(false, "SX3 T2: the paused worker starts (\(error))"); return }
    let gotFirst = await t2Wait(10) { !((try? String(contentsOf: dir.appendingPathComponent("first"), encoding: .utf8)) ?? "").isEmpty }
    let first = (try? String(contentsOf: dir.appendingPathComponent("first"), encoding: .utf8)) ?? ""
    expect(gotFirst && first.contains(#""op":"pause""#) && first.contains(#""reason":"call""#), "SX3 T2: a call before the start pauses right after the hello")
    let ended = await t2Wait(10) { !w.running }
    _ = await t2Wait(2) { lock.withLock { statuses.last.map { if case .failed = $0.phase { return true }; return false } ?? false } }
    let last = lock.withLock { statuses.last }
    expect(ended && last?.phase == .failed("server said [redacted]"), "SX3 T2: a failure reason reaches the UI redacted")
    expect(last?.lastError == "[redacted]", "SX3 T2: an error code reaches the UI redacted")
}
