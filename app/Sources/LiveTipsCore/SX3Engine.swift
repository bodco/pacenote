import Foundation
import Security

// PB-122 (SX3) app-T2, spec 8.2 and 3.1: the bridge between the app and the SX3 engine worker (the Python core,
// breakdown decision 1). Swift keeps what only the Mac has (the Keychain, the call state, the battery and the network)
// and drives the worker over JSON lines, the way it drives the evidence worker.
//
// Secrets: the session token and the dedup key reach the worker ONLY over its stdin. They are never in the process
// arguments, never in its environment, never in a log line (the worker's stderr and its log events are redacted before
// the log sink sees them). The token is short-lived (15 minutes), so it is sent again whenever the worker asks.
//
// The protocol (version 1). No Python worker exists yet: the engine pipeline that adds `livetips_m0.sx3.worker` follows
// these shapes; the module and its arguments are parameters here, so it can change without touching the bridge.
//   app -> worker (stdin), one JSON object per line:
//     {"op":"hello","v":1,"api":"<server base>","token":"<access token>","dedup_key":"<base64, 32 bytes>"}  first line
//     {"op":"token","token":"<access token>"}                         a fresh token (after need_token, or pushed)
//     {"op":"start","project":"<uid>","dry_run":true|false}            inventory (dry run) or upload of one project
//     {"op":"pause","reason":"call"|"battery"|"metered"}  {"op":"resume"}  {"op":"stop"}
//   worker -> app (stdout), one JSON object per line; an unknown event or field is ignored:
//     {"event":"ready","v":1}
//     {"event":"progress","files_done":n,"files_total":n,"bytes_done":n,"bytes_total":n}
//     {"event":"state","state":"running"|"paused"|"done"|"failed","reason":"..."}
//     {"event":"need_token"}
//     {"event":"needs_fetch","ref":"<file ref>"}       a file listed with a Drive id but gone locally (engine-T8)
//     {"event":"error","code":"...","message":"..."}   {"event":"log","message":"..."}

public enum SX3Engine {
    public static let protocolVersion = 1
    /// The worker module of the Python core (`python -u -m <module>`).
    public static let workerModule = "livetips_m0.sx3.worker"

    // MARK: spawn

    /// What a worker process is started with. Built before the process, so a check can read it; `configure` copies it
    /// onto the Process unchanged.
    public struct Spawn: Equatable {
        public var executable: String
        public var arguments: [String]
        public var environment: [String: String]
        public var directory: String?
        public init(executable: String, arguments: [String], environment: [String: String], directory: String? = nil) {
            self.executable = executable; self.arguments = arguments; self.environment = environment; self.directory = directory
        }

        /// True when no secret is in the arguments, the executable path or the environment (names and values).
        public func clean(of secrets: [String]) -> Bool {
            let s = secrets.filter { !$0.isEmpty }
            let parts = [executable] + arguments + (directory.map { [$0] } ?? []) + environment.keys + environment.values
            return !parts.contains { p in s.contains { p.contains($0) } }
        }

        public func configure(_ p: Process) {
            p.executableURL = URL(fileURLWithPath: executable)
            p.arguments = arguments
            p.environment = environment
            if let directory { p.currentDirectoryURL = URL(fileURLWithPath: directory) }
        }
    }

    /// The environment of a worker: the base without any entry that carries a secret (by value), plus the support folder.
    public static func environment(base: [String: String], support: String, secrets: [String]) -> [String: String] {
        let s = secrets.filter { !$0.isEmpty }
        var env = base.filter { kv in !s.contains { kv.value.contains($0) || kv.key.contains($0) } }
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        env["LT_SUPPORT_DIR"] = support
        return env
    }

    /// The worker of the Python core: `python -u -m livetips_m0.sx3.worker`, in the core's folder. No secret goes here.
    public static func spawn(python: String, coreDir: String, support: String, base: [String: String],
                             secrets: [String], module: String = workerModule) -> Spawn {
        Spawn(executable: python, arguments: ["-u", "-m", module],
              environment: environment(base: base, support: support, secrets: secrets), directory: coreDir)
    }

    // MARK: app -> worker

    public enum Command: Equatable {
        case token(String)
        case start(project: String, dryRun: Bool)
        case pause(PauseReason)
        case resume
        case stop
    }

    static func line(_ o: [String: Any]) -> Data {
        // no escaped slashes: a base64 key keeps its exact text, so redaction by value finds it if a worker echoes it
        var d = (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys, .withoutEscapingSlashes])) ?? Data("{}".utf8)
        d.append(10)
        return d
    }

    /// The first line on stdin: who the worker talks to and with which secrets.
    public static func hello(api: String, token: String, dedupKey: String) -> Data {
        line(["op": "hello", "v": protocolVersion, "api": api, "token": token, "dedup_key": dedupKey])
    }

    public static func encode(_ c: Command) -> Data {
        switch c {
        case .token(let t): return line(["op": "token", "token": t])
        case .start(let p, let dry): return line(["op": "start", "project": p, "dry_run": dry])
        case .pause(let r): return line(["op": "pause", "reason": r.rawValue])
        case .resume: return line(["op": "resume"])
        case .stop: return line(["op": "stop"])
        }
    }

    // MARK: worker -> app

    public struct Progress: Equatable {
        public var filesDone = 0, filesTotal = 0
        public var bytesDone: Int64 = 0, bytesTotal: Int64 = 0
        public init(filesDone: Int = 0, filesTotal: Int = 0, bytesDone: Int64 = 0, bytesTotal: Int64 = 0) {
            self.filesDone = filesDone; self.filesTotal = filesTotal; self.bytesDone = bytesDone; self.bytesTotal = bytesTotal
        }
        /// 0...1 by bytes (recordings dominate the time), else by files; 0 when nothing is known yet.
        public var fraction: Double {
            if bytesTotal > 0 { return min(1, max(0, Double(bytesDone) / Double(bytesTotal))) }
            if filesTotal > 0 { return min(1, max(0, Double(filesDone) / Double(filesTotal))) }
            return 0
        }
    }

    public enum Event: Equatable {
        case ready(version: Int)
        case progress(Progress)
        case state(String, reason: String?)
        case needToken
        case needsFetch(ref: String)
        case error(code: String, message: String)
        case log(String)
    }

    static func int64(_ v: Any?) -> Int64 {
        if let n = v as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() { return max(0, n.int64Value) }
        return 0
    }

    /// One stdout line; nil for an empty, broken or unknown line (ignored, so a newer worker does not stop an older app).
    public static func event(_ data: Data) -> Event? {
        guard let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any], let e = o["event"] as? String else { return nil }
        switch e {
        case "ready": return .ready(version: Int(int64(o["v"])))
        case "progress":
            return .progress(Progress(filesDone: Int(int64(o["files_done"])), filesTotal: Int(int64(o["files_total"])),
                                      bytesDone: int64(o["bytes_done"]), bytesTotal: int64(o["bytes_total"])))
        case "state":
            guard let s = o["state"] as? String, !s.isEmpty else { return nil }
            return .state(s, reason: o["reason"] as? String)
        case "need_token": return .needToken
        case "needs_fetch":
            guard let r = o["ref"] as? String, !r.isEmpty else { return nil }
            return .needsFetch(ref: r)
        case "error": return .error(code: (o["code"] as? String) ?? "", message: (o["message"] as? String) ?? "")
        case "log": return .log((o["message"] as? String) ?? "")
        default: return nil
        }
    }

    // MARK: state for the UI

    /// Spec 8.2 step 2: why an upload waits. The raw value is the protocol word and the end of the L10n key
    /// `storage.migrate.paused.<reason>`.
    public enum PauseReason: String, CaseIterable {
        case call, battery, metered
        public var textKey: String { "storage.migrate.paused." + rawValue }
    }

    public enum Phase: Equatable {
        case idle, starting, running
        case paused(PauseReason)
        case done
        case failed(String)
    }

    /// What the migration screen shows (app-T7 reads it).
    public struct Status: Equatable {
        public var phase: Phase = .idle
        public var progress = Progress()
        public var lastError: String?
        public var needsFetch: [String] = []
        public init() {}

        public mutating func apply(_ e: Event) {
            switch e {
            case .ready: if phase == .idle || phase == .starting { phase = .running }
            case .progress(let p): progress = p
            case .state(let s, let reason):
                switch s {
                case "running": phase = .running
                case "paused": phase = .paused(reason.flatMap(PauseReason.init(rawValue:)) ?? .call)
                case "done": phase = .done
                case "failed": phase = .failed(reason ?? "failed")
                default: break
                }
            case .error(let code, _): lastError = code.isEmpty ? "error" : code
            case .needsFetch(let ref): if !needsFetch.contains(ref) { needsFetch.append(ref) }
            case .needToken, .log: break
            }
        }

        /// The worker ended without saying done or failed: the run stopped (a restart resumes from the manifest).
        public mutating func exited(status: Int32) {
            switch phase {
            case .done, .failed: break
            default: phase = .failed("exited \(status)")
            }
        }
    }

    // MARK: pause rules (spec 8.2 step 2)

    public struct Conditions: Equatable {
        public var inCall = false
        public var onBattery = false
        /// 0...100, nil when not known (a Mac without a battery).
        public var batteryPercent: Int?
        public var metered = false
        public init(inCall: Bool = false, onBattery: Bool = false, batteryPercent: Int? = nil, metered: Bool = false) {
            self.inCall = inCall; self.onBattery = onBattery; self.batteryPercent = batteryPercent; self.metered = metered
        }
    }

    public static let batteryFloor = 20

    /// Paused during a call, on battery under 20% and on a metered network; nil = may run. A call wins (it is the
    /// product), then the battery, then the network.
    public static func pauseReason(_ c: Conditions) -> PauseReason? {
        if c.inCall { return .call }
        if c.onBattery, let p = c.batteryPercent, p < batteryFloor { return .battery }
        if c.metered { return .metered }
        return nil
    }

    // MARK: redaction

    /// A log line without the secrets: each given value, any `pna_` token and any `Bearer` value is replaced.
    public static func redact(_ s: String, secrets: [String]) -> String {
        var out = s
        for v in secrets where !v.isEmpty { out = out.replacingOccurrences(of: v, with: "[redacted]") }
        for pattern in [#"pna_[A-Za-z0-9._\-]+"#, #"(?i)bearer\s+[A-Za-z0-9._\-~+/=]+"#] {
            if let re = try? NSRegularExpression(pattern: pattern) {
                out = re.stringByReplacingMatches(in: out, range: NSRange(out.startIndex..., in: out), withTemplate: "[redacted]")
            }
        }
        return out
    }

    // MARK: the dedup key (spec 3.1, contract 2.5)

    public enum DedupKey: Equatable {
        case key(String)
        /// In the Keychain but not readable (the prompt was denied) or not a valid key: never replaced by a new one,
        /// since a new key would make every uploaded file look changed.
        case unreadable
        case saveFailed
    }

    public static let dedupKeyBytes = 32

    public static func validDedupKey(_ s: String?) -> Bool {
        guard let s, let d = Data(base64Encoded: s) else { return false }
        return d.count == dedupKeyBytes
    }

    public static func randomDedupKey() -> String? {
        var b = [UInt8](repeating: 0, count: dedupKeyBytes)
        guard SecRandomCopyBytes(kSecRandomDefault, b.count, &b) == errSecSuccess else { return nil }
        return Data(b).base64EncodedString()
    }

    /// The person's dedup key: the stored one, or a new one when none is stored. Pure over the store (CoreChecks).
    public static func dedupKey(has: () -> Bool, get: () -> String?, set: (String) -> Bool,
                                random: () -> String? = randomDedupKey) -> DedupKey {
        if has() {
            let v = get()
            return validDedupKey(v) ? .key(v!) : .unreadable
        }
        guard let k = random(), validDedupKey(k), set(k) else { return .saveFailed }
        return .key(k)
    }

    public static func dedupKey(store: SecretStore) -> DedupKey {
        dedupKey(has: { store.has(.sx3DedupKey) }, get: { store.get(.sx3DedupKey) }, set: { store.set(.sx3DedupKey, $0) })
    }
}

/// One running SX3 worker. Starts the process from a `Spawn`, writes the hello (token, dedup key) to its stdin, reads
/// its events into a `Status`, answers `need_token` with a fresh token, and pauses or resumes it from the conditions.
/// Callbacks come on `queue`. The log sink gets only redacted text.
public final class SX3Worker {
    public enum StartError: Error, Equatable { case flagOff, noToken, noDedupKey(SX3Engine.DedupKey), launch(String), alreadyRunning }

    private let spawn: SX3Engine.Spawn
    private let api: String
    private let token: () async -> String?
    private let dedupKey: String
    private let log: (String) -> Void
    private let onStatus: (SX3Engine.Status) -> Void
    private let queue: DispatchQueue
    private let lock = NSLock()
    private var process: Process?
    private var stdin: FileHandle?
    private var secrets: [String]
    private var status = SX3Engine.Status()
    private var pausedFor: SX3Engine.PauseReason?

    public init(spawn: SX3Engine.Spawn, api: String, dedupKey: String, token: @escaping () async -> String?,
                queue: DispatchQueue = .main, log: @escaping (String) -> Void, onStatus: @escaping (SX3Engine.Status) -> Void) {
        self.spawn = spawn; self.api = api; self.dedupKey = dedupKey; self.token = token
        self.queue = queue; self.log = log; self.onStatus = onStatus
        self.secrets = [dedupKey]
    }

    public var current: SX3Engine.Status { lock.lock(); defer { lock.unlock() }; return status }
    public var running: Bool { lock.lock(); defer { lock.unlock() }; return process?.isRunning == true }

    private func redacted(_ s: String) -> String {
        lock.lock(); let sec = secrets; lock.unlock()
        return SX3Engine.redact(s, secrets: sec)
    }

    private func remember(_ t: String) { lock.lock(); if !secrets.contains(t) { secrets.append(t) }; lock.unlock() }

    /// Applies an event and queues the new status while the lock is held, so the statuses arrive in the order applied.
    private func emit(_ e: SX3Engine.Event) {
        lock.lock(); defer { lock.unlock() }
        status.apply(e)
        let s = status
        queue.async { self.onStatus(s) }
    }

    /// The worker's own words (a failure reason, an error code) go to the UI redacted too.
    private func cleaned(_ e: SX3Engine.Event) -> SX3Engine.Event {
        switch e {
        case .state(let s, let r): return .state(s, reason: r.map(redacted))
        case .error(let c, let m): return .error(code: redacted(c), message: redacted(m))
        default: return e
        }
    }

    private func say(_ s: String) { let r = redacted(s); queue.async { self.log(r) } }

    /// Starts the worker. Refuses while the flag `sx3` is off, without a token, or when the spawn would carry a secret.
    public func start(flagOn: Bool) async throws {
        guard flagOn else { throw StartError.flagOff }
        guard SX3Engine.validDedupKey(dedupKey) else { throw StartError.noDedupKey(.unreadable) }
        guard let t = await token(), !t.isEmpty else { throw StartError.noToken }
        remember(t)
        lock.lock(); let sec = secrets; let already = process != nil; lock.unlock()
        guard !already else { throw StartError.alreadyRunning }
        guard spawn.clean(of: sec) else { throw StartError.launch("a secret in the spawn") }
        let p = Process()
        spawn.configure(p)
        let inp = Pipe(), out = Pipe(), err = Pipe()
        // a worker that dies must not take the app down with SIGPIPE on the next write
        _ = fcntl(inp.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
        p.standardInput = inp; p.standardOutput = out; p.standardError = err
        do { try p.run() } catch { throw StartError.launch(redacted(error.localizedDescription)) }
        lock.lock(); process = p; stdin = inp.fileHandleForWriting; status.phase = .starting; let paused = pausedFor; lock.unlock()
        say("sx3 worker: started")
        // the exit is applied after the last stdout line (as the evidence worker does), so a "done" is never followed
        // by a stale "failed"
        readLines(out.fileHandleForReading, each: { [weak self] l in self?.handle(l) }, end: { [weak self] in
            p.waitUntilExit()
            self?.exited(p.terminationStatus)
        })
        readLines(err.fileHandleForReading, each: { [weak self] l in self?.say("sx3 worker: " + (String(data: l, encoding: .utf8) ?? "")) })
        write(SX3Engine.hello(api: api, token: t, dedupKey: dedupKey))
        // a call (or a low battery, a metered network) that began before the start pauses the worker at once
        if let paused { write(SX3Engine.encode(.pause(paused))) }
    }

    private func exited(_ code: Int32) {
        lock.lock()
        status.exited(status: code)
        process = nil; stdin = nil       // pausedFor stays: a restart sends the pause again (start)
        let s = status
        queue.async { self.onStatus(s) }
        lock.unlock()
        say("sx3 worker: exited \(code)")
    }

    public func send(_ c: SX3Engine.Command) {
        if case .token(let t) = c { remember(t) }
        write(SX3Engine.encode(c))
    }

    /// Pause or resume from the Mac's state (spec 8.2): sends only on a change.
    public func update(_ c: SX3Engine.Conditions) {
        let r = SX3Engine.pauseReason(c)
        lock.lock(); let was = pausedFor; pausedFor = r; lock.unlock()
        guard r != was else { return }
        send(r.map { .pause($0) } ?? .resume)
    }

    /// Asks the worker to stop, then ends it if it is still there after `grace` seconds.
    public func stop(grace: Double = 5) {
        send(.stop)
        lock.lock(); let p = process; lock.unlock()
        guard let p else { return }
        DispatchQueue.global().asyncAfter(deadline: .now() + grace) { if p.isRunning { p.terminate() } }
    }

    /// Ends the worker at once (the app quits, a check cleans up).
    public func terminate() { lock.lock(); let p = process; lock.unlock(); if p?.isRunning == true { p?.terminate() } }

    private func write(_ d: Data) {
        lock.lock(); let h = stdin; lock.unlock()
        guard let h else { return }
        do { try h.write(contentsOf: d) } catch { say("sx3 worker: stdin closed") }     // never the line itself
    }

    private func handle(_ l: Data) {
        guard let raw = SX3Engine.event(l) else { return }
        let e = cleaned(raw)
        switch e {
        case .needToken:
            Task {
                if let t = await self.token(), !t.isEmpty { self.send(.token(t)) } else { self.say("sx3 worker: no token") }
            }
        case .log(let m): say("sx3 worker: " + m)
        case .error(let code, let m): say("sx3 worker: error \(code) " + m)
        default: break
        }
        emit(e)
    }

    private func readLines(_ fh: FileHandle, each: @escaping (Data) -> Void, end: (() -> Void)? = nil) {
        DispatchQueue.global(qos: .utility).async {
            var buf = Data()
            while true {
                let chunk = fh.availableData
                if chunk.isEmpty { break }
                buf.append(chunk)
                while let nl = buf.firstIndex(of: 10) {
                    let l = Data(buf[buf.startIndex..<nl])
                    buf.removeSubrange(buf.startIndex...nl)
                    if !l.isEmpty { each(l) }
                }
            }
            if !buf.isEmpty { each(buf) }
            end?()
        }
    }
}
