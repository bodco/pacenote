import Foundation
import LiveTipsCore

/// PB-131 (owner 26.11): keeps Pacenote's own Python and packages in line with the app, by itself and in the background.
/// After an app update (another version or build than the last refresh) it runs SetupModel.refreshAfterUpdate once the
/// Mac is idle (ComponentRefresh.idle: no call, no transcription, no install, no other job on Pacenote's Python); a call
/// or a transcription defers it to the next try (a minute after launch, when a call ends, every 10 minutes). A failure
/// is tried again after ComponentRefresh.retryAfter (3 hours). While a step installs, a call or a transcription that
/// starts waits for it (startGate: `installing`). When the link downloader is installed, yt-dlp is upgraded at most once
/// a week, under the same rule.
@MainActor
final class ComponentRefresher {
    static let shared = ComponentRefresher()
    static let refreshedKey = "componentsRefreshedForApp"
    static let ytdlpKey = "ytdlpUpgradeTriedAt"

    private var timer: Timer?
    private var working = false
    private var failedAt: Date?
    /// The step being installed by the background update (nil when none). Calls and transcriptions wait while it is set.
    private(set) var installing: String?
    /// A call was refused during the update: the run stops at the next safe point instead of starting another step.
    private var callWanted = false
    static let speechKey = "speechModelMeasureCheckedAt"
    /// PB-263 fix round 2: a call ended (or stopped a measure): the speech model check runs at the next idle tick.
    private var speechAfterCall = false

    var appVersion: String { AppLog.appVersion + " (" + AppLog.build + ")" }

    /// No call (also standby and loading the model), no transcription (running or waiting for a call to end), no other
    /// job running Pacenote's own Python or venv, and no call refused during this run.
    var quiet: Bool {
        let t = TranscribeModel.shared
        return ComponentRefresh.idle(callLive: t.duringCall, transcribing: t.phase == .running || t.phase == .waiting, setupBusy: false)
            && !callWanted && pythonJobs.isEmpty
    }
    /// Quiet and no install or check of the parts running: the gate to start (inside a run its own busy flag is set,
    /// so the run itself asks only `quiet`).
    var idle: Bool { quiet && !SetupWindow.model.holdsAppFolder }

    /// Running processes started from <appRoot>/python or <appRoot>/.venv (prep, Notion mirror, memory, after-call jobs).
    var pythonJobs: [String] {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/ps")
        p.arguments = ["-axww", "-o", "command="]
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return [] }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        let lines = String(decoding: data, as: UTF8.self).components(separatedBy: "\n")
        return ComponentRefresh.pythonJobs(commands: lines, root: SetupWindow.model.appRoot)
    }

    /// Asked by every call and transcription start: nil = go, else the line to show (the update finishes its step first).
    func holdStart() -> String? {
        // PB-263 fix round 2: the speech model's speed measure never holds a call (it would also hold a second model in
        // memory next to the call's): it is stopped and runs again after a call or the next day
        if ComponentRefresh.yieldsToCall(installing) {
            SetupWindow.model.cancelProcess("whisper")
            AppLog.app("speech model speed: stopped for a call or a transcription, measured again later")
            speechAfterCall = true
            return nil
        }
        guard case .hold(let id) = ComponentRefresh.startGate(installing: installing) else { return nil }
        callWanted = true
        AppLog.app("call or transcription held: the background update installs \(id)")
        return L("refresh.hold")
    }

    func start() {
        guard timer == nil else { return }
        timer = Timer.scheduledTimer(withTimeInterval: 600, repeats: true) { _ in let span = ActionTrail.span(UITimerPolicy.tickName("components")); defer { span.end() }; MainActor.assumeIsolated { ComponentRefresher.shared.tick() } }
        NotificationCenter.default.addObserver(forName: CallEngine.callEnded, object: nil, queue: .main) { _ in
            // PB-262: callEnded can come during the next call (a tail finished); that call's end ticks again
            DispatchQueue.main.asyncAfter(deadline: .now() + 30) { MainActor.assumeIsolated {
                ComponentRefresher.shared.speechAfterCall = true      // PB-263: this call may have measured the Mac slower
                if !CallEngine.shared.isRunning { ComponentRefresher.shared.tick() }
            } }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 60) { MainActor.assumeIsolated { ComponentRefresher.shared.tick() } }
    }

    func tick() {
        guard !working else { return }
        callWanted = false
        let d = UserDefaults.standard
        let due = ComponentRefresh.retryDue(failedAt: failedAt, now: Date()) && ComponentRefresh.due(app: appVersion, refreshed: d.string(forKey: Self.refreshedKey))
        guard idle else {
            if due, let job = pythonJobs.first { AppLog.app("update after app update: waits for a Python job: " + String(job.suffix(160))) }
            return
        }
        if due {
            working = true
            let app = appVersion
            Task { @MainActor in
                let r = await SetupWindow.model.refreshAfterUpdate(canRun: { ComponentRefresher.shared.quiet },
                                                                   installing: { ComponentRefresher.shared.installing = $0 })
                switch r {
                case .done: d.set(app, forKey: Self.refreshedKey); self.failedAt = nil
                case .failed: self.failedAt = Date()
                case .waiting: break
                }
                self.installing = nil
                self.working = false
            }
        } else if ComponentRefresh.speechDue(afterCall: speechAfterCall, last: d.object(forKey: Self.speechKey) as? Date, now: Date()) {
            working = true
            speechAfterCall = false
            Task { @MainActor in
                if await self.measureSpeech() { d.set(Date(), forKey: Self.speechKey) }
                self.installing = nil
                self.working = false
            }
        } else if ComponentRefresh.ytdlpDue(last: d.object(forKey: Self.ytdlpKey) as? Date, now: Date()) {
            working = true
            Task { @MainActor in
                if await self.upgradeYtdlp() { d.set(Date(), forKey: Self.ytdlpKey) }
                self.working = false
            }
        }
    }

    /// PB-263 fix round 2: when setup.sh check:whisper says the speed is to measure (never measured, or this Mac now
    /// wants the lighter model and it is not here), install:whisper measures it and fetches that model, in the
    /// background. Returns whether the day counts (false when a call or Setup got in the way: tried at the next tick).
    private func measureSpeech() async -> Bool {
        let setup = SetupWindow.model
        var out = ""
        _ = await setup.run("check", "whisper") { out = $0 }
        guard out.hasPrefix("OK"), ComponentRefresh.action(out) == .update else { return true }
        guard quiet else { return false }
        AppLog.header("setup.log", "speech model speed")
        installing = "whisper"
        let rc = await setup.installAddOn("whisper") { AppLog.setup("  " + $0) }
        installing = nil
        guard rc != -1 else { return false }
        AppLog.app("speech model speed: \(rc == 0 ? "measured" : "not measured (rc \(rc))")")
        return true             // a real attempt counts the day (offline: not every 10 minutes); a call end tries again
    }

    /// yt-dlp follows the sites it downloads from; an old one stops working with them. Only when it is installed.
    /// Returns whether the week counts: true after a real attempt (also a failed one, so an offline Mac does not retry
    /// every 10 minutes) or when the link downloader is not installed; false when a call or Setup got in the way.
    private func upgradeYtdlp() async -> Bool {
        let setup = SetupWindow.model
        var out = ""
        _ = await setup.run("check", "linkdl") { out = $0 }
        guard out.hasPrefix("OK") else { return true }
        guard quiet else { return false }
        AppLog.header("setup.log", "weekly yt-dlp upgrade")
        let rc = await setup.installAddOn("linkdl") { AppLog.setup("  " + $0) }
        guard rc != -1 else { return false }                      // Setup was busy: nothing ran, try again later
        var after = ""
        _ = await setup.run("check", "linkdl") { after = $0 }
        AppLog.setup("< linkdl rc=\(rc) check: \(after)")
        AppLog.app("weekly yt-dlp upgrade: \(rc == 0 ? "ok" : "failed"), \(after)")
        return true
    }
}
