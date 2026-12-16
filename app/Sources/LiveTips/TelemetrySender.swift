import AppKit
import LiveTipsCore

/// 0.9.4 (owner, rules/usage.yaml > telemetry): sends the weekly batch when Help improve Pacenote is on.
/// Checked at launch and every 6 hours; a failed send is tried again at the next check. Nothing else is sent.
/// 0.19.0 (S4, D43): product analytics v2 (AnalyticsTracker) goes every hour; the weekly schema 1 batch keeps going next
/// to it for now (Bohdan 17.11), so the console's Telemetry page has no gap and S5 can check v2 against the old counts.
/// It stops after S5 (`sendsSchema1`). Show what is sent shows both.
@MainActor enum TelemetrySender {
    private static var timer: Timer?
    static let sendsSchema1 = true      // Bohdan 17.11: in parallel with v2 until S5 checks v2 against it

    static var statePath: String {
        let c = AppConfig.load(from: AppPaths.config)
        return ((c.effectiveAppRoot(appSupport: AppPaths.support.path) as NSString).appendingPathComponent("state") as NSString)
            .appendingPathComponent("telemetry.json")
    }
    static func load() -> Telemetry.State {
        FileManager.default.contents(atPath: statePath).flatMap { try? JSONDecoder().decode(Telemetry.State.self, from: $0) } ?? .init()
    }
    static func save(_ s: Telemetry.State) {
        try? FileManager.default.createDirectory(atPath: (statePath as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        if let d = try? JSONEncoder().encode(s) { try? d.write(to: URL(fileURLWithPath: statePath), options: .atomic) }
    }

    static func start() {
        // 0.10.1 (A6, D15): an update switched sharing on; say so once, with the way to turn it off
        var c = AppConfig.load(from: AppPaths.config)
        if c.shareUsageNote {
            c.shareUsageNote = false
            try? c.save(to: AppPaths.config)
            SettingsWindow.model.config.shareUsageNote = false
            DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
                MainActor.assumeIsolated { CallEngine.shared.notify(L("telemetry.nowOn"), settingsTab: "general") }
            }
        }
        tick()
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 6 * 3600, repeats: true) { _ in let span = ActionTrail.span(UITimerPolicy.tickName("telemetry")); defer { span.end() }; MainActor.assumeIsolated { tick() } }
    }

    /// The switch in Settings: turning it on starts from today (nothing older is ever sent) and makes the install id; off forgets both.
    static func setOn(_ on: Bool) {
        var s = load()
        if on { if s.since.isEmpty { s.since = Telemetry.day(Date()) } } else { s = .init() }
        save(s)
        if on { AnalyticsTracker.shared.switchedOn() } else { AnalyticsTracker.shared.switchedOff() }     // 0.19.0: the v2 queue goes too (unless D45 keeps it)
    }

    static func batch(from: String, to: String, state: Telemetry.State) -> [String: Any] {
        let c = AppConfig.load(from: AppPaths.config)
        let ctx = EditLog.context()
        return Telemetry.batch(usageDir: FeatureRegistry.usageDir, from: from, to: to, install: state.install,
                               appVersion: ctx["app_version"] as? String ?? "dev", rulesVersion: ctx["rules_version"] as? String ?? "",
                               uiLang: String(c.uiLanguage.prefix(8)), routes: ctx["route"] as? [String: String] ?? [:])
    }

    /// Writes the batch that would go next (or the last 7 days when nothing is due) and shows it in Finder.
    static func preview() {
        AnalyticsTracker.shared.action("show_what_is_sent", scr: "settings")      // 0.19.0 (S4), before the open events are sealed
        var b = AnalyticsTracker.shared.preview()       // 0.19.0: the v2 batches waiting, as they will go
        if sendsSchema1 {                               // and the weekly count, while it still goes
            let s = Telemetry.ensured(load(), now: Date())
            let to = Telemetry.day(Date().addingTimeInterval(-86400))
            let w = Telemetry.due(s, now: Date().addingTimeInterval(Double(Telemetry.everyDays) * 86400)) ?? (Telemetry.day(Date().addingTimeInterval(-7 * 86400)), to)
            b["weekly_counts"] = batch(from: w.from, to: w.to, state: s)
        }
        let url = FeatureRegistry.usageDir.appendingPathComponent("next-batch.json")
        try? FileManager.default.createDirectory(at: FeatureRegistry.usageDir, withIntermediateDirectories: true)
        if let d = try? JSONSerialization.data(withJSONObject: b, options: [.prettyPrinted, .sortedKeys]) { try? d.write(to: url, options: .atomic) }
        NSWorkspace.shared.activateFileViewerSelecting([url])
    }

    static func tick() {
        let c = AppConfig.load(from: AppPaths.config)
        guard c.shareUsage, c.usageLog else { return }
        var s0 = Telemetry.ensured(load(), now: Date())       // the install id, used by the v2 header
        if s0.since.isEmpty { s0.since = Telemetry.day(Date()) }
        save(s0)
        if Self.sendsSchema1 == false { return }          // 0.19.0: v2 only (AnalyticsTracker)
        var s = Telemetry.ensured(load(), now: Date())
        if s.since.isEmpty { s.since = Telemetry.day(Date()) }
        save(s)
        guard let w = Telemetry.due(s, now: Date()) else { return }
        let worker = BuildVariant.link(Telemetry.workerEndpoint)   // PB-23: nil in a variant without a Worker
        let b = batch(from: w.from, to: w.to, state: s)
        let n = (b["events"] as? [Any])?.count ?? 0
        guard let body = try? JSONSerialization.data(withJSONObject: b) else { return }
        // 0.18.0 (B3, contract 5): the Pacenote server first (no sign-in, the same batch), the Worker when it is down
        let server = Telemetry.serverURL(base: PacenoteAccount.shared.base)
        func post(_ url: URL) async -> Int {
            var req = URLRequest(url: url, timeoutInterval: 20)
            req.httpMethod = "POST"; req.httpBody = body
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.setValue("Pacenote", forHTTPHeaderField: "User-Agent")
            guard let (_, resp) = try? await URLSession.shared.data(for: req) else { return 0 }
            return (resp as? HTTPURLResponse)?.statusCode ?? 0
        }
        Task { @MainActor in
            var to = "server"
            switch Telemetry.next(serverStatus: await post(server)) {
            case .sent: break
            case .later: return
            case .tryWorker:
                guard let worker, Telemetry.sent(workerStatus: await post(worker)) else { return }
                to = "worker"
            }
            var s2 = load()
            s2.sentUntil = w.to; s2.sentAt = ISO8601DateFormatter().string(from: Date())
            save(s2)
            UsageLog.log("telemetry_sent", ["lines": n, "to": to])
        }
    }
}
