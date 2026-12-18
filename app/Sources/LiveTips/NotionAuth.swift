import AppKit
import LiveTipsCore
import SwiftUI

// INT S2 (D52): "Connect with Notion" through the Pacenote server. The server holds the client secret and the callback
// (server INT S1, integrations.py); the token pair lives only in the Keychain (SecretStore.Key.notionOAuth). Flow: a
// one-shot LoopbackReceiver on 127.0.0.1 -> POST /v1/integrations/notion/start {port} -> the browser opens Notion's
// consent -> the server's callback exchanges the code and sends the browser to 127.0.0.1:<port>/notion?handoff= ->
// POST /claim {handoff} -> the pair. A token never travels in a URL. Refresh only after a 401 from Notion.
// After the consent Pacenote makes its own "Pacenote" page at the top of the workspace and the databases it needs
// (NotionWorkspaceSetup), unless the person picks databases they already have (Settings > Integrations > Notion).

@MainActor
final class NotionAuth: ObservableObject {
    static let shared = NotionAuth()

    typealias State = NotionConnectFlow.Phase
    /// PB-297: the connect attempt (numbered, with a deadline); `state` is its phase.
    @Published private(set) var flow = NotionConnectFlow()
    var state: State { flow.phase }
    /// The connected workspace (nil: not connected through OAuth). Read off the main thread at start.
    @Published private(set) var record: NotionOAuthRecord?
    /// Notion refused the refresh token: the person connects again (Reconnect).
    @Published private(set) var needsReconnect = false
    /// One line under the connection after the setup ("Pacenote made Meetings, Tasks ... in <workspace>").
    @Published var note = ""
    /// Notion showed Pacenote databases the person already has (Control Tower): they choose between those and
    /// Pacenote's own ones instead of Pacenote making copies by itself (Bohdan 19.11).
    @Published var offerChoice = false

    private var receiver: LoopbackReceiver?
    private var refreshing: Task<String?, Never>?
    /// PB-297: the network work of the current attempt (/start, /claim, the setup), cancelled by Cancel and Disconnect.
    private var work: Task<Void, Never>?

    nonisolated static var store: SecretStore { SecretStore(service: BuildVariant.appBundleID) }

    private init() {
        if SheetShots.active { return }
        let st = Self.store
        DispatchQueue.global(qos: .userInitiated).async {
            let r = st.has(.notionOAuth) ? NotionOAuthRecord.decode(st.get(.notionOAuth)) : nil
            DispatchQueue.main.async { MainActor.assumeIsolated { NotionAuth.shared.record = r } }
        }
    }

    // MARK: the one token

    /// The token for every Notion call and for the Python tools (env NOTION_TOKEN): OAuth when connected, else the key
    /// pasted under Advanced. Never logged.
    nonisolated static func token() -> String? {
        let s = store
        let o = s.has(.notionOAuth) ? NotionOAuthRecord.decode(s.get(.notionOAuth)) : nil
        return NotionOAuthCore.pick(oauth: o, manual: s.has(.notionToken) ? s.get(.notionToken) : nil).token
    }

    /// Presence only (no Keychain prompt): Notion is connected one way or the other.
    nonisolated static var connected: Bool { store.has(.notionOAuth) || store.has(.notionToken) }
    nonisolated static var viaOAuth: Bool { store.has(.notionOAuth) }

    var busy: Bool { flow.busy }

    /// PB-297: what the Notion row offers now (Reconnect and Disconnect in every state of a connected workspace).
    func can(_ a: NotionConnectFlow.Action) -> Bool {
        flow.actions(connected: record != nil, signedIn: PacenoteAccount.shared.signedIn).contains(a)
    }

    /// Try again after an error: the setup again when the setup failed, else a new connect.
    func retry() {
        if flow.kind == .setup, record != nil { Task { await setUp() } } else { connect() }
    }

    // MARK: before a Python tool (INT S3)

    private static let checkLock = NSLock()
    nonisolated(unsafe) private static var lastCheckOK: Date?

    /// Before a child process gets NOTION_TOKEN: with the OAuth token, one GET /users/me through NotionAPI (a 401
    /// refreshes the pair through the server) at most every NotionTokenCheck.window, then `then` on the main queue with
    /// the token as it is now. A pasted key, or a check inside the window, runs `then` at once. Offline or a failed
    /// check still runs `then`: the tool reports its own Notion error. The token is never logged.
    nonisolated static func ensureFresh(_ then: @escaping @Sendable (String?) -> Void) {
        checkLock.lock(); let last = lastCheckOK; checkLock.unlock()
        guard NotionTokenCheck.needed(viaOAuth: viaOAuth, lastOK: last), let tok = token() else { then(token()); return }
        Task.detached(priority: .userInitiated) {
            let ok = (try? await NotionAPI.call(tok, "GET", "/users/me")) != nil
            if ok { checkLock.lock(); lastCheckOK = Date(); checkLock.unlock() }
            AppLog.app("notion: token check before a tool \(ok ? "ok" : "failed")")
            DispatchQueue.main.async { then(token()) }
        }
    }

    // MARK: connect

    /// Connect with Notion, also Reconnect (another account replaces the pair). PB-297: an older attempt is stopped
    /// first, and this one ends on its own: the callback, Cancel, or NotionConnectFlow.timeout without an answer.
    func connect() {
        let account = PacenoteAccount.shared
        stopAttempt()
        guard account.signedIn else { flow.fail(L("ntauth.err.signIn")); return }
        let a = flow.start(.connect)
        note = ""
        let r = LoopbackReceiver(); receiver = r
        r.okTitle = "Pacenote is connected to Notion"
        r.okMarker = "handoff="
        r.failTitle = "Notion did not connect"
        watchDeadline(a)
        r.start({ [weak self] port in
            guard let self, self.flow.current(a) else { return }
            guard let port else { self.end(a, L("google.err.loopback")); return }
            self.work = Task { @MainActor in
                do {
                    let (d, c) = try await account.api("POST", NotionOAuthCore.startPath, body: NotionOAuthCore.startBody(port: port))
                    guard self.flow.current(a), self.flow.phase == .waiting else { return }
                    guard c == 200, let url = NotionOAuthCore.authorizeURL(d) else {
                        self.end(a, c == 503 ? L("ntauth.err.server") : PacenoteServer.problem(d, status: c))
                        return
                    }
                    NSWorkspace.shared.open(url)
                } catch {
                    guard self.flow.current(a) else { return }
                    self.end(a, error.localizedDescription)
                }
            }
        }, received: { [weak self] target in
            guard let self, self.flow.current(a) else { return }
            NSApp?.activate(ignoringOtherApps: true)
            self.receiver = nil
            guard let target else { self.flow.browserClosed(a); return }
            switch NotionOAuthCore.loopback(target) {
            case .handoff(let h):
                guard self.flow.claiming(a) else { return }
                self.work = Task { @MainActor in await self.claim(h, attempt: a) }
            case .denied: self.end(a, L("ntauth.err.denied"))
            case .failed, .bad: self.end(a, L("ntauth.err.exchange"))
            }
        })
    }

    /// Cancel: stops the attempt at once in any phase (the browser wait, the claim, the setup).
    func cancel() { stopAttempt() }

    /// PB-297: the attempt is over for the app: its answers are ignored, its requests and its receiver stopped.
    private func stopAttempt() {
        flow.cancel()
        work?.cancel(); work = nil
        receiver?.cancel(); receiver = nil
    }

    /// Attempt `a` ends with an error (shown with Try again).
    private func end(_ a: Int, _ error: String) {
        guard flow.finish(a, error: error) else { return }
        receiver?.cancel(); receiver = nil
        AppLog.app("notion: connect did not finish")
    }

    /// PB-297: one timer per attempt. It follows the deadline of the browser wait and then of the claim, and gives up
    /// once the attempt is over or reaches the setup (no deadline there: the token is already saved).
    private func watchDeadline(_ a: Int) {
        Task { @MainActor [weak self] in
            while let self, self.flow.current(a), let d = self.flow.deadline {
                let wait = max(0.05, d.timeIntervalSince(Date()) + 0.05)   // a real wait, never in a shot run
                try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
                if self.flow.expire(a, message: L("ntauth.err.timeout")) {
                    self.work?.cancel(); self.work = nil
                    self.receiver?.cancel(); self.receiver = nil
                    AppLog.app("notion: connect timed out")
                    return
                }
            }
        }
    }

    private func claim(_ handoff: String, attempt a: Int) async {
        do {
            let (d, c) = try await PacenoteAccount.shared.api("POST", NotionOAuthCore.claimPath, body: NotionOAuthCore.claimBody(handoff: handoff))
            guard flow.current(a) else { return }
            let o = ((try? JSONSerialization.jsonObject(with: d)) as? [String: Any]) ?? [:]
            guard c == 200, let r = NotionOAuthRecord.from(pair: o, keeping: record) else {
                end(a, c == 200 ? L("ntauth.err.exchange") : PacenoteServer.problem(d, status: c)); return
            }
            guard keep(r) else { end(a, L("keys.err.keychain")); return }
            flow.settingUp(a)        // the pair is saved: no "did not answer" from here on
            needsReconnect = false
            let m = SettingsWindow.model
            let missing = !NotionBlueprint.toCreate(chosen: ["meetings": m.config.notionMeetingsDB, "tasks": m.config.notionTasks.database,
                                                             "decisions": m.config.notionDecisionsDB, "risks": m.config.notionRisksDB],
                                                    tracker: NotionWorkspaceSetup.trackerOn).isEmpty
            // PB-218: pages that are not databases count too (not the Pacenote page itself), so they are offered
            let shared = NotionDestinationOffer.choiceCount(((try? await NotionAPI.search(r.accessToken)) ?? [])
                .map { NotionOfferItem(id: $0.id, kind: $0.kind, title: $0.title) }, rootPage: r.rootPageID)
            guard flow.current(a) else { return }
            if missing && shared > 0 {
                offerChoice = true; flow.finish(a)
                note = L("ntauth.choice.note", ["n": "\(shared)", "ws": r.workspaceName])
                NotionDestinationModel.shared.find()
            } else {
                await runSetup(a)
            }
        } catch {
            guard flow.current(a) else { return }
            end(a, error.localizedDescription)
        }
    }

    @discardableResult
    private func keep(_ r: NotionOAuthRecord) -> Bool {
        guard Self.store.set(.notionOAuth, r.encoded()) else { return false }
        record = r
        let m = SettingsWindow.model
        m.keyState[.notionOAuth] = .ok(r.workspaceName)
        m.objectWillChange.send()
        return true
    }

    /// Makes (or finds) the "Pacenote" page and the databases still missing. Also from Settings ("Create them for me").
    func setUp() async {
        guard record != nil else { return }
        stopAttempt()
        let a = flow.start(.setup)
        let t = Task { @MainActor in await self.runSetup(a) }
        work = t
        await t.value
    }

    private func runSetup(_ a: Int) async {
        guard let r = record, flow.settingUp(a) else { return }
        offerChoice = false
        let out = await NotionWorkspaceSetup.run(record: r, model: SettingsWindow.model)
        guard flow.current(a) else { return }      // cancelled, disconnected or replaced meanwhile
        // the record as it is now: a refresh during the setup may have rotated the pair
        if let root = out.root, var n = record, n.workspaceID == r.workspaceID, root != n.rootPageID { n.rootPageID = root; keep(n) }
        flow.finish(a, error: out.error)
        note = out.note
        NotionDestinationModel.shared.find()
    }

    // MARK: disconnect

    /// Forgets Notion on this Mac in any state (also while connecting): the OAuth pair and the pasted key leave the
    /// Keychain, so the row shows Connect. Pacenote's access in Notion itself is removed by the person (manageURL).
    func disconnect() {
        stopAttempt()
        let m = SettingsWindow.model
        for k in NotionConnectFlow.disconnectKeys { _ = Self.store.remove(k); m.keyState[k] = .notSet }
        record = nil; needsReconnect = false; offerChoice = false; note = ""
        Self.checkLock.lock(); Self.lastCheckOK = nil; Self.checkLock.unlock()
        m.objectWillChange.send()
        AppLog.app("notion: disconnected")
    }

    // MARK: refresh

    /// After a 401 from Notion on the OAuth token: one refresh at a time (Notion rotates the refresh token, so a
    /// second request with the old one would fail). The new access token, or nil (not OAuth, offline, or Reconnect).
    nonisolated func refreshAfter401(_ failed: String) async -> String? {
        let t = await MainActor.run { self.startRefresh(failed) }
        return await t?.value
    }

    private func startRefresh(_ failed: String) -> Task<String?, Never>? {
        if let t = refreshing { return t }
        guard let r = record, r.accessToken == failed, !needsReconnect else {
            // another call refreshed already: hand back the current token
            if let r = record, r.accessToken != failed { return Task<String?, Never> { r.accessToken } }
            return nil
        }
        let t = Task<String?, Never> { @MainActor in
            defer { self.refreshing = nil }
            do {
                let (d, c) = try await PacenoteAccount.shared.api("POST", NotionOAuthCore.refreshPath,
                                                                  body: NotionOAuthCore.refreshBody(refreshToken: r.refreshToken))
                // PB-297: a Disconnect or a Reconnect with another account meanwhile wins over this refresh
                guard self.record?.accessToken == r.accessToken else { return nil }
                if c == 200, let n = NotionOAuthRecord.from(pair: ((try? JSONSerialization.jsonObject(with: d)) as? [String: Any]) ?? [:], keeping: r) {
                    self.keep(n)
                    return n.accessToken
                }
                if NotionOAuthCore.reconnectNeeded(d, status: c) {
                    self.needsReconnect = true
                    if !self.flow.busy { self.flow.fail(L("ntauth.reconnect")) }     // a running Reconnect goes on
                    SettingsWindow.model.keyState[.notionOAuth] = .failed(L("ntauth.reconnect"))
                }
                return nil
            } catch { return nil }
        }
        refreshing = t
        return t
    }
}

/// After the consent: the "Pacenote" page at the top of the workspace and its databases (NotionBlueprint). A database
/// already chosen in Settings (for example one from Control Tower) is never replaced.
@MainActor
enum NotionWorkspaceSetup {
    struct Outcome { var root: String?; var made: [String] = []; var note = ""; var error: String? }

    static var trackerOn: Bool { UserDefaults.standard.object(forKey: "moduleTracker") as? Bool ?? true }

    static func run(record r: NotionOAuthRecord, model m: SettingsModel) async -> Outcome {
        let tok = r.accessToken
        var out = Outcome()
        let chosen = ["meetings": m.config.notionMeetingsDB, "tasks": m.config.notionTasks.database,
                      "decisions": m.config.notionDecisionsDB, "risks": m.config.notionRisksDB]
        let todo = NotionBlueprint.toCreate(chosen: chosen, tracker: trackerOn)
        do {
            let root = try await findOrMakeRoot(tok, known: r.rootPageID)
            out.root = root
            guard !todo.isEmpty else { out.note = L("ntauth.setup.kept", ["ws": r.workspaceName]); return out }
            let under = NotionBlueprint.childDatabases(try await NotionAPI.call(tok, "GET", "/blocks/\(root)/children?page_size=100"))
            for db in todo {
                let ds: String
                if let existing = under[db.title], let d = NotionBlueprint.dataSourceID(try await NotionAPI.call(tok, "GET", "/databases/\(existing)")) {
                    ds = d
                } else {
                    let made = try await NotionAPI.call(tok, "POST", "/databases", NotionBlueprint.databaseBody(db, parentPage: root))
                    guard let d = NotionBlueprint.dataSourceID(made) else { throw NSError(domain: "Notion", code: 0, userInfo: [NSLocalizedDescriptionKey: L("nset.noId")]) }
                    ds = d
                }
                apply(db.kind, ds, name: db.title, m)
                out.made.append(db.title)
            }
            out.note = L("ntauth.setup.made", ["dbs": out.made.joined(separator: ", "), "ws": r.workspaceName])
        } catch {
            out.error = "Notion: " + error.localizedDescription
            if !out.made.isEmpty { out.note = L("ntauth.setup.made", ["dbs": out.made.joined(separator: ", "), "ws": r.workspaceName]) }
        }
        return out
    }

    private static func findOrMakeRoot(_ tok: String, known: String?) async throws -> String {
        if let id = known, !id.isEmpty,
           let p = try? await NotionAPI.call(tok, "GET", "/pages/\(id)"),
           (p["in_trash"] as? Bool) != true, (p["archived"] as? Bool) != true { return id }
        let found = try await NotionAPI.call(tok, "POST", "/search", ["query": NotionBlueprint.rootTitle, "page_size": 20,
                                                                      "filter": ["property": "object", "value": "page"]])
        if let id = NotionBlueprint.rootInSearch(found) { return id }
        let made = try await NotionAPI.call(tok, "POST", "/pages", NotionBlueprint.rootPageBody())
        guard let id = made["id"] as? String else { throw NSError(domain: "Notion", code: 0, userInfo: [NSLocalizedDescriptionKey: L("nset.noId")]) }
        return id
    }

    /// The new database becomes the choice in Settings, with the property names the blueprint gave it.
    static func apply(_ kind: String, _ ds: String, name: String, _ m: SettingsModel) {
        switch kind {
        case "meetings":
            m.config.notionMeetingsDB = ds; m.config.notionMeetingsName = name; m.config.notionMeetingsProp = "Project"
            m.config.notionWriteSummary = true
        case "tasks":
            m.config.notionTasks.database = ds; m.config.notionTasks.databaseName = name
            m.config.notionTasks.projectProperty = "Project"; m.config.notionTasks.projectType = "select"
            m.config.notionTasks.dueProperty = "Due"; m.config.notionTasks.sourceProperty = "Source"
            m.config.notionTasks.tickProperty = "Status"; m.config.notionTasks.tickType = "select"; m.config.notionTasks.tickValue = "Done"
        case "decisions":
            m.config.notionDecisionsDB = ds; m.config.notionDecisionsName = name; m.config.notionDecisionsProp = "Project"
        case "risks":
            m.config.notionRisksDB = ds; m.config.notionRisksName = name; m.config.notionRisksProp = "Project"
        default: break
        }
    }
}

// MARK: - Settings > Integrations > Notion > Connection

/// Connect with Notion (the main way), the connected workspace with Reconnect and Disconnect, the choice between
/// Pacenote's own databases and shared ones, and the pasted key as the advanced way.
struct NotionConnectSection: View {
    @ObservedObject var model: SettingsModel
    @ObservedObject var auth = NotionAuth.shared
    @ObservedObject var account = PacenoteAccount.shared
    @State private var manual = false

    var body: some View {
        if let r = auth.record {
            LabeledContent {
                VStack(alignment: .trailing, spacing: 4) {
                    HStack(spacing: 8) {
                        if auth.busy { PNSpinner(size: 16) }
                        status
                        // PB-297: a Reconnect that hangs can always be stopped, and the menu works in every state
                        if auth.can(.cancel) { Button(L("common.cancel")) { auth.cancel() }.buttonStyle(.pnTertiary) }
                        Menu {
                            if auth.can(.reconnect) { Button(L("ntauth.reconnect.button")) { auth.connect() } }
                            Button(L("ntauth.createDbs")) { Task { await auth.setUp() } }.disabled(!auth.can(.createDatabases))
                            Button(L("ntauth.manage")) { if let u = URL(string: NotionOAuthCore.manageURL) { NSWorkspace.shared.open(u) } }
                            Divider()
                            if auth.can(.disconnect) { Button(L("ntauth.disconnect"), role: .destructive) { auth.disconnect() } }
                        } label: { Image(systemName: "ellipsis.circle") }
                            .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                            .accessibilityLabel(L("home.more"))
                    }
                    if auth.state == .waiting { Text(L("ntauth.waiting")).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
                }
            } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text(L("ntauth.workspace", ["ws": r.workspaceName.isEmpty ? "Notion" : r.workspaceName]))
                    Text(L("ntauth.connected.hint")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                }
            }
            .settingsAnchor("int.notion.token")
            if auth.needsReconnect {
                HStack {
                    Text(L("ntauth.reconnect")).font(PN.Font.caption).foregroundStyle(PN.C.onMe).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Button(L("ntauth.reconnect.button")) { auth.connect() }.buttonStyle(.pnPrimary).disabled(auth.busy)
                }
            }
            if auth.offerChoice { choice }
            line
            NotionLocalCopyOfferCard(model: model)          // INT5: Turn on / Later / Not now
        } else {
            LabeledContent {
                VStack(alignment: .trailing, spacing: 4) {
                    HStack(spacing: 8) {
                        if auth.busy { PNSpinner(size: 16) }
                        if auth.can(.cancel) { Button(L("common.cancel")) { auth.cancel() }.buttonStyle(.pnTertiary) }
                        Button(L("ntauth.connect")) { auth.connect() }.buttonStyle(.pnPrimary)
                            .disabled(!auth.can(.connect))
                    }
                    if auth.state == .waiting { Text(L("ntauth.waiting")).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
                }
            } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text(L("ntauth.title"))
                    Text(L(account.signedIn ? "ntauth.hint" : "ntauth.err.signIn")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .settingsAnchor("int.notion.token")
            line
            if model.isSet(.notionToken) || manual {
                KeyRow(title: L("keys.notion.title"), hint: L("keys.notion.hint"), key: .notionToken, model: model)
            } else {
                HStack {
                    Spacer()
                    Button(L("ntauth.manual")) { manual = true }.buttonStyle(.pnTertiary)
                }
            }
        }
    }

    @ViewBuilder private var status: some View {
        if auth.needsReconnect {
            Label(L("ntauth.reconnect.short"), systemImage: "exclamationmark.triangle.fill").font(PN.Font.caption).foregroundStyle(PN.C.danger)
        } else if auth.state == .settingUp {
            Text(L("ntauth.settingUp")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
        } else {
            Label(L("keys.connected"), systemImage: "checkmark.circle.fill").font(PN.Font.caption).foregroundStyle(PN.C.turn)
        }
    }

    @ViewBuilder private var line: some View {
        if case .failed(let e) = auth.state {
            HStack(alignment: .firstTextBaseline) {
                Text(e).font(PN.Font.caption).foregroundStyle(PN.C.danger).fixedSize(horizontal: false, vertical: true)
                Spacer()
                // PB-297: an attempt that failed or timed out says so and offers to try again (Reconnect has its own row)
                if auth.can(.tryAgain) && !auth.needsReconnect && account.signedIn {
                    Button(L("ntauth.tryAgain")) { auth.retry() }.buttonStyle(.pnSecondary)
                }
            }
        } else if !auth.note.isEmpty {
            Text(auth.note).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        }
    }

    private var choice: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(L("ntauth.choice.title")).font(.callout.weight(.medium))
            Text(L("ntauth.choice.body")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            HStack {
                Button(L("ntauth.choice.create")) { Task { await auth.setUp() } }.buttonStyle(.pnPrimary).disabled(auth.busy)
                Button(L("ntauth.choice.pick")) {
                    auth.offerChoice = false
                    UserDefaults.standard.set("1", forKey: SettingsSearch.advancedKey("notion"))
                }.buttonStyle(.pnSecondary)
            }
        }
        .padding(.vertical, 4)
    }
}
