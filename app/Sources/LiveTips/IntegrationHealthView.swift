import AppKit
import LiveTipsCore
import SwiftUI

// PB-13 (owner 25.11): the integrations status icon on Home's top bar. It shows only when Notion or HubSpot has a
// problem for this user (an expired connection, a rate limit, an outage). Hover or click opens the list, each row
// with the one action that helps. The problems come from IntegrationIssues (LiveTipsCore/IntegrationHealth.swift).

@MainActor
final class IntegrationHealthModel: ObservableObject {
    static let shared = IntegrationHealthModel()
    @Published private(set) var issues: [IntegrationIssue] = []

    private init() {
        IntegrationIssues.shared.onChange = { DispatchQueue.main.async { MainActor.assumeIsolated { IntegrationHealthModel.shared.refresh() } } }
        refresh()
    }

    /// Also called every minute (Home's timer), so a rate limit or an outage fades without a new answer. A service that
    /// is no longer connected (Disconnect, the key removed) loses its row: no good answer would ever clear it.
    func refresh() {
        if !NotionAuth.connected { IntegrationIssues.shared.clear(.notion) }
        if !CRMService.shared.connected { IntegrationIssues.shared.clear(.hubspot) }
        let now = IntegrationIssues.shared.active()
        if now != issues { issues = now }
    }

    static func text(_ i: IntegrationIssue) -> String {
        L("inthealth." + i.problem.rawValue, ["service": i.service.title])
    }

    static func fixTitle(_ p: IntegrationProblem) -> String {
        switch p.fix {
        case .reconnect: return L("inthealth.fix.reconnect")
        case .checkAgain: return L("inthealth.fix.check")
        case .statusPage: return L("inthealth.fix.status")
        }
    }

    func fix(_ i: IntegrationIssue) {
        switch i.problem.fix {
        case .reconnect:
            SettingsWindow.show(tab: i.service.rawValue)
        case .statusPage:
            NSWorkspace.shared.open(i.service.statusPage)
        case .checkAgain:
            // the Keychain read runs off the main thread (0.8.7.1); the answer clears or keeps the problem
            if i.service == .hubspot {
                Task.detached(priority: .userInitiated) {
                    let store = SecretStore(service: Bundle.main.bundleIdentifier ?? "io.github.example.livetips")
                    guard let k = store.get(.hubspotKey) else { return }
                    _ = try? await HubSpotConnector(transport: URLSessionTransport(key: k)).testConnection()
                }
                return
            }
            Task.detached(priority: .userInitiated) {
                guard let t = NotionAuth.token() else { return }
                _ = try? await NotionAPI.call(t, "GET", "/users/me")
            }
        }
    }
}

struct IntegrationHealthIcon: View {
    @ObservedObject private var m = IntegrationHealthModel.shared
    @State private var open = false
    @State private var hoverTask: DispatchWorkItem?

    var body: some View {
        if !m.issues.isEmpty {
            let title = L("inthealth.title", ["n": "\(m.issues.count)"])
            Button { open.toggle() } label: {
                Image(systemName: "exclamationmark.triangle.fill")
                    .font(PN.sys(14, .semibold))
                    .foregroundStyle(m.issues.contains { $0.problem == .token } ? PN.C.rec : PN.C.pendingFill)
                    .frame(width: 26, height: 26).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help(title)
            .accessibilityLabel(title)
            .onHover { inside in
                hoverTask?.cancel()
                if inside {
                    let t = DispatchWorkItem { open = true }
                    hoverTask = t
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.35, execute: t)
                }
            }
            .popover(isPresented: $open, arrowEdge: .bottom) { IntegrationHealthList(m: m).frame(width: 340) }
        }
    }
}

struct IntegrationHealthList: View {
    @ObservedObject var m: IntegrationHealthModel
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(L("inthealth.head")).pnSection().foregroundStyle(PN.C.text)
            if m.issues.isEmpty { Text(L("inthealth.none")).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
            ForEach(m.issues, id: \.service.rawValue) { i in
                VStack(alignment: .leading, spacing: 4) {
                    Text(i.service.title).font(PN.Font.body.weight(.semibold)).foregroundStyle(PN.C.text)
                    Text(IntegrationHealthModel.text(i)).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                        .fixedSize(horizontal: false, vertical: true)
                    Button(IntegrationHealthModel.fixTitle(i.problem)) { m.fix(i) }.buttonStyle(.link).font(PN.Font.caption)
                }
            }
        }
        .padding(14)
    }
}

// MARK: - Staff: the Platform health badge on the Console tab

/// PB-13: polls the server's health summary every 15 min for staff. No answer, an older server or a person who is
/// not staff: no badge.
@MainActor
final class PlatformHealthModel: ObservableObject {
    static let shared = PlatformHealthModel()
    @Published private(set) var badge: PlatformHealth.Level?
    private var lastPoll = Date.distantPast
    private var polling = false

    func poll(force: Bool = false) {
        guard PacenoteAccount.shared.signedIn, PacenoteAccount.shared.me?.staff == true else { badge = nil; return }
        guard !polling, force || Date().timeIntervalSince(lastPoll) >= PlatformHealth.pollSeconds else { return }
        polling = true; lastPoll = Date()
        Task {
            defer { polling = false }
            let s: PlatformHealth.Summary? = await {
                guard let (d, c) = try? await PacenoteAccount.shared.api("GET", PlatformHealth.summaryPath) else { return nil }
                return PlatformHealth.parse(d, status: c)
            }()
            badge = s?.badge
        }
    }
}

/// A dot after the Console tab's title: orange for Warning, red for Alarm.
struct PlatformHealthBadge: View {
    @ObservedObject private var m = PlatformHealthModel.shared
    /// Polled by Home (on appear and its 60 s timer, PlatformHealthModel.poll keeps to every 15 min).
    var body: some View {
        if let l = m.badge {
            Circle().fill(l == .alarm ? PN.C.rec : PN.C.pendingFill).frame(width: 8, height: 8)
                .help(L(l == .alarm ? "console.health.alarm" : "console.health.warning"))
                .accessibilityLabel(L(l == .alarm ? "console.health.alarm" : "console.health.warning"))
        }
    }
}
