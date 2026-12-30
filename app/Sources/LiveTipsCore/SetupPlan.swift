import Foundation

/// 0.24.1 (F1, Bohdan 18.11): the base set Pacenote installs in one go, what each step needs first, and the one loader's
/// numbers (progress, MB, ETA). Pure, so CoreChecks can test it; the app runs setup.sh (SetupModel).
public enum SetupPlan {
    /// Everything a call needs, in install order. bge-m3 (localai) and voices are part of it (decision 11): without
    /// them tips get worse and nobody is named in the notes. Claude Code is not here (decision 10): it comes with a
    /// Claude account, like Codex with a ChatGPT account.
    public static let base = ["python", "core", "venv", "recorder", "tips", "whisper", "localai", "voices"]
    /// The part of the base set without which a call does not start (decision 9); localai and voices only degrade.
    public static let callBlocking = ["python", "core", "venv", "recorder", "whisper", "tips"]
    /// The command line tools installed when an account is connected, never from the components list.
    public static let accountTools = ["claude", "codex"]

    /// What a step needs installed before it (setup.sh): the venv needs Python, the packages need the venv, the model
    /// load needs the recorder packages. core and localai need nothing.
    public static func needs(_ step: String) -> [String] {
        switch step {
        case "venv": return ["python"]
        case "recorder", "tips", "voices": return ["venv"]
        case "whisper": return ["recorder"]
        default: return []
        }
    }

    /// The step this one waits for that failed (directly or through its own needs); nil when it can run.
    public static func blockedBy(_ step: String, failed: Set<String>) -> String? {
        for n in needs(step) {
            if failed.contains(n) { return n }
            if let b = blockedBy(n, failed: failed) { return b }
        }
        return nil
    }

    /// How much one step weighs in the loader (bytes it downloads, roughly; a few MB for the quick ones so they move).
    public static func weight(_ step: String) -> Double {
        switch step {
        case "python": return 25e6
        case "core": return 2e6
        case "venv": return 5e6
        case "recorder": return 260e6     // mlx, torch, numpy, scipy, numba
        case "tips": return 60e6          // onnxruntime, tokenizers, anthropic
        case "whisper": return 1_620e6
        case "localai": return 590e6
        case "voices": return 30e6
        case "claude": return 70e6
        case "codex": return 115e6
        default: return 5e6
        }
    }

    /// One "PROGRESS <done> <total> <B|pkg>" line from setup.sh: the step's fraction 0...1 and, for downloads, bytes.
    public struct Progress: Equatable {
        public let fraction: Double
        public let bytes: Int64?
        public let total: Int64?
        public init(fraction: Double, bytes: Int64?, total: Int64?) { self.fraction = fraction; self.bytes = bytes; self.total = total }
    }

    public static func parse(_ line: String) -> Progress? {
        let p = line.split(separator: " ")
        guard p.count == 4, p[0] == "PROGRESS", let d = Double(p[1]), let t = Double(p[2]), t > 0, d >= 0 else { return nil }
        let f = min(1, d / t)
        return p[3] == "B" ? Progress(fraction: f, bytes: Int64(d), total: Int64(t)) : Progress(fraction: f, bytes: nil, total: nil)
    }

    /// The whole run's fraction from each step's own: done steps count whole, the running one by its fraction.
    public static func overall(steps: [String], done: Set<String>, running: String?, fraction: Double) -> Double {
        let all = steps.reduce(0) { $0 + weight($1) }
        guard all > 0 else { return 0 }
        let d = steps.filter { done.contains($0) }.reduce(0) { $0 + weight($1) }
        let r = running.map { done.contains($0) ? 0 : weight($0) * min(1, max(0, fraction)) } ?? 0
        return min(1, (d + r) / all)
    }

    /// Seconds left at the speed so far (nil until 5 s and 2 % are in: an early guess jumps around).
    public static func eta(fraction: Double, elapsed: TimeInterval) -> TimeInterval? {
        guard elapsed >= 5, fraction >= 0.02, fraction < 1 else { return nil }
        return elapsed / fraction * (1 - fraction)
    }

    /// "about 3 min", "about 40 s", "less than a minute" in the app's words is the caller's; here whole minutes or seconds.
    public static func etaText(_ s: TimeInterval) -> String {
        s >= 90 ? "\(Int((s / 60).rounded())) min" : s >= 45 ? "1 min" : "\(max(5, Int((s / 5).rounded()) * 5)) s"
    }

    /// The error code a failed step's log gives (F7 telemetry, never text): python_unsupported, module_missing, ...
    public static func errorCode(step: String, log: [String]) -> String {
        let t = log.joined(separator: "\n").lowercased()
        if t.contains("checksum mismatch") { return "checksum" }
        if t.contains("could not download") || t.contains("download failed") || t.contains("could not resolve") || t.contains("timed out") { return "network" }
        if t.contains("no matching distribution") || t.contains("requires-python") || t.contains("unsupported") { return "python_unsupported" }
        if t.contains("no space left") { return "disk_full" }
        if t.contains("needs ") && t.contains("first") { return "blocked" }
        return step == "whisper" || step == "localai" ? "model_missing" : "install_failed"
    }
}

/// PB-131 (owner 26.11): after an app update Pacenote brings its own Python and packages in line with the app by itself,
/// in the background, never during a call or a transcription; yt-dlp is upgraded at most once a week. Pure, so
/// CoreChecks can test it; the app runs setup.sh (ComponentRefresher, SetupModel.refreshAfterUpdate).
public enum ComponentRefresh {
    /// The steps checked and, when out of date, installed again after an app update, in this order.
    /// PB-263 fix round 2: whisper last, only to measure the speech model's speed once (and fetch the lighter model this
    /// Mac wants); its check says OK with SpeechModel.measureMark, so a call never waits for it.
    public static let order = ["python", "venv", "recorder", "tips", "whisper"]
    public static let ytdlpEvery: TimeInterval = 7 * 86_400

    /// Due when this app version has not been refreshed yet (the stamp is written only after a refresh that worked).
    public static func due(app: String, refreshed: String?) -> Bool { !app.isEmpty && app != refreshed }

    /// Background work starts only when nothing needs Python: no call (also standby and loading the model), no
    /// transcription (running or waiting for a call to end), no install of the parts.
    public static func idle(callLive: Bool, transcribing: Bool, setupBusy: Bool) -> Bool { !callLive && !transcribing && !setupBusy }

    public enum Action: Equatable { case ok, update, skip }

    /// What one setup.sh `check` line means for the refresh: OK, out of date (installed, but not as the app wants it),
    /// or not installed at all (skip: a first install is Setup's, never a silent download in the background).
    public static func action(_ check: String) -> Action {
        if check.hasPrefix("OK") { return check.hasSuffix(SpeechModel.measureMark) ? .update : .ok }
        guard check.hasPrefix("MISSING") else { return .skip }
        let d = check.dropFirst("MISSING".count).trimmingCharacters(in: .whitespaces)
        if d.isEmpty || d.hasPrefix("Python ") || d.hasPrefix("not installed") || d.hasPrefix("not checked") { return .skip }
        return .update
    }

    public enum Outcome: Equatable {
        case done(updated: [String])
        case waiting(updated: [String])                 // a call or a transcription started: the rest waits
        case failed(String, updated: [String])          // the step that failed; the steps after it were not touched
        public var updated: [String] {
            switch self { case .done(let u), .waiting(let u), .failed(_, let u): return u }
        }
    }

    /// One refresh run: for each step in `order`, `canRun` (no call, no transcription) is asked before its check and
    /// again before its install; only an out-of-date step is installed; the first failure ends the run.
    /// Fix round 1: `installing` says which step is being installed (nil when the run ends, also on a failure or a
    /// wait); while it is set a call or a transcription does not start (startGate). Once the venv was rebuilt it is
    /// empty until recorder and tips are in it again, so from then on `canRun` is no longer asked: the packages follow.
    /// On the main actor, like every call start: between `canRun` and `installing(id)` nothing can start a call.
    @MainActor
    public static func run(canRun: () -> Bool, installing: (String?) -> Void = { _ in },
                           check: (String) async -> String, install: (String) async -> Bool) async -> Outcome {
        var updated: [String] = []
        defer { installing(nil) }
        for id in order {
            let mustFinish = updated.contains("venv")
            guard mustFinish || canRun() else { return .waiting(updated: updated) }
            guard action(await check(id)) == .update else { continue }
            guard mustFinish || canRun() else { return .waiting(updated: updated) }
            installing(id)
            guard await install(id) else { return .failed(id, updated: updated) }
            updated.append(id)
        }
        return .done(updated: updated)
    }

    /// Fix round 1: what a call or a transcription start does while the background update runs. A step being
    /// installed holds the start (pip half done or an empty venv would fail it); before and after, it starts.
    public enum Start: Equatable { case go, hold(String) }
    public static func startGate(installing: String?) -> Start {
        guard let id = installing else { return .go }
        return .hold(id)
    }

    /// Fix round 1: a failed refresh is tried again after this long (a menu bar app runs for weeks), not every tick.
    public static let retryAfter: TimeInterval = 3 * 3600
    public static func retryDue(failedAt: Date?, now: Date) -> Bool {
        guard let failedAt else { return true }
        return now.timeIntervalSince(failedAt) >= retryAfter || now < failedAt
    }

    /// Fix round 1: other jobs that run Pacenote's own Python or venv (a prep, the Notion mirror, memory, after-call
    /// jobs, call page tools) also hold the refresh. `commands` are the command lines of running processes (`ps`).
    /// The embedding server is left out: it keeps the Python it started with and sleeps after 10 minutes.
    /// PB-461: the long-running `services` are left out too: they live as long as the person is signed in, so they held
    /// the refresh for good; the refresh stops them at a safe point and starts them again (`withServicesStopped`).
    public static func pythonJobs(commands: [String], root: String) -> [String] {
        ownPython(commands: commands, root: root).filter { c in !c.contains("embed_server") && !serviceModules.contains { runsModule(c, $0) } }
    }

    /// PB-461: the long-running services on Pacenote's own Python the app can stop at a safe point (no upload in flight)
    /// and start again, by module. Only the SX3 worker for now: the Ask your Mac link (`livetips_m0.apps_link serve`) is
    /// long-running too, but its holder has no pause for the refresh yet, so it still holds it (never a swap under it).
    public static let serviceModules = ["livetips_m0.sx3.worker"]

    /// PB-461: the modules of `serviceModules` running now on Pacenote's own Python (the refresh runs only when none is).
    public static func services(commands: [String], root: String) -> [String] {
        let own = ownPython(commands: commands, root: root)
        return serviceModules.filter { m in own.contains { runsModule($0, m) } }
    }

    private static func ownPython(commands: [String], root: String) -> [String] {
        guard !root.isEmpty else { return [] }
        let r = root.hasSuffix("/") ? String(root.dropLast()) : root
        let dirs = [r + "/python/", r + "/.venv/"]
        return commands.filter { c in dirs.contains { c.contains($0) } }
    }

    /// `python ... -m <module>` as its own argument (an inline script that imports the module is not the service).
    static func runsModule(_ command: String, _ module: String) -> Bool {
        let t = command.split(separator: " ")
        return zip(t, t.dropFirst()).contains { $0 == "-m" && $1 == module }
    }

    /// PB-461: the name of a job for a log line: its module (`-m`), `python -c`, or its script's file name. Never an
    /// argument after it (a call file or a title can be one).
    public static func jobName(_ command: String, root: String) -> String {
        let r = root.hasSuffix("/") ? String(root.dropLast()) : root
        let c = r.isEmpty ? command : command.replacingOccurrences(of: r + "/", with: "")
        // only the interpreter's own options count: a `-m` after the script is the script's argument
        let t = Array(c.split(separator: " ").map(String.init).dropFirst())
        let shaped = { (m: String) in !m.isEmpty && m.unicodeScalars.allSatisfy { $0.isASCII && (CharacterSet.alphanumerics.contains($0) || $0 == "." || $0 == "_") } }
        for (i, a) in t.enumerated() {
            if a == "-m" { return i + 1 < t.count && shaped(t[i + 1]) ? t[i + 1] : "python -m" }
            if a == "-c" { return "python -c" }
            if !a.hasPrefix("-") { return (a as NSString).lastPathComponent }
        }
        return "python"
    }

    /// PB-461: one long-running service, as the refresh sees it. `busy`: an op in flight (an upload, a move) or a start
    /// running, so not a safe point. `hold` stops it and keeps it from starting (also lazily, by an op) until `release`;
    /// `release(true)` starts it again because it ran before the hold.
    public struct Service {
        public var name: String
        public var running: () -> Bool
        public var busy: () -> Bool
        public var hold: () -> Void
        public var release: (Bool) -> Void
        public init(name: String, running: @escaping () -> Bool, busy: @escaping () -> Bool, hold: @escaping () -> Void,
                    release: @escaping (Bool) -> Void) {
            self.name = name; self.running = running; self.busy = busy; self.hold = hold; self.release = release
        }
    }

    public enum Stopped: Equatable {
        /// The refresh ran with every service stopped (its outcome).
        case ran(Outcome)
        /// A service had an op in flight: nothing was stopped, the next tick tries again.
        case busy(String)
        /// A service did not end after its stop: no refresh (never a swap under a running process).
        case stillRunning(String)
    }

    /// PB-461: the refresh with the long-running services stopped. On the main actor: the safe point check and the hold
    /// are one step, so nothing starts an upload between them. Every service is released at the end (done, failed,
    /// waiting, or no refresh at all), and the ones that ran are started again. `gone` waits until its process ended.
    @MainActor
    public static func withServicesStopped(_ list: [Service], gone: (Service) async -> Bool,
                                           refresh: () async -> Outcome) async -> Stopped {
        if let b = list.first(where: { $0.busy() }) { return .busy(b.name) }
        let ran = list.map { $0.running() }
        for s in list { s.hold() }
        defer { for (s, r) in zip(list, ran) { s.release(r) } }
        for (s, r) in zip(list, ran) where r {
            guard await gone(s) else { return .stillRunning(s.name) }
        }
        return .ran(await refresh())
    }

    /// PB-461: a refresh that is due and has waited this long writes one log line with what holds it.
    public static let holdLogAfter: TimeInterval = 86_400
    public static func holdLogDue(waitingSince: Date?, logged: Bool, now: Date) -> Bool {
        guard let waitingSince, !logged else { return false }
        return now.timeIntervalSince(waitingSince) >= holdLogAfter
    }

    /// yt-dlp: at most once a week (the last attempt counts, so a Mac without internet does not retry every launch;
    /// fix round 1: an attempt Setup was too busy for, or a call stopped, is not counted).
    /// PB-263 fix round 2: the speech model's speed measure (setup.sh install:whisper, only when its check carries
    /// SpeechModel.measureMark) is looked at after every call (a call may have measured this Mac slower) and else once
    /// a day. It never holds a call: a call that starts stops it (yieldsToCall), and it runs again later.
    public static let speechEvery: TimeInterval = 86_400
    public static func speechDue(afterCall: Bool, last: Date?, now: Date) -> Bool {
        guard !afterCall, let last else { return true }
        return now.timeIntervalSince(last) >= speechEvery || now < last
    }
    public static func yieldsToCall(_ step: String?) -> Bool { step == "whisper" }

    public static func ytdlpDue(last: Date?, now: Date) -> Bool {
        guard let last else { return true }
        return now.timeIntervalSince(last) >= ytdlpEvery || now < last
    }
}

/// PB-187: the app folder holds the installed parts (Python, venv, packages). When the work folder (or the app folder
/// override) changes, the effective app folder changes with it and the parts must follow; a move that was dropped
/// (its parent folder did not exist yet, or the app quit before it ran) left them behind and the next launch started
/// the whole install again. Pure, so CoreChecks can test it; the app moves the files (AppFolderMover).
public enum AppFolderRecovery {
    /// How much of the Python environment a folder holds: Pacenote's own Python and the venv (the large part).
    public static func parts(_ root: String, exists: (String) -> Bool) -> Int {
        (exists(root + "/python/bin/python3") ? 1 : 0) + (exists(root + "/.venv/bin/python") || exists(root + "/.venv/pyvenv.cfg") ? 1 : 0)
    }

    /// The folder whose installed parts the effective app folder lost: the first candidate (the default folder, the
    /// folder of an earlier setting) that holds more of them. Nil when the effective folder is as complete as any.
    public static func stranded(effective: String, candidates: [String], exists: (String) -> Bool) -> String? {
        let eff = (effective as NSString).standardizingPath
        let have = parts(eff, exists: exists)
        for c in candidates {
            let s = (c as NSString).standardizingPath
            if s != eff && parts(s, exists: exists) > have { return s }
        }
        return nil
    }

    /// A move waits until its target can be made: with a work folder the work folder must exist (the app folder
    /// inside it, "Tools/LiveTips", is created by the move); with an app folder override its parent must exist, so
    /// typing a path never creates folders. A clean user has no "Tools" folder, which dropped the move for good.
    public static func moveReady(to: String, workRoot: String, appRoot: String, exists: (String) -> Bool) -> Bool {
        if appRoot.isEmpty && !workRoot.isEmpty { return exists((workRoot as NSString).expandingTildeInPath) }
        return exists((to as NSString).deletingLastPathComponent)
    }
}

/// PB-187: an install that was cut short (the app quit during a download) is noticed at the next launch. The marker
/// file `install.pending` lists the steps a run set out to install; it is written when the run starts and removed
/// when it ends. A marker found at launch means the run did not end; the steps that are still missing are the ones
/// the next Install continues with (the finished ones are never installed again). Pure, so CoreChecks can test it.
public enum InstallResume {
    public static let markerName = "install.pending"

    public static func marker(for steps: [String]) -> String { steps.filter { SetupPlan.base.contains($0) }.joined(separator: ",") }

    /// The steps to continue with: named by the marker and still missing, in install order. Empty without a marker.
    public static func remaining(marker: String?, missing: [String]) -> [String] {
        guard let marker else { return [] }
        let named = Set(marker.split(whereSeparator: { $0 == "," || $0 == "\n" }).map { String($0).trimmingCharacters(in: .whitespaces) })
        return SetupPlan.base.filter { named.contains($0) && missing.contains($0) }
    }

    /// Scratch folders of an install (`.install-<id>`) that a killed app left behind.
    public static func isScratch(_ name: String) -> Bool { name.hasPrefix(".install-") && name.count > ".install-".count }
}

/// PB-187: what one `setup.sh check` printed: "WHY <step>: <what was looked at>" lines and the verdict (the last other
/// line, "OK ..." or "MISSING ..."). The verdict is what the row shows; the reason goes to logs/setup.log.
public struct CheckReading: Equatable {
    public var verdict = ""
    public var why: String?
    public init() {}
    public mutating func feed(_ line: String) {
        if line.hasPrefix("WHY ") { why = String(line.dropFirst(4)) } else { verdict = line }
    }
    /// One line for setup.log: "check python: <reason> -> <verdict>".
    public func logLine(step: String) -> String {
        let reason = why.map { $0.hasPrefix(step + ": ") ? String($0.dropFirst(step.count + 2)) : $0 } ?? "no reason given"
        return "check \(step): \(reason) -> \(verdict.isEmpty ? "no answer" : verdict)"
    }
}

/// 0.24.1 (F1): signing in to an account's command line tool from the app, without Terminal. The tool runs as a child
/// process; the browser opens for the sign-in; if the tool asks for a code, the app shows a field and writes it to
/// the tool's input.
public enum CLILogin {
    public static func arguments(_ kind: String) -> [String] {
        switch kind {
        case "claude": return ["auth", "login"]
        case "codex": return ["-c", "forced_login_method=\"chatgpt\"", "login"]
        default: return []
        }
    }

    public enum Event: Equatable { case url(String), askCode, done, failed(String) }

    /// What one line of the tool's output means for the app.
    public static func event(_ line: String) -> Event? {
        let l = line.trimmingCharacters(in: .whitespaces)
        if let r = l.range(of: #"https://[^\s"'<>]+"#, options: .regularExpression) { return .url(String(l[r])) }
        let low = l.lowercased()
        if (low.contains("paste") || low.contains("enter")) && low.contains("code") { return .askCode }
        if low.contains("successfully logged in") || low.contains("login successful") || low.contains("logged in as") || low.contains("signed in") { return .done }
        if low.hasPrefix("error") || low.contains("login failed") { return .failed(String(l.prefix(200))) }
        return nil
    }
}

/// 0.24.1 (F2, decision 5): an onboarding that was not finished comes back at the next launch, at the step it was left
/// on (the first outside user restarted the app on the permissions step and never saw it again). People who closed
/// it with "Set up later" before 0.24.1 and have everything installed are not asked again.
public enum OnboardingResume {
    public static func shouldShow(done: Bool, legacyShown: Bool, baseLikelyReady: Bool) -> Bool {
        if done { return false }
        return !legacyShown || !baseLikelyReady
    }

    /// The step to open on: the saved one (clamped), else the first.
    public static func step(saved: Int?, count: Int) -> Int {
        guard let s = saved, count > 0 else { return 0 }
        return min(max(0, s), count - 1)
    }
}

/// 0.24.1 (F6, decision 9): whether a call can start, one answer for every start point (Home, the call page, the menu
/// bar, the hot key, Up next). Without the base a call is not started: there would be no transcript, no tips, no
/// notes. Without any AI a call is recording and transcript only. bge-m3 and voices only degrade the call.
public enum CallReadiness {
    public enum Verdict: Equatable {
        case ready
        case transcriptOnly(String)     // "no_ai" or "account_tool"
        case blocked([String])          // the missing steps that block, in install order
    }

    public static let accountRoutes: Set<String> = ["code", "codex"]

    /// `missing`: the base steps not in place; `connected`: the AIs that can run now; `routes`: the AI of each job.
    public static func check(missing: [String], connected: Set<String>, routes: [String]) -> Verdict {
        let block = SetupPlan.callBlocking.filter { missing.contains($0) }
        // PB-190: only the tips modules missing (a venv without jsonschema): record and transcribe, no tips engine.
        // The speech model is never part of this: it is not fetched at call start, so its absence blocks.
        if block == ["tips"] { return .transcriptOnly("tips_missing") }
        if !block.isEmpty { return .blocked(block) }
        if connected.isEmpty {
            return .transcriptOnly(routes.contains { accountRoutes.contains($0) } ? "account_tool" : "no_ai")
        }
        return .ready
    }

    /// What is missing but does not block (offered, never in the way).
    public static func degraded(missing: [String]) -> [String] { ["localai", "voices"].filter { missing.contains($0) } }

    /// The telemetry reason of a refused or reduced start (call_blocked.reason), nil when ready.
    public static func reason(_ v: Verdict) -> String? {
        switch v {
        case .ready: return nil
        case .blocked: return "base_missing"
        case .transcriptOnly(let r): return r
        }
    }
}

/// 0.24.1 (F6): the base set by its files, fast and without running anything (setup.sh `check` runs Python and takes
/// seconds; a start button cannot wait for it). `exists` and `list` are the file system, so CoreChecks can test it.
public enum BaseFiles {
    public static let whisperRepo = "mlx-community/whisper-large-v3-turbo"

    public static func missing(appRoot r: String, home: String, exists: (String) -> Bool, list: (String) -> [String]) -> [String] {
        func p(_ s: String) -> String { (r as NSString).appendingPathComponent(s) }
        let lib = p(".venv/lib")
        let site = list(lib).sorted().first { $0.hasPrefix("python3") }.map { lib + "/" + $0 + "/site-packages" }
        func pkg(_ names: String...) -> Bool { guard let s = site else { return false }; return names.allSatisfy { exists(s + "/" + $0) } }
        let hub = home + "/.cache/huggingface/hub/models--" + whisperRepo.replacingOccurrences(of: "/", with: "--") + "/snapshots"
        var out: [String] = []
        if !(exists(p("python/bin/python3")) || exists(p("python.fallback")) || exists(p(".venv/bin/python"))) { out.append("python") }
        if !exists(p("src/transcriber.py")) { out.append("core") }
        if !exists(p(".venv/bin/python")) { out.append("venv") }
        if !pkg("mlx_whisper", "numpy") { out.append("recorder") }
        if !pkg("anthropic", "yaml", "jsonschema", "onnxruntime", "tokenizers") { out.append("tips") }
        // PB-190: a snapshot folder without weights (a download that stopped) is not a model: setup.sh check:whisper asks
        // for *.safetensors or *.npz too. Without it the recorder would fetch the model at call start.
        let hasWeights = list(hub).contains { snap in list(hub + "/" + snap).contains { $0.hasSuffix(".safetensors") || $0.hasSuffix(".npz") } }
        if !hasWeights { out.append("whisper") }
        if !exists(p("models/bge-m3-int8/model_quantized.onnx")) { out.append("localai") }
        if !(pkg("sherpa_onnx") && exists(p("models/wespeaker_en_voxceleb_resnet34_LM.onnx"))) { out.append("voices") }
        return out
    }
}

/// 0.24.1 (F6): why a call has no transcript lines, kept next to the transcript (<file>.norec.json) for the call page.
public enum NothingRecorded {
    /// model_loading: ended while the speech model was loading; not_started: the recorder never started recording;
    /// silence: it recorded but heard no speech.
    public static func reason(sawLoading: Bool, sawRecording: Bool) -> String {
        sawRecording ? "silence" : sawLoading ? "model_loading" : "not_started"
    }
    public static func path(transcript: String) -> String { transcript + ".norec.json" }
}
