import AppKit
import SwiftUI
import LiveTipsCore

/// PB-162 T16 (docs/specs/PB-162-ai-routes-v1.md 8.2, 11.2): Settings > Account > Apps. The logic (defaults, the plan route
/// rule, the token settings, the 24 h list) is `AppsSettings` in LiveTipsCore and is checked in CoreChecks; this file is the
/// screen and its real parts (the server calls, the file, the Python entry that clears holds). No token string, key or
/// secret is stored here: the string of a new token lives in `@State` until the person closes the sheet.

/// The person's settings on this Mac, in `state/apps-settings.json` next to the engine's other state. The link of T15 and
/// its supervisor read this same object.
@MainActor
final class AppsSettingsStore: ObservableObject {
    static let shared = AppsSettingsStore()
    @Published private(set) var state: AppsSettings.State

    static var stateDir: String { (AIRoute.statePath as NSString).deletingLastPathComponent }
    private static var path: String { (stateDir as NSString).appendingPathComponent(AppsSettings.fileName) }

    private init() { state = AppsSettings.decode(FileManager.default.contents(atPath: Self.path)) }

    func reload() { state = AppsSettings.decode(FileManager.default.contents(atPath: Self.path)) }

    func update(_ change: (inout AppsSettings.State) -> Void) {
        var s = state
        change(&s)
        guard s != state else { return }
        state = s
        let url = URL(fileURLWithPath: Self.path)
        try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? AppsSettings.encode(s).write(to: url, options: .atomic)
    }

    /// The release values of `apps_plan_accounts` from rules/apps.yaml, where the engine reads them (two folders above the
    /// engine folder). Missing means off, as the engine reads it.
    static func releaseValues() -> [String: Bool] {
        let dir = AppConfigStore.shared.config.engine.sidecarDir
        guard !dir.isEmpty else { return AppsRoutes.releaseValues(yaml: "") }
        let url = URL(fileURLWithPath: dir).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("rules/apps.yaml")
        return AppsRoutes.releaseValues(yaml: (try? String(contentsOf: url, encoding: .utf8)) ?? "")
    }
}

/// One token as `GET /v1/ai/tokens` lists it (never a hash, a secret or a key).
struct AppsTokenItem: Identifiable, Equatable {
    let id, name, executorID: String
    let createdAt, lastUsedAt: Date?

    static func parse(_ data: Data) -> [AppsTokenItem]? {
        guard let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any], let items = o["items"] as? [[String: Any]] else { return nil }
        let iso = ISO8601DateFormatter()
        let frac = ISO8601DateFormatter()
        frac.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        func date(_ v: Any?) -> Date? { (v as? String).flatMap { iso.date(from: $0) ?? frac.date(from: $0) } }
        return items.compactMap { i in
            guard let id = i["id"] as? String, !id.isEmpty else { return nil }
            return AppsTokenItem(id: id, name: (i["name"] as? String) ?? "", executorID: (i["executor_id"] as? String) ?? "",
                                 createdAt: date(i["created_at"]), lastUsedAt: date(i["last_used_at"]))
        }
    }
}

struct AppsSettingsSection: View {
    /// Fixed demo data for the gate's appshots (SheetShotsApps.swift): the screen takes its settings, tokens, asks, limits and
    /// release values from here, saves nothing and calls no server.
    struct Preview {
        var state: AppsSettings.State
        var planRelease: [String: Bool] = ["code": true, "codex": true]
        var tokens: [AppsTokenItem] = []
        var thisExecutor = "ex_demo"
        var asks: [AppsSettings.AskRow] = []
        var allowedByOrg = true
        var keyLimits: [String: Double] = [:]      // provider: monthly USD
        var linkStatus: AppsLink.Status = .connected    // PB-385: the link line, fixed for the appshots
    }

    private let preview: Preview?
    @ObservedObject private var acct = PacenoteAccount.shared
    @ObservedObject private var store = AppsSettingsStore.shared
    @ObservedObject private var link = AppsLinkService.shared

    @State private var showExplain = false
    @State private var allowedByOrg = true
    @State private var switchNote = ""
    @State private var confirmPlan: String?
    @State private var tokens: [AppsTokenItem] = []
    @State private var tokensLoaded = false
    @State private var tokensFailed = false
    @State private var thisExecutor = ""
    @State private var newName = ""
    @State private var busy = false
    @State private var createError = ""
    @State private var shownToken: String?
    @State private var copied = false
    @State private var revokeNote: [String: String] = [:]
    @State private var asks: [AppsSettings.AskRow] = []
    private static let liveRelease = AppsSettingsStore.releaseValues()      // read on first use, never in a preview
    private var planRelease: [String: Bool] { preview?.planRelease ?? Self.liveRelease }
    private var st: AppsSettings.State { preview?.state ?? store.state }
    private func apply(_ change: (inout AppsSettings.State) -> Void) { if preview == nil { store.update(change) } }

    init(preview: Preview? = nil) {
        self.preview = preview
        _tokens = State(initialValue: preview?.tokens ?? [])
        _tokensLoaded = State(initialValue: preview != nil)
        _thisExecutor = State(initialValue: preview?.thisExecutor ?? "")
        _asks = State(initialValue: preview?.asks ?? [])
        _allowedByOrg = State(initialValue: preview?.allowedByOrg ?? true)
    }
    private static let service = BuildVariant.appBundleID

    var body: some View {
        Group {
            // the task, the sheets and the alert hang on ONE section: on the Group they would repeat for each of its sections
            switchSection
                .task { if preview == nil { await load() } }
                .sheet(isPresented: $showExplain) { explanation }
                .sheet(isPresented: Binding(get: { shownToken != nil }, set: { if !$0 { shownToken = nil; copied = false } })) { tokenSheet }
                .alert(L("apps.plan.confirm.q"), isPresented: Binding(get: { confirmPlan != nil }, set: { if !$0 { confirmPlan = nil } })) {
                    Button(L("apps.plan.confirm.on")) {
                        if let r = confirmPlan { apply { $0.setPlanRoute(r, on: true) } }
                        confirmPlan = nil
                    }
                    Button(L("common.cancel"), role: .cancel) { confirmPlan = nil }
                } message: { Text(L("apps.plan.text")) }
            details
        }
    }

    // MARK: the switch and the first-time explanation

    private var switchSection: some View {
        Section {
            Text(L("apps.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            Toggle(L("apps.switch"), isOn: Binding(get: { st.enabled && allowedByOrg }, set: { setEnabled($0) }))
                .disabled(!allowedByOrg || busy)
            Text(L(allowedByOrg ? "apps.switch.note" : "apps.switch.org")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                .fixedSize(horizontal: false, vertical: true)
            if st.enabled && allowedByOrg {
                // PB-385: one line, whether this Mac's link to the server is up
                let t = (preview?.linkStatus ?? link.status).text
                Text(L(t.key, t.args)).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
            if !switchNote.isEmpty {
                Label(switchNote, systemImage: "exclamationmark.triangle.fill").font(PN.Font.caption).foregroundStyle(PN.C.pending)
            }
        } header: { DaySetHead(L("apps.head")).settingsAnchor("acc.apps") }
    }

    private var explanation: some View {
        AppsExplainView { apply { $0.markExplained() }; showExplain = false }.interactiveDismissDisabled(true)
    }

    private func setEnabled(_ on: Bool) {
        switchNote = ""
        if !on {
            apply { $0.enabled = false }          // off first: the link stops whatever the server says
            Task { _ = await putConsent(false) }
            return
        }
        busy = true
        Task {
            let ok = await putConsent(true)
            if ok { apply { $0.enabled = true } } else { switchNote = L("apps.switch.failed") }
            busy = false
        }
    }

    /// PUT /v1/ai/consent: the server relays nothing for a person whose switch is off (spec 8.2, T4).
    private func putConsent(_ on: Bool) async -> Bool {
        guard let body = try? JSONSerialization.data(withJSONObject: ["enabled": on]),
              let r = try? await acct.appsTokenCall("PUT", "/v1/ai/consent", body: body), (200...204).contains(r.1) else { return false }
        return true
    }

    // MARK: the rest of the screen

    @ViewBuilder private var details: some View {
        Section {
            ForEach(AppsSettings.planRoutes, id: \.self) { r in planRow(r) }
            Text(L("apps.plan.text")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            Text(L("apps.plan.gemini")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        } header: { DaySetHead(L("apps.plan.head")) }

        Section {
            Toggle(L("apps.keys"), isOn: Binding(get: { st.appsMayUseKeys }, set: { v in apply { $0.appsMayUseKeys = v } }))
            Text(L("apps.keys.note")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            capLines
        }

        Section {
            if !tokensLoaded && !tokensFailed { PNSpinner(size: 16) }
            if tokensFailed { Text(L("apps.tokens.loadFailed")).font(PN.Font.caption).foregroundStyle(PN.C.pending) }
            if tokensLoaded && mine.isEmpty { Text(L("apps.tokens.none")).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
            ForEach(mine) { tokenRow($0) }
            HStack {
                TextField(L("apps.token.name"), text: $newName).textFieldStyle(.roundedBorder)
                Button(L("apps.token.create")) { create() }.buttonStyle(.pnSecondary)
                    .disabled(busy || newName.trimmingCharacters(in: .whitespaces).isEmpty)
            }
            if !createError.isEmpty {
                Label(createError, systemImage: "exclamationmark.triangle.fill").font(PN.Font.caption).foregroundStyle(PN.C.pending)
                    .fixedSize(horizontal: false, vertical: true)
            }
        } header: { DaySetHead(L("apps.tokens.head")) }

        Section {
            if asks.isEmpty { Text(L("apps.asks.none")).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
            ForEach(asks.prefix(20), id: \.askID) { askRow($0) }
            Text(L("apps.asks.note")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
        } header: { DaySetHead(L("apps.asks.head")) }
    }

    private var mine: [AppsTokenItem] { tokens.filter { $0.executorID == thisExecutor } }

    private func planRow(_ route: String) -> some View {
        let ps = AppsSettings.planRouteState(st, route: route, release: planRelease)
        return VStack(alignment: .leading, spacing: 2) {
            Toggle(L("apps.plan." + route), isOn: Binding(get: { ps == .on }, set: { v in
                if v { confirmPlan = route } else { apply { $0.setPlanRoute(route, on: false) } }
            })).disabled(ps == .notInThisVersion)
            if ps == .notInThisVersion { Text(L("apps.plan.unavailable")).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
        }
    }

    /// The monthly limits of the person's own keys, and what the limit counts (decision 13: `cap.scope`, always this Mac).
    @ViewBuilder private var capLines: some View {
        let b = AppConfigStore.shared.config.providerBudgets
        let limit: (String) -> Double = { p in preview?.keyLimits[p] ?? (preview == nil ? b[p].monthlyUSD : 0) }
        VStack(alignment: .leading, spacing: 3) {
            Text(L("apps.cap.head")).font(PN.Font.caption).foregroundStyle(PN.C.text2)
            ForEach(["claude", "openai", "gemini"], id: \.self) { p in
                if limit(p) > 0 { Text("\(AIUsageView.name(p)): \(AIUsageView.usd(limit(p)))").font(PN.Font.caption) }
            }
            Text(L("apps.cap.scope.executor")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func tokenRow(_ t: AppsTokenItem) -> some View {
        let cur = st.tokens[t.id] ?? AppsSettings.TokenSetting(routes: [], appCeiling: 0)
        return VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(t.name.isEmpty ? t.id : t.name)
                    Text([t.createdAt.map { L("apps.token.created", ["date": Self.day($0)]) },
                          t.lastUsedAt.map { L("apps.token.lastUsed", ["date": Self.day($0)]) } ?? L("apps.token.neverUsed")]
                        .compactMap { $0 }.joined(separator: " · ")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
                Spacer()
                Button(L("apps.token.revoke"), role: .destructive) { revoke(t) }.buttonStyle(.pnTertiary).disabled(busy)
            }
            if let n = revokeNote[t.id] {
                Label(n, systemImage: "exclamationmark.triangle.fill").font(PN.Font.caption).foregroundStyle(PN.C.pending)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text(L("apps.token.routes")).font(PN.Font.caption).foregroundStyle(PN.C.text2)
            ForEach(AppsSettings.allRoutes, id: \.self) { r in
                let isPlan = AppsSettings.planRoutes.contains(r), isKey = AppsSettings.keyRoutes.contains(r)
                let blocked = (isKey && cur.appCeiling <= 0)
                    || (isPlan && AppsSettings.planRouteState(st, route: r, release: planRelease) != .on)
                Toggle(L("apps.route." + r), isOn: Binding(get: { cur.routes.contains(r) }, set: { v in
                    var rs = Set(cur.routes); if v { rs.insert(r) } else { rs.remove(r) }
                    apply { $0.setToken(t.id, routes: Array(rs), appCeiling: cur.appCeiling) }
                })).disabled(blocked && !cur.routes.contains(r)).font(PN.Font.caption)
            }
            HStack {
                Text(L("apps.token.ceiling")).font(PN.Font.caption)
                Spacer()
                TextField("0", value: Binding(get: { cur.appCeiling }, set: { v in
                    apply { $0.setToken(t.id, routes: cur.routes, appCeiling: v) }
                }), format: .number.precision(.fractionLength(0...2))).textFieldStyle(.roundedBorder).frame(width: 90).multilineTextAlignment(.trailing)
            }
            Text(L("apps.token.ceiling.note")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 4)
    }

    private func askRow(_ a: AppsSettings.AskRow) -> some View {
        let known = ["answered", "out", "error", "refused", "unfinished"]
        let status = known.contains(a.status) ? L("apps.asks.status." + a.status) : L("apps.asks.status.other", ["why": a.status])
        let name = tokens.first { $0.id == a.tokenID }?.name ?? a.tokenID
        var parts = [Self.time(Date(timeIntervalSince1970: a.at)), name.isEmpty ? a.tokenID : name,
                     a.route.map { L("apps.route." + $0) } ?? "", status]
        if let i = a.inputTokens, let o = a.outputTokens { parts.append(L("apps.asks.row.tokens", ["input": "\(i)", "output": "\(o)"])) }
        if let c = a.costUSD, a.billed { parts.append(AIUsageView.usd(c)) }
        if a.switched { parts.append(L("apps.asks.switched")) }
        return Text(parts.filter { !$0.isEmpty }.joined(separator: " · ")).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
    }

    private var tokenSheet: some View {
        AppsTokenShownView(token: shownToken ?? "", copied: copied,
                           copy: { NSPasteboard.general.clearContents(); NSPasteboard.general.setString(shownToken ?? "", forType: .string); copied = true },
                           done: { shownToken = nil; copied = false })
            .interactiveDismissDisabled(true)
    }

    // MARK: actions

    private func create() {
        createError = ""
        busy = true
        let name = newName
        Task {
            defer { busy = false }
            do {
                let made = try await AppsTokens.create(name: name, scopes: AppsTokens.scopes, confirm: AppsTouchIDConfirm(),
                                                       server: AppsSignedInServer(account: acct), vault: AppsKeyVault.keychain(service: Self.service))
                apply { $0.addToken(made.tokenID) }
                newName = ""
                shownToken = made.tokenString
                await loadTokens()
            } catch let f as AppsTokens.Failure {
                createError = Self.message(f)
            } catch { createError = L("apps.token.err.unreachable") }
        }
    }

    private func revoke(_ t: AppsTokenItem) {
        revokeNote[t.id] = nil
        busy = true
        Task {
            defer { busy = false }
            do {
                try await AppsTokens.revoke(tokenID: t.id, confirm: AppsTouchIDConfirm(), server: AppsSignedInServer(account: acct),
                                            vault: AppsKeyVault.keychain(service: Self.service))
                apply { $0.removeToken(t.id) }
                await loadTokens()
            } catch let f as AppsTokens.Failure {
                if f == .notConfirmed { return }
                revokeNote[t.id] = L("apps.token.revoke.failed", ["why": Self.why(f)])      // the key is gone here; the person retries the server call
            } catch { revokeNote[t.id] = L("apps.token.revoke.failed", ["why": L("apps.token.err.unreachable")]) }
        }
    }

    static func why(_ f: AppsTokens.Failure) -> String {
        switch f {
        case .server(let status, let type): return type ?? "\(status)"
        case .unreachable: return L("apps.token.err.unreachable")
        default: return message(f)
        }
    }

    static func message(_ f: AppsTokens.Failure) -> String {
        switch f {
        case .notConfirmed: return L("apps.token.err.confirm")
        case .badName, .badScopes: return L("apps.token.err.name")
        case .vault: return L("apps.token.err.vault")
        case .server(let status, let type): return L("apps.token.err.server", ["why": type ?? "\(status)"])
        case .unreachable: return L("apps.token.err.unreachable")
        }
    }

    private func load() async {
        if st.shouldExplain { showExplain = true }
        thisExecutor = AppsKeyVault.keychain(service: Self.service).existingExecutorID() ?? ""      // never makes the keys: only making a token does
        async let consent: Void = loadConsent()
        async let list: Void = loadTokens()
        _ = await (consent, list)
        await loadAsks()
    }

    private func loadConsent() async {
        guard let r = try? await acct.appsTokenCall("GET", "/v1/ai/consent", body: nil), r.1 == 200,
              let o = (try? JSONSerialization.jsonObject(with: r.0)) as? [String: Any] else { return }
        allowedByOrg = (o["allowed_by_organization"] as? Bool) ?? true
        let on = (o["enabled"] as? Bool) == true
        // the server is the person's switch: a switch the server says is off cannot keep a link open here
        if (!on || !allowedByOrg) && st.enabled { apply { $0.enabled = false } }
    }

    private func loadTokens() async {
        guard let r = try? await acct.appsTokenCall("GET", "/v1/ai/tokens", body: nil), r.1 == 200, let items = AppsTokenItem.parse(r.0) else {
            tokensFailed = true; return
        }
        tokens = items
        tokensFailed = false
        tokensLoaded = true
        let ids = Set(items.map(\.id))
        apply { $0.prune(keeping: ids) }      // a setting of a token the server no longer lists is dropped
    }

    private func loadAsks() async {
        let path = (AppsSettingsStore.stateDir as NSString).appendingPathComponent("ai-asks.jsonl")
        asks = await Task.detached(priority: .utility) { () -> [AppsSettings.AskRow] in
            let text = (try? String(contentsOfFile: path, encoding: .utf8)) ?? ""
            return AppsSettings.askRows(jsonl: text, now: Date().timeIntervalSince1970)
        }.value
    }

    private static func day(_ d: Date) -> String { d.formatted(date: .abbreviated, time: .omitted) }
    private static func time(_ d: Date) -> String { d.formatted(date: .abbreviated, time: .shortened) }
}

/// The one-time explanation of decision 11 (a window of its own, also drawn alone for the appshots).
struct AppsExplainView: View {
    let ok: () -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(L("apps.explain.title")).font(PN.sys(.title3, 16, .semibold))
            Text(L("apps.explain.body")).fixedSize(horizontal: false, vertical: true)
            HStack { Spacer(); Button(L("apps.explain.ok"), action: ok).buttonStyle(.pnPrimary) }
        }
        .padding(22).frame(width: 460)
    }
}

/// The new token's string, shown once (copy only). The string is held by the caller's `@State` until Done.
struct AppsTokenShownView: View {
    let token: String
    let copied: Bool
    let copy: () -> Void
    let done: () -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(L("apps.token.shown.head")).font(PN.sys(.title3, 16, .semibold))
            Text(L("apps.token.shown.note")).fixedSize(horizontal: false, vertical: true)
            Text(token).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                .padding(8).frame(maxWidth: .infinity, alignment: .leading).background(PN.C.text3.opacity(0.12)).clipShape(RoundedRectangle(cornerRadius: 6))
            HStack {
                Button(L(copied ? "apps.token.copied" : "apps.token.copy"), action: copy).buttonStyle(.pnSecondary)
                Spacer()
                Button(L("apps.token.done"), action: done).buttonStyle(.pnPrimary)
            }
        }
        .padding(22).frame(width: 480)
    }
}

/// Settings > Usage: clear the holds a crashed ask left on the monthly limit (spec 6.4, T10: they count until the month
/// ends or the person clears them). Runs the engine's own `ask_spend.clear_reservations`, under its lock.
struct AppsReservationsCard: View {
    @ObservedObject private var store = AppsSettingsStore.shared
    /// The appshots draw the card on: nothing else is read.
    var forceShown = false
    @State private var note = ""
    @State private var busy = false

    var body: some View {
        if forceShown || store.state.enabled || !store.state.tokens.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text(L("apps.reservations.head")).font(PN.sys(.headline, 13, .semibold))
                Text(L("apps.reservations.note")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                HStack {
                    Button(L("apps.reservations.clear")) { clear() }.buttonStyle(.pnSecondary).disabled(busy)
                    if !note.isEmpty { Text(note).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
                }
            }
        }
    }

    private func clear() {
        busy = true
        note = ""
        let e = AppConfigStore.shared.config.engine
        let dir = AppsSettingsStore.stateDir
        Task {
            let ok = await Task.detached(priority: .utility) { () -> Bool in
                guard !e.sidecarPython.isEmpty, !e.sidecarDir.isEmpty else { return false }
                let p = Process()
                p.executableURL = URL(fileURLWithPath: e.sidecarPython)
                p.arguments = ["-m", "livetips_m0.ask_spend", "clear", dir]
                p.currentDirectoryURL = URL(fileURLWithPath: e.sidecarDir)
                var env = ProcessInfo.processInfo.environment
                env["PYTHONDONTWRITEBYTECODE"] = "1"
                p.environment = env
                let out = Pipe()
                p.standardOutput = out
                p.standardError = FileHandle.nullDevice
                do { try p.run() } catch { return false }
                let data = out.fileHandleForReading.readDataToEndOfFile()
                p.waitUntilExit()
                return p.terminationStatus == 0 && ((try? JSONSerialization.jsonObject(with: data)) as? [String: Any])?["ok"] as? Bool == true
            }.value
            note = L(ok ? "apps.reservations.done" : "apps.reservations.failed")
            busy = false
        }
    }
}
