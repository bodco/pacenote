import Foundation
import LiveTipsCore

/// PB-131 (owner 26.11): keeps Pacenote's own Python and packages in line with the app, by itself and in the background.
/// After an app update (another version or build than the last refresh) it runs SetupModel.refreshAfterUpdate once the
/// Mac is idle (ComponentRefresh.idle: no call, no transcription, no install); a call or a transcription defers it to the
/// next try (a minute after launch, when a call ends, every 10 minutes). A failure is tried again at the next launch.
/// When the link downloader is installed, yt-dlp is upgraded at most once a week, under the same rule.
@MainActor
final class ComponentRefresher {
    static let shared = ComponentRefresher()
    static let refreshedKey = "componentsRefreshedForApp"
    static let ytdlpKey = "ytdlpUpgradeTriedAt"

    private var timer: Timer?
    private var working = false
    private var failedThisLaunch = false

    var appVersion: String { AppLog.appVersion + " (" + AppLog.build + ")" }

    /// No call (also standby and loading the model) and no transcription (running or waiting for a call to end).
    var quiet: Bool {
        let t = TranscribeModel.shared
        return ComponentRefresh.idle(callLive: t.duringCall, transcribing: t.phase == .running || t.phase == .waiting, setupBusy: false)
    }
    /// Quiet and no install or check of the parts running: the gate to start (inside a run its own busy flag is set,
    /// so the run itself asks only `quiet`).
    var idle: Bool { quiet && !SetupWindow.model.holdsAppFolder }

    func start() {
        guard timer == nil else { return }
        timer = Timer.scheduledTimer(withTimeInterval: 600, repeats: true) { _ in MainActor.assumeIsolated { ComponentRefresher.shared.tick() } }
        NotificationCenter.default.addObserver(forName: CallEngine.callEnded, object: nil, queue: .main) { _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 30) { MainActor.assumeIsolated { ComponentRefresher.shared.tick() } }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 60) { MainActor.assumeIsolated { ComponentRefresher.shared.tick() } }
    }

    func tick() {
        guard !working, idle else { return }
        let d = UserDefaults.standard
        if !failedThisLaunch, ComponentRefresh.due(app: appVersion, refreshed: d.string(forKey: Self.refreshedKey)) {
            working = true
            let app = appVersion
            Task { @MainActor in
                let r = await SetupWindow.model.refreshAfterUpdate { ComponentRefresher.shared.quiet }
                switch r {
                case .done: d.set(app, forKey: Self.refreshedKey)
                case .failed: self.failedThisLaunch = true
                case .waiting: break
                }
                self.working = false
            }
        } else if ComponentRefresh.ytdlpDue(last: d.object(forKey: Self.ytdlpKey) as? Date, now: Date()) {
            working = true
            d.set(Date(), forKey: Self.ytdlpKey)
            Task { @MainActor in
                await self.upgradeYtdlp()
                self.working = false
            }
        }
    }

    /// yt-dlp follows the sites it downloads from; an old one stops working with them. Only when it is installed.
    private func upgradeYtdlp() async {
        let setup = SetupWindow.model
        var out = ""
        _ = await setup.run("check", "linkdl") { out = $0 }
        guard out.hasPrefix("OK"), quiet else { return }
        AppLog.header("setup.log", "weekly yt-dlp upgrade")
        let rc = await setup.installAddOn("linkdl") { AppLog.setup("  " + $0) }
        var after = ""
        _ = await setup.run("check", "linkdl") { after = $0 }
        AppLog.setup("< linkdl rc=\(rc) check: \(after)")
        AppLog.app("weekly yt-dlp upgrade: \(rc == 0 ? "ok" : "failed"), \(after)")
    }
}
