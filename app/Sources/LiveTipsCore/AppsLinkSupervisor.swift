import Foundation

/// PB-385 (PB-162 T15, docs/specs/PB-162-ai-routes-v1.md 4.1, 4.4, 8.2, 8.3, 8.4): the Mac's supervisor of the link
/// process of Ask your Mac (`python -u -m livetips_m0.apps_link serve`). It runs exactly one process while the person is
/// signed in, the Mac is awake and "Let apps use my AI routes" is on; it ends it on switch off, sign-out, an account
/// change, sleep and quit, starts it again with a growing pause when it died, and answers the process's needs from the
/// stores the app keeps (the session's access token, the request keys and keys of `AppsKeyVault` in the Keychain, the
/// token settings and plan switches of `AppsSettings`, the AI settings and the keys the person allowed).
///
/// Three parts: `AppsLinkMachine` is pure (inputs in, effects out; CoreChecks drives every case with a fake clock),
/// `AppsLink.Answer` builds each pipe answer, and `AppsLinkSupervisor` runs the effects on its own serial queue (never the
/// main thread) with an injected process launcher. Nothing here writes a key, a token or a secret to an argument, an
/// environment variable, a file or a log: they go to the process's stdin only, and a log line has event names only.
extension AppsLink {
    public static let module = "livetips_m0.apps_link"
    public static let arguments = ["-u", "-m", module, "serve"]
    /// The secret names the core hides from its children (livetips_m0.routing.HIDDEN_ENV): never in the link's environment.
    public static let hiddenEnv: Set<String> = ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_API", "ANTHROPIC_CUSTOM_HEADERS",
                                                "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"]
    /// The process stops the link when a need is not answered within 10 s (NEED_WAIT_S): the supervisor answers `{}`
    /// (no answer) before that, so a slow store never ends the link.
    public static let needWaitSeconds: Double = 8
    /// The pause before a process that died is started again: 1, 2, 4, ... 60 s, reset after `stableSeconds` up.
    public static let restartPauses: [Double] = [1, 2, 4, 8, 16, 30, 60]
    public static let stableSeconds: Double = 30
    /// The stop line and a closed stdin first; SIGTERM after this, SIGKILL half a second later: gone within 5 s.
    public static let terminateAfterSeconds: Double = 4
    public static let killAfterTerminateSeconds: Double = 0.5
    /// A `stopped` with one of these is the server's word (the switch is off there, a newer socket of this executor):
    /// the link is not started again by itself until the switch is turned off and on, the account changes or the app starts.
    public static let heldWhys: Set<String> = ["consent_revoked", "replaced"]
    /// The process's exit code for a start it cannot use (`bad start`, `no server`): not started again by itself.
    public static let badStartCode: Int32 = 2

    /// The secret names the process may ask for (`{"need": "secret", "name"}`), and the Keychain key of each.
    public static let secretKeys: [String: SecretStore.Key] = ["CLAUDE_API": .claudeAPIKey, "OPENAI_API_KEY": .openaiAPIKey,
                                                               "GEMINI_API_KEY": .geminiAPIKey]

    /// The process as the app's other core processes run: the engine's Python, in the core's folder, with the support
    /// folder; the environment without any name of `hiddenEnv`. No secret is in it.
    public static func spawn(python: String, coreDir: String, support: String, base: [String: String]) -> SX3Engine.Spawn {
        var env = SX3Engine.environment(base: base, support: support, secrets: [])
        for k in hiddenEnv { env[k] = nil }
        return SX3Engine.Spawn(executable: python, arguments: arguments, environment: env, directory: coreDir)
    }

    /// True for a line that is a need, also one `parse` cannot read (it gets `{}`, so the process is never left waiting).
    public static func isNeed(_ text: String) -> Bool {
        ((try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any])?["need"] != nil
    }

    /// A store's answer: found, known to be absent, or unreadable (then nothing is said: never a guess).
    public enum Lookup<T> {
        case found(T), absent, unreadable
    }

    /// What Settings > Apps says about the link, in one line.
    public enum Status: Equatable {
        case off
        /// Waiting for the call to end: the Keychain was not read yet in this run, and a read during a call could prompt.
        case waitingForCall
        /// No executor yet (no app token was made on this Mac): nothing to connect.
        case notReady
        case connecting
        case connected
        case reconnecting(seconds: Int)
        /// The server ended the link (`consent_revoked`, `replaced`).
        case stopped(why: String)
        /// The process cannot start (no engine, a start it refused).
        case failed

        /// The i18n key and its arguments.
        public var text: (key: String, args: [String: String]) {
            switch self {
            case .off: return ("apps.link.off", [:])
            case .waitingForCall: return ("apps.link.waiting", [:])
            case .notReady: return ("apps.link.notReady", [:])
            case .connecting: return ("apps.link.connecting", [:])
            case .connected: return ("apps.link.connected", [:])
            case .reconnecting(let s): return ("apps.link.reconnecting", ["seconds": String(s)])
            case .stopped(let why): return (why == "replaced" ? "apps.link.stopped.replaced" : "apps.link.stopped.consent", [:])
            case .failed: return ("apps.link.failed", [:])
            }
        }
    }

    // MARK: the pipe answers (one JSON line per need; `[:]` is "no answer": the process treats a missing field so)

    public enum Answer {
        /// `{"access_token", "for"}`: `for` is the seconds the token still lives, a minute short. No session: `{}`.
        public static func access(_ t: (token: String, seconds: Double)?) -> [String: Any] {
            guard let t, !t.token.isEmpty else { return [:] }
            return ["access_token": t.token, "for": max(1, Int((t.seconds - 60).rounded(.down)))]
        }

        public static func keys(_ l: Lookup<(enc: String, seed: String)>) -> [String: Any] {
            guard case let .found(k) = l else { return [:] }
            return ["enc_private_key": k.enc, "signing_seed": k.seed]
        }

        /// A key this executor does not have (never made here, revoked) is `null`: its requests are refused. An item that
        /// cannot be read is no answer: no verdict on the request.
        public static func requestKey(_ l: Lookup<String>) -> [String: Any] {
            switch l {
            case .found(let b64): return ["request_key": b64]
            case .absent: return ["request_key": NSNull()]
            case .unreadable: return [:]
            }
        }

        /// A token with no setting is `null`: it may use no route (T16).
        public static func token(_ s: AppsSettings.State, tokenID: String) -> [String: Any] {
            ["token": AppsSettings.tokenAnswer(s, tokenID: tokenID) ?? NSNull()]
        }

        public static func planSwitches(_ s: AppsSettings.State) -> [String: Any] {
            ["plan_switches": AppsSettings.planSwitchesAnswer(s)]
        }

        public static func ai(_ a: [String: Any]?) -> [String: Any] {
            guard let a else { return [:] }
            return ["ai": a]
        }

        /// A key only while "Apps may use my API keys" is on; off is a known no (`""`), never a Keychain read. A name this
        /// app does not know, or a key that is there but cannot be read, is no answer.
        public static func secret(name: String, settings: AppsSettings.State, read: (SecretStore.Key) -> Lookup<String>) -> [String: Any] {
            guard let key = secretKeys[name] else { return [:] }
            guard settings.appsMayUseKeys else { return ["value": ""] }
            switch read(key) {
            case .found(let v): return ["value": v]
            case .absent: return ["value": ""]
            case .unreadable: return [:]
            }
        }

        /// One stdin line.
        public static func line(_ o: [String: Any]) -> Data {
            var d = (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data("{}".utf8)
            d.append(10)
            return d
        }
    }

    /// The `ai` answer: the core's AI config of the ask (`cfg`: the key's name, the routes block, the provider caps), the
    /// Claude model, the chain, the chosen route, the routes that can be tried, the local model and the monthly caps.
    /// OpenAI and Gemini are left out of `connected`: the core's legs read their keys from the environment, which the
    /// link never gets, so naming them would promise a route that cannot answer.
    public static func aiAnswer(sidecarAI: [String: Any], providerCaps: [String: Double], model: String, chain: [String],
                                chosenAsk: String, connected: Set<String>, localModel: String?,
                                budgets: AppConfig.ProviderBudgets) -> [String: Any] {
        var caps: [String: Any] = [:]
        for p in ["claude", "openai", "gemini"] where budgets[p].monthlyUSD > 0 {
            caps[p] = ["monthly_usd": budgets[p].monthlyUSD, "alert_percent": budgets[p].alertPercent]
        }
        let reach = connected.subtracting(["openai", "gemini"]).sorted()
        return ["cfg": ["api_key_env": "CLAUDE_API", "ai": sidecarAI, "provider_caps": providerCaps] as [String: Any],
                "model": model, "chain": chain, "chosen_ask": chosenAsk, "connected": reach,
                "local_model": (localModel?.isEmpty == false ? localModel! : NSNull()) as Any, "caps": caps]
    }
}

// MARK: - the machine

/// The supervisor's decisions, pure. Each input gives the effects to run; `now` is seconds (any clock that moves on).
public struct AppsLinkMachine {
    public struct Conditions: Equatable {
        public var signedIn: Bool
        public var switchOn: Bool
        public var awake: Bool
        /// The Pacenote account (its id or email): another account is another executor and other keys.
        public var account: String
        /// A live call: no Keychain read that could prompt (only after a read worked in this run, and without a prompt).
        public var inCall: Bool
        public init(signedIn: Bool, switchOn: Bool, awake: Bool, account: String, inCall: Bool = false) {
            self.signedIn = signedIn; self.switchOn = switchOn; self.awake = awake; self.account = account; self.inCall = inCall
        }
    }

    public enum Input: Equatable {
        case conditions(Conditions)
        /// The settings or the tokens changed: the executor is looked for again (the first token makes it).
        case refresh
        case executorChecked(AppsLink.Lookup<String>)
        case line(gen: Int, String)
        case exited(gen: Int, code: Int32)
        case timer(Int)
        case terminateDue(gen: Int)
    }

    public enum Effect: Equatable {
        /// Read the executor's id (never make one). `interactive` false: no Keychain prompt.
        case checkExecutor(interactive: Bool)
        case spawn(gen: Int, executorID: String)
        case answer(gen: Int, AppsLink.Line)
        /// A need this app cannot read: `{}`.
        case answerNothing(gen: Int)
        /// The stop line, then stdin closed.
        case stop(gen: Int)
        case scheduleTerminate(gen: Int, after: Double)
        /// SIGTERM, then SIGKILL if it is still there.
        case terminate(gen: Int)
        case schedule(timer: Int, after: Double)
        case deleteRequestKey(String)
        case status(AppsLink.Status)
    }

    public enum Phase: Equatable { case idle, checking, running(Int), stopping(Int) }

    public private(set) var phase: Phase = .idle
    public private(set) var status: AppsLink.Status = .off
    public private(set) var conditions: Conditions?
    /// The server's word that stopped the link (`consent_revoked`, `replaced`).
    public private(set) var held: String?
    /// The process refused its start (exit 2) or there is no engine.
    public private(set) var broken = false
    public private(set) var fails = 0
    private var notReady = false
    /// A Keychain read of the executor worked in this run: later reads ask no prompt, also during a call.
    private var vaultProven = false
    private var upSince: Double?
    private var restartTimer: Int?
    private var timers = 0
    private var gen = 0
    private var runAccount = ""

    public init() {}

    /// A process is there (running or being stopped).
    public var hasProcess: Bool {
        switch phase { case .running, .stopping: return true; default: return false }
    }

    private var want: Bool {
        guard let c = conditions else { return false }
        return c.signedIn && c.switchOn && c.awake && held == nil && !broken
    }

    private mutating func set(_ s: AppsLink.Status) -> [Effect] {
        guard s != status else { return [] }
        status = s
        return [.status(s)]
    }

    private var restingStatus: AppsLink.Status { held.map { .stopped(why: $0) } ?? (broken ? .failed : .off) }

    public mutating func handle(_ input: Input, now: Double) -> [Effect] {
        switch input {
        case .conditions(let c):
            let old = conditions
            conditions = c
            // the server's word and a refused start hold until the person turns the switch off, signs out or changes account
            if old == nil || (old!.switchOn && !c.switchOn) || !c.signedIn || old!.account != c.account {
                held = nil; broken = false; fails = 0
            }
            if old?.account != c.account || old?.switchOn != c.switchOn || old?.signedIn != c.signedIn { notReady = false }
            return evaluate()
        case .refresh:
            notReady = false
            return evaluate()
        case .executorChecked(let found):
            guard phase == .checking else { return [] }
            phase = .idle
            let id: String
            switch found {
            case .found(let x) where !x.isEmpty: id = x
            case .found, .absent: notReady = true; return evaluate()
            case .unreadable:
                // during a call: the read with no prompt failed, so wait for the call's end and read it then; outside a
                // call the person refused the Keychain: not asked again until the switch goes off and on
                if conditions?.inCall == true { vaultProven = false } else { broken = true }
                return evaluate()
            }
            vaultProven = true
            guard want, let c = conditions else { return evaluate() }
            gen += 1
            phase = .running(gen)
            runAccount = c.account
            upSince = nil
            return [.spawn(gen: gen, executorID: id)] + set(.connecting)
        case .line(let g, let text):
            let current: Bool
            switch phase { case .running(let x), .stopping(let x): current = x == g; default: current = false }
            guard current else { return [] }
            let live = phase == .running(g)
            guard let l = AppsLink.parse(text) else {
                return live && AppsLink.isNeed(text) ? [.answerNothing(gen: g)] : []
            }
            switch l {
            case .needAccess, .needKeys, .needRequestKey, .needToken, .needPlanSwitches, .needAI, .needSecret:
                return live ? [.answer(gen: g, l)] : []
            case .up:
                guard live else { return [] }
                upSince = now
                return set(.connected)
            case .down(let r):
                guard live else { return [] }
                if let u = upSince, now - u >= AppsLink.stableSeconds { fails = 0 }
                upSince = nil
                return set(.reconnecting(seconds: max(0, Int(r))))
            case .revoked(let id):
                return [.deleteRequestKey(id)]
            case .stopped(let why):
                if live, let w = why, AppsLink.heldWhys.contains(w) { held = w }
                return []
            }
        case .exited(let g, let code):
            switch phase {
            case .running(let x) where x == g:
                phase = .idle
                if let u = upSince, now - u >= AppsLink.stableSeconds { fails = 0 }
                upSince = nil
                if held != nil { return set(restingStatus) }
                if code == AppsLink.badStartCode { broken = true; return set(.failed) }
                guard want else { return evaluate() }
                let pause = AppsLink.restartPauses[min(fails, AppsLink.restartPauses.count - 1)]
                fails += 1
                timers += 1
                restartTimer = timers
                return [.schedule(timer: timers, after: pause)] + set(.reconnecting(seconds: Int(pause)))
            case .stopping(let x) where x == g:
                phase = .idle
                upSince = nil
                return evaluate()
            default:
                return []
            }
        case .timer(let t):
            guard t == restartTimer else { return [] }
            restartTimer = nil
            return evaluate()
        case .terminateDue(let g):
            return phase == .stopping(g) ? [.terminate(gen: g)] : []
        }
    }

    private mutating func evaluate() -> [Effect] {
        guard let c = conditions else { return [] }
        switch phase {
        case .idle:
            guard want else {
                restartTimer = nil
                return set(restingStatus)
            }
            if restartTimer != nil { return [] }
            if notReady { return set(.notReady) }
            if c.inCall && !vaultProven { return set(.waitingForCall) }
            phase = .checking
            return [.checkExecutor(interactive: !c.inCall)] + set(.connecting)
        case .checking, .stopping:
            return []
        case .running(let g):
            guard !want || c.account != runAccount else { return [] }
            phase = .stopping(g)
            upSince = nil
            return [.stop(gen: g), .scheduleTerminate(gen: g, after: AppsLink.terminateAfterSeconds)]
                + set(want ? .connecting : restingStatus)
        }
    }
}

// MARK: - the process

/// One running link process, as the supervisor sees it.
public protocol AppsLinkChild: AnyObject {
    func write(_ data: Data)
    func closeInput()
    /// SIGTERM.
    func terminate()
    /// SIGKILL when it is still there.
    func kill()
}

public protocol AppsLinkLauncher {
    /// Starts the process. `onLine` gets each stdout line, `onExit` the code once, after the last line (any thread).
    func launch(_ spawn: SX3Engine.Spawn, onLine: @escaping (String) -> Void, onExit: @escaping (Int32) -> Void) throws -> AppsLinkChild
}

/// The vault reads of the supervisor (`AppsKeyVault`; fakes in CoreChecks).
public protocol AppsLinkVault {
    func executorIDLookup() -> AppsLink.Lookup<String>
    func requestKeyLookup<T>(tokenID: String, _ body: (Data) -> T) -> AppsLink.Lookup<T>
    func existingExecutorSecrets<T>(_ body: (_ encPrivateKey: Data, _ signingSeed: Data) -> T) -> AppsLink.Lookup<T>
    func deleteRequestKey(tokenID: String) -> Bool
}

extension AppsKeyVault: AppsLinkVault {}

extension AppsLink.Lookup: Equatable where T: Equatable {}

/// The real process: Foundation `Process` with pipes. Its stdin is the only way in, so a crash of the app closes it and
/// the process stops (it reads EOF as `{"stop": true}`); stderr goes to the null device, so nothing it says is kept.
public struct ProcessAppsLinkLauncher: AppsLinkLauncher {
    public init() {}

    final class Child: AppsLinkChild {
        let p: Process
        private let input: FileHandle
        private let lock = NSLock()
        private var open = true
        init(_ p: Process, _ input: FileHandle) { self.p = p; self.input = input }
        func write(_ data: Data) {
            lock.lock(); defer { lock.unlock() }
            guard open else { return }
            do { try input.write(contentsOf: data) } catch { open = false }
        }
        func closeInput() {
            lock.lock(); defer { lock.unlock() }
            guard open else { return }
            open = false
            try? input.close()
        }
        func terminate() { if p.isRunning { p.terminate() } }
        func kill() { if p.isRunning { _ = Darwin.kill(p.processIdentifier, SIGKILL) } }
    }

    public func launch(_ spawn: SX3Engine.Spawn, onLine: @escaping (String) -> Void, onExit: @escaping (Int32) -> Void) throws -> AppsLinkChild {
        let p = Process()
        spawn.configure(p)
        let inp = Pipe(), out = Pipe()
        // a process that died must not take the app down with SIGPIPE on the next write
        _ = fcntl(inp.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
        p.standardInput = inp
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        try p.run()
        let fh = out.fileHandleForReading
        Thread.detachNewThread {
            var buf = Data()
            while true {
                let chunk = fh.availableData
                if chunk.isEmpty { break }
                buf.append(chunk)
                while let nl = buf.firstIndex(of: 10) {
                    let l = Data(buf[buf.startIndex..<nl])
                    buf.removeSubrange(buf.startIndex...nl)
                    if !l.isEmpty, let s = String(data: l, encoding: .utf8) { onLine(s) }
                }
            }
            if !buf.isEmpty, let s = String(data: buf, encoding: .utf8) { onLine(s) }
            p.waitUntilExit()
            onExit(p.terminationStatus)
        }
        return Child(p, inp.fileHandleForWriting)
    }
}

// MARK: - the driver

/// Runs `AppsLinkMachine` on its own serial queue. The public calls only queue an input, so the main thread never waits
/// for a start, a stop or a Keychain read. Needs are answered one at a time, in the order asked (answers carry no id).
public final class AppsLinkSupervisor {
    public struct Ports {
        /// The vault; `interactive` false during a call (no Keychain prompt).
        public var vault: (_ interactive: Bool) -> AppsLinkVault
        /// `state/apps-settings.json` as it is now (a missing or damaged file is everything off).
        public var settings: () -> AppsSettings.State
        /// A key of the person; `interactive` false during a call: only what is in memory already, never a Keychain read.
        public var secret: (_ key: SecretStore.Key, _ interactive: Bool) -> AppsLink.Lookup<String>
        /// The session's access token and its seconds left; `stale` drops a cached one first. nil: signed out.
        public var access: (_ stale: Bool, _ done: @escaping ((token: String, seconds: Double)?) -> Void) -> Void
        public var ai: (_ done: @escaping ([String: Any]?) -> Void) -> Void
        /// The process and its start line for this executor; nil when there is no engine.
        public var launch: (_ executorID: String) -> (spawn: SX3Engine.Spawn, start: [String: Any])?
        public var launcher: AppsLinkLauncher
        /// Runs `block` after `seconds` (any thread).
        public var after: (_ seconds: Double, _ block: @escaping () -> Void) -> Void
        public var now: () -> Double
        public var onStatus: (AppsLink.Status) -> Void
        public var log: (String) -> Void

        public init(vault: @escaping (Bool) -> AppsLinkVault, settings: @escaping () -> AppsSettings.State,
                    secret: @escaping (SecretStore.Key, Bool) -> AppsLink.Lookup<String>,
                    access: @escaping (Bool, @escaping ((token: String, seconds: Double)?) -> Void) -> Void,
                    ai: @escaping (@escaping ([String: Any]?) -> Void) -> Void,
                    launch: @escaping (String) -> (spawn: SX3Engine.Spawn, start: [String: Any])?,
                    launcher: AppsLinkLauncher = ProcessAppsLinkLauncher(),
                    after: @escaping (Double, @escaping () -> Void) -> Void = { s, b in DispatchQueue.global().asyncAfter(deadline: .now() + s, execute: b) },
                    now: @escaping () -> Double = { ProcessInfo.processInfo.systemUptime },
                    onStatus: @escaping (AppsLink.Status) -> Void, log: @escaping (String) -> Void) {
            self.vault = vault; self.settings = settings; self.secret = secret; self.access = access; self.ai = ai
            self.launch = launch; self.launcher = launcher; self.after = after; self.now = now; self.onStatus = onStatus; self.log = log
        }
    }

    private let ports: Ports
    public let queue: DispatchQueue
    private var machine = AppsLinkMachine()
    private var inbox: [AppsLinkMachine.Input] = []
    private var draining = false
    private var child: AppsLinkChild?
    private var childGen: Int?
    private var needs: [(gen: Int, line: AppsLink.Line?)] = []
    private var inFlight: Int?
    private var seq = 0

    public init(ports: Ports, queue: DispatchQueue = DispatchQueue(label: "pacenote.apps-link", qos: .utility)) {
        self.ports = ports
        self.queue = queue
    }

    // MARK: calls (any thread)

    public func update(_ c: AppsLinkMachine.Conditions) { queue.async { self.feed(.conditions(c)) } }
    public func refresh() { queue.async { self.feed(.refresh) } }

    /// Quit: the stop line and a closed stdin now (the process ends on its own; the app's exit closes the pipe anyway).
    public func shutdown() {
        queue.async {
            guard let c = self.child else { return }
            c.write(AppsLink.Answer.line(AppsLink.stopLine))
            c.closeInput()
        }
    }

    /// For checks: waits until every queued input ran.
    public func settle() { queue.sync {} }

    /// For checks: the machine as it is now.
    public var state: AppsLinkMachine { queue.sync { machine } }

    // MARK: the queue

    private func feed(_ i: AppsLinkMachine.Input) {
        inbox.append(i)
        guard !draining else { return }
        draining = true
        while !inbox.isEmpty {
            let next = inbox.removeFirst()
            if case .exited(let g, _) = next, childGen == g {
                child = nil; childGen = nil
                needs.removeAll { $0.gen == g }
                inFlight = nil
            }
            for e in machine.handle(next, now: ports.now()) { perform(e) }
        }
        draining = false
    }

    private var interactive: Bool { !(machine.conditions?.inCall ?? false) }

    private func perform(_ e: AppsLinkMachine.Effect) {
        switch e {
        case .checkExecutor(let interactive):
            feed(.executorChecked(ports.vault(interactive).executorIDLookup()))
        case .spawn(let g, let executorID):
            guard let plan = ports.launch(executorID) else {
                ports.log("apps link: no engine to start")
                feed(.exited(gen: g, code: AppsLink.badStartCode))
                return
            }
            do {
                let c = try ports.launcher.launch(plan.spawn, onLine: { [weak self] t in
                    self?.queue.async { self?.feed(.line(gen: g, t)) }
                }, onExit: { [weak self] code in
                    self?.queue.async { self?.feed(.exited(gen: g, code: code)) }
                })
                child = c; childGen = g
                c.write(AppsLink.Answer.line(plan.start))
                ports.log("apps link: started")
            } catch {
                ports.log("apps link: not started (\(type(of: error)))")
                feed(.exited(gen: g, code: -1))
            }
        case .answer(let g, let l):
            needs.append((g, l)); pump()
        case .answerNothing(let g):
            needs.append((g, nil)); pump()
        case .stop(let g):
            guard childGen == g, let c = child else { return }
            needs.removeAll { $0.gen == g }
            inFlight = nil
            c.write(AppsLink.Answer.line(AppsLink.stopLine))
            c.closeInput()
            ports.log("apps link: stop asked")
        case .scheduleTerminate(let g, let s):
            ports.after(s) { [weak self] in self?.queue.async { self?.feed(.terminateDue(gen: g)) } }
        case .terminate(let g):
            guard childGen == g, let c = child else { return }
            ports.log("apps link: did not stop in time, ended")
            c.terminate()
            ports.after(AppsLink.killAfterTerminateSeconds) { [weak self] in
                self?.queue.async { if self?.childGen == g { c.kill() } }
            }
        case .schedule(let t, let s):
            ports.after(s) { [weak self] in self?.queue.async { self?.feed(.timer(t)) } }
        case .deleteRequestKey(let id):
            if !ports.vault(interactive).deleteRequestKey(tokenID: id) {
                ports.log("apps link: a revoked token's key could not be deleted")
            } else {
                ports.log("apps link: a revoked token's key deleted")
            }
        case .status(let s):
            ports.onStatus(s)
        }
    }

    /// The first waiting need gets its answer; a slow store gets `{}` at `needWaitSeconds`.
    private func pump() {
        guard inFlight == nil else { return }
        while let first = needs.first, first.gen != childGen { needs.removeFirst() }
        guard let n = needs.first else { return }
        seq += 1
        let my = seq
        inFlight = my
        let done: ([String: Any]) -> Void = { [weak self] a in self?.queue.async { self?.finish(my, a) } }
        switch n.line {
        case nil:
            finish(my, [:])
        case .needAccess(let stale)?:
            ports.after(AppsLink.needWaitSeconds) { done([:]) }
            ports.access(stale) { done(AppsLink.Answer.access($0)) }
        case .needAI?:
            ports.after(AppsLink.needWaitSeconds) { done([:]) }
            ports.ai { done(AppsLink.Answer.ai($0)) }
        case .needKeys?:
            let k = ports.vault(interactive).existingExecutorSecrets { (enc: $0.base64EncodedString(), seed: $1.base64EncodedString()) }
            finish(my, AppsLink.Answer.keys(k))
        case .needRequestKey(let id)?:
            finish(my, AppsLink.Answer.requestKey(ports.vault(interactive).requestKeyLookup(tokenID: id) { $0.base64EncodedString() }))
        case .needToken(let id)?:
            finish(my, AppsLink.Answer.token(ports.settings(), tokenID: id))
        case .needPlanSwitches?:
            finish(my, AppsLink.Answer.planSwitches(ports.settings()))
        case .needSecret(let name)?:
            let i = interactive
            finish(my, AppsLink.Answer.secret(name: name, settings: ports.settings(), read: { self.ports.secret($0, i) }))
        default:
            finish(my, [:])
        }
    }

    private func finish(_ my: Int, _ answer: [String: Any]) {
        guard inFlight == my else { return }       // late (the deadline answered already) or the process is gone
        inFlight = nil
        let n = needs.removeFirst()
        if n.gen == childGen, let c = child { c.write(AppsLink.Answer.line(answer)) }
        pump()
    }
}
