import AppKit
import Foundation
import LiveTipsCore
import LocalAuthentication

// B7 (server ADR 5.1, 2026-11-15): Settings > Account. Signing in to Pacenote with Google: the system browser, a
// one-shot server on 127.0.0.1 and PKCE, like the Google accounts, but with `openid email profile` only and no Google
// refresh token. Google's ID token goes to the Pacenote server once (POST /v1/auth/google); from then on the app uses
// the server's tokens. The refresh token (60 days, rotated on every use) is in the Keychain, the access token
// (15 minutes) only in memory. 0.22.0 (B13, D48): email and password next to Google; D50 (Bohdan 18.11): the account
// is required, the sign-in screen (SignInWindow) comes before onboarding and Home. Calls go only for projects with
// "Sync to Pacenote server" on (0.12.0, B8b: CallSyncService).

enum PacenoteAccountError: LocalizedError {
    case noClient, notSignedIn, server(Int, String), network(String)
    /// PB-164 (fix round 6): a call sync request not sent because Private or Don't sync changed (never shown).
    case held
    var errorDescription: String? {
        switch self {
        case .held: return nil
        case .noClient: return L("google.err.noClient")
        case .notSignedIn: return L("account.err.notSignedIn")
        case .server(let c, let m):
            if PacenoteServer.updateRequired(status: c) { return L("sync.update.required") }   // PB-122 (8.4)
            return L("account.err.server", ["code": String(c), "msg": m])
        case .network(let m): return L("account.err.network", ["msg": m])
        }
    }
}

@MainActor
final class PacenoteAccount: ObservableObject {
    static let shared = PacenoteAccount()

    enum SignIn: Equatable { case idle, waiting, failed(String) }
    @Published private(set) var session: PacenoteServer.Session?
    @Published private(set) var signIn: SignIn = .idle
    @Published private(set) var me: PacenoteServer.Me?
    @Published private(set) var devices: [PacenoteServer.Device] = []
    @Published private(set) var busy = false
    /// The last problem with the server, shown under the account (cleared by the next good answer).
    @Published private(set) var problem: String?
    /// A one-line notice after signing out or deleting ("Signed out on the server too").
    @Published var notice: String?
    /// 0.17.0 (B6b): open invites to my email (Home and Settings > Account), and the organization projects I am on
    /// per organization (Settings > Projects > a project). Posted when the organizations change (joined, left).
    @Published private(set) var invites: [PacenoteServer.Invite] = []
    @Published private(set) var orgProjects: [String: [PacenoteServer.OrgProject]] = [:]
    @Published var inviteProblem: String?
    static let orgsChanged = Notification.Name("PacenoteOrgsChanged")
    /// PB-15 A15: an organization's call analysis policy, `evidence_since` or epoch changed in `/v1/me`.
    static let analysisPolicyChanged = Notification.Name("PacenoteAnalysisPolicyChanged")
    static func analysisPolicies(_ m: PacenoteServer.Me) -> [String: String] {
        Dictionary(m.orgs.map { o in
            (o.id, o.analysis.map { "\($0.policy.rawValue) \($0.epoch) \($0.evidenceSince?.timeIntervalSince1970 ?? 0)" } ?? "")
        }, uniquingKeysWith: { a, _ in a })
    }

    var signedIn: Bool { session != nil }

    /// PB-15 A13: the last `/v1/me` as call analysis needs it (CallAnalysisMeCache), read once at start off the main
    /// thread, replaced by each good `/v1/me` and removed at sign-out. Only call analysis uses it, through `analysisMe`.
    private var analysisSnapshot: PacenoteServer.Me?
    private var analysisSnapshotTouched = false
    /// PB-15 A13: the `/v1/me` call analysis resolves with: the live one, else the last one of the person signed in now,
    /// so an offline Mac keeps its standard and its default instead of falling to Regular.
    var analysisMe: PacenoteServer.Me? {
        CallAnalysisMeCache.pick(live: me, cached: analysisSnapshot, sessionUserID: session?.userID)
    }
    static var analysisCachePath: String {
        let c = AppConfigStore.shared.config
        return ((c.effectiveAppRoot(appSupport: AppPaths.support.path) as NSString).appendingPathComponent("state") as NSString)
            .appendingPathComponent(CallAnalysisMeCache.file)
    }
    private func loadAnalysisSnapshot(userID: String?) {
        guard let uid = userID, !uid.isEmpty, !SheetShots.active else { return }
        let path = Self.analysisCachePath
        Task {
            let m = await Task.detached(priority: .utility) {
                CallAnalysisMeCache.decode(FileManager.default.contents(atPath: path), userID: uid)
            }.value
            if !analysisSnapshotTouched { analysisSnapshot = m }     // a fetch or a sign-out that came first is newer
        }
    }
    private func saveAnalysisSnapshot(_ m: PacenoteServer.Me?) {
        analysisSnapshot = m; analysisSnapshotTouched = true
        guard !SheetShots.active else { return }
        let path = Self.analysisCachePath
        let data = m.flatMap { CallAnalysisMeCache.encode($0) }
        BackgroundIO.saveQueue.async {
            if let data {
                try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
                try? data.write(to: URL(fileURLWithPath: path), options: .atomic)
            } else {
                try? FileManager.default.removeItem(atPath: path)
            }
        }
    }
    /// 0.22.0 (D50): the Keychain has answered (a session or none). Until then the app shows neither the sign-in screen
    /// nor Home.
    @Published private(set) var sessionKnown = false
    /// GET /v1/auth/methods: email sign-in only when the server can send mail.
    @Published private(set) var methods = PacenoteServer.AuthMethods()
    /// The last GET /v1/auth/methods reached the server (any answer); false: offline or the server is away.
    @Published private(set) var serverReachable = true
    /// 409 `link_required` from Continue with Google: the address has a password account; its password joins the two.
    struct PendingLink: Equatable { var id: String; var email: String; var expires: Date }
    @Published var pendingLink: PendingLink?
    /// PB-12: the password was right and the account has two-factor sign-in: the code comes next.
    @Published var pendingTwoFactor: TwoFactor.Challenge?
    /// PB-12: the offer after a support reset; Settings > Account opens the setup once per launch.
    @Published var twoFactorAsk: TwoFactor.Prompt = .none
    private var twoFactorAsked = false
    /// PB-12 (acceptance 6, 8): an organization requires two-factor sign-in and it is off: the app gate holds the
    /// person on the setup in the sign-in window until it is on (never during a call). `twoFactorGateRound` starts
    /// the setup again after a failed attempt.
    @Published private(set) var twoFactorGate = false
    @Published private(set) var twoFactorGateRound = 0
    /// PB-12: what a password route that ended in a code step still has to do after the code (events, notice).
    private var afterTwoFactor: (@MainActor () -> Void)?
    private var unlockAsked: PacenoteServer.Session?
    /// PB-12 (acceptance 9): the saved session waits for Touch ID or the Mac password before it is used. The switch is
    /// in the Keychain and never sent; `lockedSession` is the session read at start until it is unlocked.
    @Published private(set) var signInLock = false
    @Published private(set) var lockedSession: PacenoteServer.Session?
    @Published var unlockProblem: String?
    static let sessionChanged = Notification.Name("PacenoteSessionChanged")
    var base: URL { PacenoteServer.baseURL(override: UserDefaults.standard.string(forKey: "pacenoteServerURL")) }
    var store: SecretStore { SecretStore(service: BuildVariant.appBundleID) }

    private var access: (token: String, expires: Date)?
    /// PB-280: the access token already in hand while it is valid (nil = none), read without a refresh: the call start
    /// gives it to the live fallback and must not wait for the server or touch a file (PB-164).
    var accessInHand: (token: String, expires: Date)? {
        guard let a = access, a.expires > Date() else { return nil }
        return a
    }
    /// One refresh at a time: the server rotates the refresh token, and a second request with the old one would make
    /// it revoke this Mac's session (reuse detection, ADR 21.2). Everyone waiting gets the same result.
    private var refreshing: Task<String, Error>?
    private var receiver: LoopbackReceiver?
    private var pendingRedirect = ""

    private init() {
        if SheetShots.active { sessionKnown = true; return }     // 0.11.0 (smoke shots): demo state only, no Keychain, no network
        // presence and value off the main thread (0.8.7.1: a Keychain read can wait on macOS's prompt). Smoke
        // 16.11 (0.16.0): even the presence check waited there after a reinstall, while the "allow access" prompt
        // was open, and froze the whole app (no Home, no Quit); now nothing here touches the Keychain on main.
        let st = store
        DispatchQueue.global(qos: .userInitiated).async {
            let s = st.has(.pacenoteSession) ? PacenoteServer.Session.decode(st.get(.pacenoteSession)) : nil
            // PB-189: an upgrade: the old item is this account's (no prompt, no move)
            if let uid = s?.userID, SecretStore.scopeState.active == nil { _ = st.signIn(account: uid) }
            // PB-12: fail closed: an item that is there but cannot be read keeps the lock on
            let present = st.has(.signInLock)
            let lock = TwoFactor.lockOn(present: present, value: present ? st.get(.signInLock) : nil)
            DispatchQueue.main.async { MainActor.assumeIsolated { PacenoteAccount.shared.loaded(s, lock: lock) } }
        }
    }

    private func loaded(_ s: PacenoteServer.Session?, lock: Bool = false) {
        defer { if !sessionKnown { sessionKnown = true; NotificationCenter.default.post(name: Self.sessionChanged, object: nil) } }
        signInLock = lock
        guard session == nil, let s else { return }
        // PB-12: with the lock on, the sign-in screen offers Unlock first; nothing reaches the server till then
        if lock { lockedSession = s; return }
        start(s)
    }

    private var watchingActive = false
    private func start(_ s: PacenoteServer.Session) {
        session = s
        if !analysisSnapshotTouched { loadAnalysisSnapshot(userID: s.userID) }     // PB-15 A13: offline, the last values
        guard !watchingActive else { Task { await refreshInfo() }; return }
        watchingActive = true
        Task { await refreshInfo() }
        // smoke 16.11 (0.17.0): an invite made while the app runs showed only after a restart or a visit to Settings >
        // Account. Coming back to the app reads /v1/me again, at most every 10 minutes.
        NotificationCenter.default.addObserver(forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated {
                let a = PacenoteAccount.shared
                guard a.signedIn, !a.busy, Date().timeIntervalSince(a.lastInfo) > 600 else { return }
                Task { await a.refreshInfo() }
            }
        }
    }
    private var lastInfo = Date.distantPast

    /// 0.11.0 (smoke shots, `--render-sheet-shots`): the demo account state for the offscreen screens.
    func shotState(session: PacenoteServer.Session?, me: PacenoteServer.Me?, devices: [PacenoteServer.Device] = [],
                   invites: [PacenoteServer.Invite] = [], orgProjects: [String: [PacenoteServer.OrgProject]] = [:]) {
        guard SheetShots.active else { return }
        self.session = session; self.me = me; self.devices = devices; self.invites = invites; self.orgProjects = orgProjects
    }

    static var appVersion: String { Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "dev" }
    static var deviceName: String { Host.current().localizedName ?? "Mac" }

    // MARK: sign-in

    func startSignIn() {
        guard let client = GoogleClientConfig.load() else { signIn = .failed(L("google.err.noClient")); return }
        receiver?.cancel()
        let r = LoopbackReceiver(); receiver = r
        r.okTitle = "You are signed in to Pacenote"
        let state = GoogleOAuth.randomString(16), verifier = GoogleOAuth.randomString(48)
        signIn = .waiting; notice = nil
        r.start({ [weak self] port in
            guard let self else { return }
            guard let port else { self.signIn = .failed(L("google.err.loopback")); return }
            let redirect = "http://127.0.0.1:\(port)"
            self.pendingRedirect = redirect
            NSWorkspace.shared.open(GoogleOAuth.authURL(client: client.clientID, redirect: redirect, scopes: GoogleScopes.signIn,
                                                        state: state, challenge: GoogleOAuth.challenge(verifier), offline: false))
        }, received: { [weak self] target in
            guard let self else { return }
            guard let target else { if self.signIn == .waiting { self.signIn = .idle }; return }
            switch GoogleOAuth.callback(target, state: state) {
            case .code(let code):
                Task { await self.finishSignIn(code: code, verifier: verifier, client: client) }
            case .denied(let e): self.signIn = .failed(e == "access_denied" ? L("google.err.denied") : e)
            case .bad: self.signIn = .failed(L("google.err.state"))
            }
            NSApp?.activate(ignoringOtherApps: true)      // no NSApp in a command-line QA run (--account-test)
        })
    }

    func cancelSignIn() { receiver?.cancel(); signIn = .idle }

    // MARK: 0.19.0 (server 0.11.0, Bohdan 17.11): Google again for this Mac, for the Platform zone in the Console tab

    /// True while the Google confirm runs (the Console tab shows it over the page).
    @Published private(set) var confirmingGoogle = false
    private var confirmReceiver: LoopbackReceiver?

    /// The same Google sign-in as the first one (the system browser, a one-shot server on 127.0.0.1, PKCE, the
    /// signed-in account preselected), but the ID token goes to POST /v1/auth/google/confirm: the server stamps this Mac
    /// as having proved Google now; the session, its tokens and everything else stay. nil when done, else the reason.
    func confirmGoogle() async -> String? {
        guard signedIn else { return L("account.err.notSignedIn") }
        confirmingGoogle = true; defer { confirmingGoogle = false }
        let got = await googleIDToken(hint: session?.email.isEmpty == false ? session?.email : nil,
                                      okTitle: "Pacenote: Google confirmed, back to the app")
        guard let idToken = got.token else { return got.error }
        do {
            let (d, c) = try await call("POST", "/v1/auth/google/confirm", body: PacenoteServer.googleConfirmBody(idToken: idToken))
            switch c {
            case 204, 200: return nil
            case 403: return L("console.platform.otherAccount")
            default: return PacenoteServer.problem(d, status: c)
            }
        } catch { return error.localizedDescription }
    }

    /// A Google ID token for this app (`openid email profile`, no refresh token): the system browser, a one-shot server
    /// on 127.0.0.1 and PKCE. 0.22.0: shared by confirming Google and connecting Google to a password account.
    private func googleIDToken(hint: String?, okTitle: String) async -> (token: String?, error: String?) {
        guard let client = GoogleClientConfig.load() else { return (nil, L("google.err.noClient")) }
        confirmReceiver?.cancel()
        defer { confirmReceiver = nil }
        let state = GoogleOAuth.randomString(16), verifier = GoogleOAuth.randomString(48)
        let got: (code: String, redirect: String)? = await withCheckedContinuation { (k: CheckedContinuation<(code: String, redirect: String)?, Never>) in
            let r = LoopbackReceiver(); confirmReceiver = r
            r.okTitle = okTitle
            var redirect = "", resumed = false
            let finish: ((code: String, redirect: String)?) -> Void = { v in if !resumed { resumed = true; k.resume(returning: v) } }
            r.start({ port in
                guard let port else { finish(nil); return }
                redirect = "http://127.0.0.1:\(port)"
                NSWorkspace.shared.open(GoogleOAuth.authURL(client: client.clientID, redirect: redirect, scopes: GoogleScopes.signIn,
                                                            state: state, challenge: GoogleOAuth.challenge(verifier), hint: hint, offline: false))
            }, received: { target in
                NSApp?.activate(ignoringOtherApps: true)
                guard let target, case .code(let code) = GoogleOAuth.callback(target, state: state) else { finish(nil); return }
                finish((code, redirect))
            })
        }
        guard let got else { return (nil, L("console.platform.cancelled")) }
        do {
            let o = try await GoogleService.shared.tokenCall(["grant_type": "authorization_code", "code": got.code, "code_verifier": verifier,
                                                              "redirect_uri": got.redirect, "client_id": client.clientID,
                                                              "client_secret": client.clientSecret])
            guard let idToken = o["id_token"] as? String else { return (nil, L("console.platform.noToken")) }
            return (idToken, nil)
        } catch { return (nil, error.localizedDescription) }
    }

    func cancelConfirmGoogle() { confirmReceiver?.cancel() }

    private func finishSignIn(code: String, verifier: String, client: GoogleClient) async {
        do {
            let o = try await GoogleService.shared.tokenCall(["grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                                                              "redirect_uri": pendingRedirect, "client_id": client.clientID,
                                                              "client_secret": client.clientSecret])
            guard let idToken = o["id_token"] as? String else { throw PacenoteAccountError.server(0, "no ID token from Google") }
            // the Google access token of this exchange is not kept: Pacenote needs nothing from Google here
            let body = PacenoteServer.signInBody(idToken: idToken, deviceName: Self.deviceName, appVersion: Self.appVersion,
                                                 machine: AnalyticsTracker.machineID)
            let (d, code) = try await raw("POST", "/v1/auth/google", body: body, token: nil)
            let email = GoogleOAuth.email(idToken: idToken) ?? ""
            if code == 409 {
                // 0.22.0 (B13, D48.6): nothing is merged silently
                let p = PacenoteServer.authProblem(d, status: code)
                if p.type == "link_required", !p.linkID.isEmpty {
                    pendingLink = PendingLink(id: p.linkID, email: email, expires: Date().addingTimeInterval(Double(p.expiresIn ?? 600)))
                    signIn = .idle
                    AnalyticsTracker.shared.track("signin_failed", ["reason": "link_required"])
                    return
                }
                throw failure(p, .google)
            }
            guard code == 200, let t = PacenoteServer.tokens(json(d)) else { throw PacenoteAccountError.server(code, PacenoteServer.problem(d, status: code)) }
            try await adopt(t, email: email, method: "google")
        } catch {
            signIn = .failed(error.localizedDescription)
        }
    }

    // MARK: account, devices

    func refreshInfo() async {
        if SheetShots.active { return }      // 0.11.0 (smoke shots): no network with the demo session
        guard signedIn else { return }
        busy = true; defer { busy = false }
        lastInfo = Date()
        do {
            let (md, mc) = try await call("GET", "/v1/me")
            guard mc == 200, let m = PacenoteServer.me(json(md)) else { throw PacenoteAccountError.server(mc, PacenoteServer.problem(md, status: mc)) }
            let before = me.map { Set($0.orgs.map(\.id)) }
            let policiesBefore = me.map(Self.analysisPolicies)
            me = m
            saveAnalysisSnapshot(m)                     // PB-15 A13: the call analysis block for an offline Mac
            EntitlementsStore.shared.meLoaded(m)        // 0.18.0 (B3): a changed entitlements_etag asks again
            if let b = before, b != Set(m.orgs.map(\.id)) { NotificationCenter.default.post(name: Self.orgsChanged, object: nil) }
            // PB-15 A15 (6.5): a changed lead-view policy or epoch sends or removes the calls' analysis parts
            else if let p = policiesBefore, p != Self.analysisPolicies(m) { NotificationCenter.default.post(name: Self.analysisPolicyChanged, object: nil) }
            if m.pendingInvites > 0 { await loadInvites() } else { invites = [] }
            askTwoFactorIfNeeded(m)
            if var s = session, s.name != m.name || (s.email != m.email && !m.email.isEmpty) {
                s.name = m.name; s.email = m.email; session = s; _ = store.set(.pacenoteSession, s.encoded())
            }
            CompanyPlaybookSync.shared.syncAll()     // PB-118: the organizations' Company playbooks, in the background
            let (dd, dc) = try await call("GET", "/v1/devices")
            guard dc == 200 else { throw PacenoteAccountError.server(dc, PacenoteServer.problem(dd, status: dc)) }
            devices = PacenoteServer.devices(((try? JSONSerialization.jsonObject(with: dd)) as? [[String: Any]]) ?? [])
            problem = nil
        } catch PacenoteAccountError.notSignedIn {
            // the session ended on the server (forgotten in accessToken)
        } catch { problem = error.localizedDescription }
    }

    /// Signs this Mac out (or every device). Forgets the session here even if the server cannot be reached.
    func signOut(everywhere: Bool) async {
        busy = true; defer { busy = false }
        AnalyticsTracker.shared.track("sign_out")      // 0.19.0 (S4)
        await AnalyticsTracker.shared.signingOut()       // review 17.11: this account's events go now or never
        await TeamCalendarSync.shared.signingOut()       // PB-115: the lead stops seeing this account's shared events
        await PhoneCalendarSync.shared.signingOut()      // PB-29: the phone stops showing this account's events
        var reached = false
        if signedIn {
            let body = try? JSONSerialization.data(withJSONObject: ["everywhere": everywhere])
            if let r = try? await call("POST", "/v1/auth/logout", body: body) { reached = r.1 == 204 }
        }
        forget()
        notice = L(reached ? (everywhere ? "account.notice.outEverywhere" : "account.notice.out") : "account.notice.outLocal")
    }

    /// PB-189: the full reset. Signs out here, then removes every Pacenote item from the Keychain (all accounts).
    /// Returns the key names that were removed (never values).
    func removeAllKeys() async -> [String] {
        await signOut(everywhere: false)
        let st = store
        return await Task.detached { st.removeEverything() }.value
    }

    /// Signs one device out; this Mac too, then the session here ends.
    func revoke(_ d: PacenoteServer.Device) async {
        busy = true; defer { busy = false }
        do {
            let (b, c) = try await call("DELETE", "/v1/devices/\(d.id)")
            guard c == 204 || c == 404 else { throw PacenoteAccountError.server(c, PacenoteServer.problem(b, status: c)) }
            if d.current { forget(); notice = L("account.notice.out"); return }
            devices.removeAll { $0.id == d.id }
            problem = nil
        } catch { problem = error.localizedDescription }
    }

    /// DELETE /v1/me: the server destroys this person's content key at once and purges the rows within 30 days.
    /// The Mac and Google Drive are not touched. Returns whether the server accepted it.
    @discardableResult
    func deleteServerData() async -> Bool {
        busy = true; defer { busy = false }
        do {
            let (b, c) = try await call("DELETE", "/v1/me", headers: ["Idempotency-Key": UUID().uuidString])
            guard c == 202 else { throw PacenoteAccountError.server(c, PacenoteServer.problem(b, status: c)) }
            forget()
            notice = L("account.notice.deleted")
            return true
        } catch { problem = error.localizedDescription; return false }
    }

    /// 0.12.1 (B8): GET /v1/export, the zip of everything of mine on the server (export.json and one .md per call).
    func exportData() async throws -> Data {
        let (b, c) = try await call("GET", "/v1/export")
        guard c == 200 else { throw PacenoteAccountError.server(c, PacenoteServer.problem(b, status: c)) }
        return b
    }

    // MARK: 0.17.0 (B6b): organizations

    private var meLoad: Task<Void, Never>?
    /// The account's organizations, loaded once when not known yet (the call sync needs them to pick a call's
    /// organization right after launch).
    func meNow() async -> PacenoteServer.Me? {
        if let m = me { return m }
        guard signedIn else { return nil }
        if let t = meLoad { await t.value; return me }
        let t = Task { @MainActor in await self.refreshInfo() }
        meLoad = t
        await t.value
        meLoad = nil
        return me
    }

    /// GET /v1/invites: the open invites to my confirmed email. True when a readable list came (PB-14: an invite
    /// link says "no longer open" only then).
    @discardableResult
    func loadInvites() async -> Bool {
        guard signedIn else { return false }
        do {
            let (d, c) = try await call("GET", "/v1/invites")
            guard c == 200 else { return false }
            let list = PacenoteServer.inviteList(d)
            invites = PacenoteServer.invites(list ?? [])
            return list != nil
        } catch { return false }
    }

    /// PB-14: an invitation email's Accept (`pacenote://invite/<id>`) opened the app: the open invites are loaded fresh.
    /// Returns the i18n key of "no longer open" when the invite is not among them (the caller shows it on Home), nil
    /// when it is there or the list did not come (the caller opens Settings > Account). Joining stays a click in the app.
    func inviteLinkProblem(_ id: String) async -> String? {
        let loaded = await loadInvites()
        let key = InviteLink.problem(id: id, open: invites.map(\.id), loaded: loaded)
        if key == nil, loaded { inviteProblem = nil }
        AppLog.app("invite link: \(key != nil ? "not open" : loaded ? "shown" : "invites not loaded")")
        return key
    }

    /// Accepts an invite; by default the organization also becomes where new calls go. Returns the message to show,
    /// nil when joined.
    @discardableResult
    func accept(_ i: PacenoteServer.Invite, makeDefault: Bool) async -> String? {
        busy = true; defer { busy = false }
        do {
            let (_, c) = try await call("POST", "/v1/invites/\(i.id)/accept", body: PacenoteServer.acceptBody(makeDefault: makeDefault))
            if let key = PacenoteServer.acceptProblem(status: c) {
                if c == 404 || c == 410 { invites.removeAll { $0.id == i.id } }
                inviteProblem = L(key, ["org": i.orgName, "code": String(c)])
                return inviteProblem
            }
            invites.removeAll { $0.id == i.id }
            inviteProblem = nil
            notice = L("org.invite.joined", ["org": i.orgName])
            await refreshInfo()
            NotificationCenter.default.post(name: Self.orgsChanged, object: nil)
            return nil
        } catch { inviteProblem = error.localizedDescription; return inviteProblem }
    }

    func decline(_ i: PacenoteServer.Invite) async {
        busy = true; defer { busy = false }
        do {
            let (_, c) = try await call("POST", "/v1/invites/\(i.id)/decline")
            if [204, 200, 404, 410].contains(c) { invites.removeAll { $0.id == i.id }; inviteProblem = nil }
            else { inviteProblem = L("org.invite.err.other", ["code": String(c)]) }
        } catch { inviteProblem = error.localizedDescription }
    }

    /// PATCH /v1/me: where new calls go from now on (calls already made stay where they are).
    func setDefaultOrg(_ orgID: String) async {
        guard let m = me, m.org(orgID) != nil else { return }
        busy = true; defer { busy = false }
        do {
            let (d, c) = try await call("PATCH", "/v1/me", body: PacenoteServer.defaultOrgBody(orgID, me: m))
            guard c == 200 || c == 204 else { throw PacenoteAccountError.server(c, PacenoteServer.problem(d, status: c)) }
            me?.defaultOrgID = orgID
            problem = nil
        } catch { problem = error.localizedDescription }
    }

    /// GET /v1/orgs/{id}/projects: the organization projects I am on (only where flags.org_projects).
    func loadOrgProjects(_ orgID: String) async {
        guard signedIn, me?.org(orgID)?.orgProjects == true else { return }
        do {
            let (d, c) = try await call("GET", "/v1/orgs/\(orgID)/projects")
            guard c == 200 else { return }
            orgProjects[orgID] = PacenoteServer.orgProjects(((try? JSONSerialization.jsonObject(with: d)) as? [[String: Any]]) ?? [],
                                                            me: me?.userID ?? "")
        } catch {}
    }

    /// QA (`--account-test`): drops the access token so the next request refreshes.
    func expireAccessForTest() { access = nil }

    private func forget() {
        refreshing?.cancel(); refreshing = nil
        access = nil; session = nil; me = nil; devices = []; problem = nil; invites = []; orgProjects = [:]
        pendingTwoFactor = nil; lockedSession = nil; twoFactorAsk = .none; twoFactorAsked = false
        twoFactorGate = false; afterTwoFactor = nil; unlockAsked = nil
        _ = store.remove(.pacenoteSession)
        saveAnalysisSnapshot(nil)                       // PB-15 A13: no organization's analysis block stays after sign-out
        EntitlementsStore.shared.signedOut()
        CompanyPlaybookSync.shared.signedOut()      // PB-118: no organization's playbook stays after sign-out
        NotificationCenter.default.post(name: Self.sessionChanged, object: nil)     // 0.22.0 (D50): back to the sign-in screen
    }

    // MARK: 0.22.0 (B13, D48): email and password

    /// A sign-in error as the interface shows it, with the server's answer when there was one.
    struct AuthFailure: LocalizedError {
        var problem: PacenoteServer.AuthProblem?
        var text: String
        var errorDescription: String? { text }
    }

    private var uiLang: String { L10n.lang }
    private var device: [String: Any] {
        PacenoteServer.deviceInfo(deviceName: Self.deviceName, appVersion: Self.appVersion, machine: AnalyticsTracker.machineID)
    }

    /// The text for a server answer; `email` fills {email}. Unknown answers fall back to the generic server line.
    func failure(_ p: PacenoteServer.AuthProblem, _ ctx: PacenoteServer.AuthContext, email: String = "") -> AuthFailure {
        AnalyticsTracker.shared.track("signin_failed", ["reason": PacenoteServer.failureCode(p)])
        if let m = PacenoteServer.authMessage(p, context: ctx) {
            var a = m.args; a["email"] = email
            return AuthFailure(problem: p, text: L(m.key, a))
        }
        return AuthFailure(problem: p, text: L("account.err.server", ["code": String(p.status), "msg": p.detail.isEmpty ? "HTTP \(p.status)" : p.detail]))
    }

    /// One anonymous request of the sign-in routes; a network failure becomes an AuthFailure without a problem.
    private func authCall(_ method: String, _ path: String, body: Data?) async throws -> (Data, Int, [String: String]) {
        do { return try await rawFull(method, path, body: body, token: nil) }
        catch {
            AnalyticsTracker.shared.track("signin_failed", ["reason": "network"])
            throw AuthFailure(problem: nil, text: error.localizedDescription)
        }
    }
    private func problemOf(_ r: (Data, Int, [String: String])) -> PacenoteServer.AuthProblem {
        PacenoteServer.authProblem(r.0, status: r.1, retryAfter: r.2["retry-after"])
    }

    /// GET /v1/auth/methods. No answer (offline, a server before 0.13.0) keeps Google only.
    func loadMethods() async {
        if SheetShots.active { return }
        guard let r = try? await rawFull("GET", "/v1/auth/methods", body: nil, token: nil) else {
            serverReachable = false; methods = PacenoteServer.authMethods(nil); return
        }
        serverReachable = true
        methods = PacenoteServer.authMethods(r.1 == 200 ? json(r.0) : nil)
    }

    /// Takes a token pair: the session goes to the Keychain, the access token to memory, then /v1/me.
    private func adopt(_ t: PacenoteServer.Tokens, email: String, method: String, newAccount: Bool = false) async throws {
        let s = PacenoteServer.Session(refreshToken: t.refresh, refreshExpires: t.refreshExpires, email: email, name: "")
        // PB-189: the keys follow the account. Another account's keys on this Mac are never used unless the person says so.
        if let uid = PacenoteServer.accessIdentity(t.access)?.user, let other = store.signIn(account: uid) {
            if KeyScopePrompt.useOtherKeys() { _ = store.useKeys(from: other) }
        }
        guard store.set(.pacenoteSession, s.encoded()) else { throw PacenoteAccountError.server(0, L("account.err.keychain")) }
        session = s
        access = (t.access, t.accessExpires)
        noteIdentity(t.access)
        signIn = .idle; problem = nil; notice = nil; pendingLink = nil; pendingTwoFactor = nil; lockedSession = nil
        NotificationCenter.default.post(name: Self.sessionChanged, object: nil)
        await refreshInfo()
        var ev: [String: Any] = ["method": method]
        if newAccount { ev["new_account"] = true }
        AnalyticsTracker.shared.track("sign_in", ev)      // 0.19.0 (S4)
        Task { await AnalyticsTracker.shared.flush(why: "sign_in", force: true) }
    }
    private func adoptAnswer(_ r: (Data, Int, [String: String]), email: String, method: String, newAccount: Bool = false,
                             ctx: PacenoteServer.AuthContext, after: (@MainActor () -> Void)? = nil) async throws {
        // PB-12: the password was right, the account wants its second step (any password route: sign-in, reset, link);
        // what the route does after signing in (events, notice) waits for the code
        if let c = TwoFactor.challenge(r.0, status: r.1, email: email) {
            pendingTwoFactor = c; twoFactorMethod = method; afterTwoFactor = after
            throw AuthFailure(problem: PacenoteServer.AuthProblem(status: r.1, type: "two_factor_required"), text: "")
        }
        guard r.1 == 200, let t = PacenoteServer.tokens(json(r.0)) else { throw failure(problemOf(r), ctx, email: email) }
        try await adopt(t, email: PacenoteServer.cleanEmail(email), method: method, newAccount: newAccount)
        after?()
    }

    /// POST /v1/auth/email/login.
    func signInEmail(email: String, password: String) async throws {
        let r = try await authCall("POST", "/v1/auth/email/login", body: PacenoteServer.loginBody(email: email, password: password, device: device))
        try await adoptAnswer(r, email: email, method: "password", ctx: .signIn)
    }

    /// POST /v1/auth/email/register: the code goes to the address (or a hint, when it has an account already).
    func register(email: String, password: String, name: String) async throws -> PacenoteServer.CodeStarted {
        let r = try await authCall("POST", "/v1/auth/email/register",
                                   body: PacenoteServer.registerBody(email: email, password: password, name: name, locale: uiLang))
        guard r.1 == 202, let c = PacenoteServer.codeStarted(json(r.0)) else { throw failure(problemOf(r), .signUp, email: PacenoteServer.cleanEmail(email)) }
        AnalyticsTracker.shared.track("signup_started")
        return c
    }

    /// POST /v1/auth/email/verify: the account exists now and this Mac is signed in.
    func verify(signupID: String, code: String, email: String) async throws {
        let r = try await authCall("POST", "/v1/auth/email/verify", body: PacenoteServer.verifyBody(signupID: signupID, code: code, device: device))
        try await adoptAnswer(r, email: email, method: "password", newAccount: true, ctx: .code)
    }

    /// POST /v1/auth/email/resend (registration or reset). The previous code stops working.
    func resend(signupID: String? = nil, resetID: String? = nil) async throws {
        let r = try await authCall("POST", "/v1/auth/email/resend", body: PacenoteServer.resendBody(signupID: signupID, resetID: resetID))
        guard r.1 == 202 || r.1 == 200 else { throw failure(problemOf(r), .code) }
    }

    /// POST /v1/auth/password/forgot: always 202 with a reset id, whether or not the address has an account.
    func forgot(email: String) async throws -> PacenoteServer.CodeStarted {
        let r = try await authCall("POST", "/v1/auth/password/forgot", body: PacenoteServer.forgotBody(email: email, locale: uiLang))
        guard r.1 == 202, let c = PacenoteServer.codeStarted(json(r.0)) else { throw failure(problemOf(r), .reset, email: PacenoteServer.cleanEmail(email)) }
        return c
    }

    /// POST /v1/auth/password/reset: every other session ends; this Mac signs in with the new password.
    func reset(resetID: String, code: String, newPassword: String, email: String) async throws {
        let r = try await authCall("POST", "/v1/auth/password/reset",
                                   body: PacenoteServer.resetBody(resetID: resetID, code: code, newPassword: newPassword, device: device))
        try await adoptAnswer(r, email: email, method: "password", ctx: .reset) {
            AnalyticsTracker.shared.track("password_reset_done")
            PacenoteAccount.shared.notice = L("auth.reset.done")
        }
    }

    /// POST /v1/auth/google/link after `link_required`: the password joins Google to the account and signs in.
    func linkGoogle(password: String) async throws {
        guard let l = pendingLink else { throw AuthFailure(problem: nil, text: L("auth.err.linkExpired")) }
        guard l.expires > Date() else { pendingLink = nil; throw AuthFailure(problem: nil, text: L("auth.err.linkExpired")) }
        let r = try await authCall("POST", "/v1/auth/google/link", body: PacenoteServer.linkBody(linkID: l.id, password: password, device: device))
        if r.1 == 410 { pendingLink = nil }
        try await adoptAnswer(r, email: l.email, method: "google", ctx: .link) {
            AnalyticsTracker.shared.track("signin_method_changed", ["method": "google", "added": true])
        }
    }

    func cancelLink() { pendingLink = nil }

    // MARK: PB-12: two-factor sign-in

    private var twoFactorMethod = "password"

    /// The text for a two-factor answer: its own texts first, then the general sign-in ones.
    func twoFactorFailure(_ p: PacenoteServer.AuthProblem, _ ctx: PacenoteServer.AuthContext) -> AuthFailure {
        if let k = TwoFactor.messageKey(p, settings: ctx == .methods) {
            if ctx != .methods { AnalyticsTracker.shared.track("signin_failed", ["reason": PacenoteServer.failureCode(p)]) }
            return AuthFailure(problem: p, text: L(k, ["n": String(p.attemptsLeft ?? 0)]))
        }
        return failure(p, ctx, email: session?.email ?? pendingTwoFactor?.email ?? "")
    }

    /// POST /v1/auth/two-factor/verify: the code from the app or a recovery code finishes the sign-in. Same limits as
    /// the password (the server counts both); a challenge that ran out sends the person back to the password.
    func verifyTwoFactor(_ proof: TwoFactor.Proof) async throws {
        guard let c = pendingTwoFactor, c.expires > Date() else {
            pendingTwoFactor = nil
            throw AuthFailure(problem: PacenoteServer.AuthProblem(status: 410, type: "challenge_expired"), text: L("auth.2fa.err.expired"))
        }
        let r = try await authCall("POST", TwoFactor.verifyPath, body: TwoFactor.verifyBody(challengeID: c.id, proof: proof))
        guard r.1 == 200, let t = PacenoteServer.tokens(json(r.0)) else {
            let p = problemOf(r)
            // a challenge that ran out, or whose attempts are spent, needs the password again
            if TwoFactor.backToPassword(p) { pendingTwoFactor = nil; afterTwoFactor = nil }
            throw twoFactorFailure(p, .code)
        }
        let after = afterTwoFactor
        afterTwoFactor = nil
        try await adopt(t, email: c.email, method: twoFactorMethod)
        after?()      // a reset or a Google link that ended with the code: its events and notice now
    }

    func cancelTwoFactor() { pendingTwoFactor = nil; afterTwoFactor = nil }

    /// An authorized two-factor call: the JSON answer, or the server's problem as an AuthFailure.
    private func twoFactorCall(_ method: String, _ path: String, body: Data?) async throws -> [String: Any] {
        let r: (Data, Int)
        do { r = try await call(method, path, body: body) }
        catch PacenoteAccountError.notSignedIn { throw AuthFailure(problem: nil, text: L("account.err.notSignedIn")) }
        catch { throw AuthFailure(problem: nil, text: error.localizedDescription) }
        guard r.1 == 200 || r.1 == 201 || r.1 == 204 else { throw twoFactorFailure(PacenoteServer.authProblem(r.0, status: r.1), .methods) }
        return json(r.0)
    }

    /// A new secret: the first time without proof, a replacement with a current code or a recovery code. The old
    /// secret keeps working until the new one is confirmed (the server swaps them on confirm).
    func twoFactorSetup(proof: TwoFactor.Proof?) async throws -> TwoFactor.Setup {
        let o = try await twoFactorCall("POST", TwoFactor.setupPath, body: proof.map(TwoFactor.proofBody) ?? Data("{}".utf8))
        guard let s = TwoFactor.setup(o, account: session?.email ?? me?.email ?? "") else {
            throw AuthFailure(problem: nil, text: L("account.err.server", ["code": "200", "msg": "setup"]))
        }
        return s
    }

    /// The first good code from the new secret: two-factor is on (or the new phone replaces the old one). The
    /// recovery codes come back the first time only.
    func twoFactorConfirm(setupID: String, code: String) async throws -> [String] {
        let o = try await twoFactorCall("POST", TwoFactor.confirmPath, body: TwoFactor.confirmBody(setupID: setupID, code: code))
        twoFactorAsk = .none
        await refreshInfo()
        return TwoFactor.recoveryCodes(o)
    }

    /// A new set of 10 recovery codes; the old set stops working.
    func twoFactorRegenerate(proof: TwoFactor.Proof) async throws -> [String] {
        let o = try await twoFactorCall("POST", TwoFactor.recoveryPath, body: TwoFactor.proofBody(proof))
        await refreshInfo()
        return TwoFactor.recoveryCodes(o)
    }

    /// Turns two-factor sign-in off (a current code or a recovery code; not while an organization requires it).
    func twoFactorDisable(proof: TwoFactor.Proof) async throws {
        _ = try await twoFactorCall("DELETE", TwoFactor.disablePath, body: TwoFactor.proofBody(proof))
        await refreshInfo()
    }

    /// After a /v1/me read: an organization's requirement turns the setup gate on (the app routes to it, never during a
    /// call: the gate waits for the call to end); an offer after a support reset opens Settings > Account once per
    /// launch, never during a call.
    private func askTwoFactorIfNeeded(_ m: PacenoteServer.Me) {
        let p = TwoFactor.prompt(m.auth?.twoFactor)
        if p == .required { requireTwoFactorSetup() }
        guard p == .offer else { twoFactorAsk = .none; return }
        guard TwoFactor.opensSettings(p, alreadyAsked: twoFactorAsked, callLive: UpdateService.callIsLive) else { return }
        twoFactorAsked = true
        twoFactorAsk = p
        SettingsWindow.show(tab: "account")
    }

    /// The requirement from /v1/me or a 403 `two_factor_enrollment_required`: the gate goes on and the app routes.
    func requireTwoFactorSetup() {
        guard signedIn, !SheetShots.active else { return }
        let held = TwoFactor.gateHeld(twoFactorGate, prompt: .required)
        guard held != twoFactorGate else { return }
        twoFactorGate = held
        NotificationCenter.default.post(name: Self.sessionChanged, object: nil)
    }

    /// The setup on the gate was closed: with two-factor sign-in on (or no longer required) the app opens; otherwise
    /// the setup starts again.
    func leaveTwoFactorGate() async {
        await refreshInfo()
        guard TwoFactor.gateRelease(me?.auth?.twoFactor) else { twoFactorGateRound += 1; return }
        twoFactorGate = false
        NotificationCenter.default.post(name: Self.sessionChanged, object: nil)
    }

    // MARK: PB-12 (acceptance 9): Touch ID or the Mac password before the saved session is used

    /// The sign-in screen asks by itself once per locked session; after that only the Unlock button asks.
    func unlockOnce() {
        guard let s = lockedSession, unlockAsked != s else { return }
        unlockAsked = s
        unlock()
    }

    /// Unlocks the session read at start. Cancel keeps the sign-in screen (signing in again always works).
    func unlock() {
        guard let s = lockedSession else { return }
        unlockProblem = nil
        let ctx = LAContext()
        ctx.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: L("auth.lock.reason")) { ok, err in
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    let a = PacenoteAccount.shared
                    guard a.lockedSession == s else { return }
                    guard ok else {
                        let cancelled = (err as? LAError)?.code == .userCancel || (err as? LAError)?.code == .appCancel
                        a.unlockProblem = cancelled ? nil : (err?.localizedDescription ?? "")
                        return
                    }
                    a.lockedSession = nil
                    a.start(s)
                    NotificationCenter.default.post(name: Self.sessionChanged, object: nil)
                }
            }
        }
    }

    /// Turns the lock on or off after Touch ID or the Mac password confirms it is the owner of this Mac.
    func setSignInLock(_ on: Bool) async -> String? {
        let ctx = LAContext()
        var err: NSError?
        guard ctx.canEvaluatePolicy(.deviceOwnerAuthentication, error: &err) else { return err?.localizedDescription ?? L("account.lock.unavailable") }
        do { _ = try await ctx.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: L("auth.lock.reason")) }
        catch { return (error as? LAError)?.code == .userCancel ? nil : error.localizedDescription }
        let st = store
        let ok = await Task.detached { on ? st.set(.signInLock, "1") : st.remove(.signInLock) }.value
        guard ok else { return L("account.err.keychain") }
        signInLock = on
        return nil
    }

    // Sign-in methods in Settings > Account (signed in). A wrong current password is 403, not 401: the session stays.

    private func meCall(_ method: String, _ path: String, body: Data?) async throws -> PacenoteServer.AuthProblem? {
        let r: (Data, Int)
        do { r = try await call(method, path, body: body) }
        catch PacenoteAccountError.notSignedIn { throw AuthFailure(problem: nil, text: L("account.err.notSignedIn")) }
        catch { throw AuthFailure(problem: nil, text: error.localizedDescription) }
        return r.1 == 204 || r.1 == 200 ? nil : PacenoteServer.authProblem(r.0, status: r.1)
    }

    /// Runs a change that may want Google confirmed on this Mac first (`google_reauth`): confirms once, then retries.
    private func withGoogleIfAsked(_ method: String, _ path: String, body: Data?) async throws {
        var p = try await meCall(method, path, body: body)
        if p?.type == "google_reauth" {
            if let e = await confirmGoogle() { throw AuthFailure(problem: p, text: e) }
            p = try await meCall(method, path, body: body)
        }
        if let p { throw failure(p, .methods, email: session?.email ?? "") }
    }

    /// PUT /v1/me/password. With `current` it is a change; without it (a Google account adds a password) Google is
    /// confirmed in the browser first. Other devices are signed out by the server; this Mac stays.
    func setPassword(current: String?, new: String) async throws {
        let adding = me?.auth?.password != true
        if current == nil, let e = await confirmGoogle() { throw AuthFailure(problem: nil, text: e) }
        try await withGoogleIfAsked("PUT", "/v1/me/password", body: PacenoteServer.setPasswordBody(current: current, new: new))
        if adding { AnalyticsTracker.shared.track("signin_method_changed", ["method": "password", "added": true]) }
        notice = L(adding ? "account.methods.added" : "account.methods.changed")
        await refreshInfo()
    }

    /// DELETE /v1/me/password: Google must be confirmed on this Mac.
    func removePassword() async throws {
        if let e = await confirmGoogle() { throw AuthFailure(problem: nil, text: e) }
        try await withGoogleIfAsked("DELETE", "/v1/me/password", body: nil)
        AnalyticsTracker.shared.track("signin_method_changed", ["method": "password", "added": false])
        notice = nil
        await refreshInfo()
    }

    /// PUT /v1/me/google: a Google account with the same verified email, plus the current password.
    func connectGoogle(currentPassword: String) async throws {
        let got = await googleIDToken(hint: session?.email.isEmpty == false ? session?.email : nil, okTitle: "Pacenote: Google connected, back to the app")
        guard let idToken = got.token else { throw AuthFailure(problem: nil, text: got.error ?? "") }
        if let p = try await meCall("PUT", "/v1/me/google", body: PacenoteServer.connectGoogleBody(idToken: idToken, currentPassword: currentPassword)) {
            throw failure(p, .methods, email: session?.email ?? "")
        }
        AnalyticsTracker.shared.track("signin_method_changed", ["method": "google", "added": true])
        await refreshInfo()
    }

    /// DELETE /v1/me/google: the current password keeps the account; Google accounts in Integrations are not touched.
    func disconnectGoogle(currentPassword: String) async throws {
        if let p = try await meCall("DELETE", "/v1/me/google", body: PacenoteServer.currentPasswordBody(currentPassword)) {
            throw failure(p, .methods, email: session?.email ?? "")
        }
        AnalyticsTracker.shared.track("signin_method_changed", ["method": "google", "added": false])
        await refreshInfo()
    }

    // MARK: tokens and requests

    /// 0.18.0 (B3): who and which Mac this session is (from the access token), kept with the session so a cached
    /// entitlements record can be checked offline. Written only when it changes.
    private func noteIdentity(_ token: String) {
        guard var s = session, let id = PacenoteServer.accessIdentity(token), s.userID != id.user || s.deviceID != id.device else { return }
        s.userID = id.user; s.deviceID = id.device
        if SecretStore.scopeState.active == nil { _ = store.signIn(account: id.user) }     // PB-189: a session saved before this
        _ = store.set(.pacenoteSession, s.encoded())
        session = s
        EntitlementsStore.shared.reload()
    }

    func accessToken() async throws -> String {
        if let a = access, a.expires > Date() { return a.token }
        if let r = refreshing { return try await r.value }
        guard let s = session else { throw PacenoteAccountError.notSignedIn }
        let task = Task<String, Error> { @MainActor in
            defer { self.refreshing = nil }
            let body = try JSONSerialization.data(withJSONObject: ["refresh_token": s.refreshToken])
            let (d, c) = try await self.raw("POST", "/v1/auth/refresh", body: body, token: nil)
            if c == 200, let t = PacenoteServer.tokens(json(d)) {
                // the old refresh token is dead from now on: keep the new one before anything else
                var n = s; n.refreshToken = t.refresh; n.refreshExpires = t.refreshExpires
                _ = self.store.set(.pacenoteSession, n.encoded())
                if self.session != nil { self.session = n }
                self.access = (t.access, t.accessExpires)
                self.noteIdentity(t.access)
                return t.access
            }
            if PacenoteServer.refreshEndsSession(status: c) {
                self.forget()
                self.notice = L("account.notice.ended")
                throw PacenoteAccountError.notSignedIn
            }
            throw PacenoteAccountError.server(c, PacenoteServer.problem(d, status: c))
        }
        refreshing = task
        return try await task.value
    }

    /// 0.12.0 (B8b): an authorized JSON request for the call sync (CallSyncService).
    func api(_ method: String, _ path: String, body: Data? = nil) async throws -> (Data, Int) {
        try await call(method, path, body: body)
    }

    /// 0.17.0 (contract 9): with headers (`If-Match` on the organization project card).
    func api(_ method: String, _ path: String, body: Data? = nil, headers: [String: String]) async throws -> (Data, Int) {
        try await call(method, path, body: body, headers: headers)
    }

    /// 0.18.0 (B3): with the answer's headers (`ETag` of /v1/entitlements and /v1/catalog).
    func apiWithHeaders(_ method: String, _ path: String, headers: [String: String] = [:]) async throws -> (Data, Int, [String: String]) {
        var r = try await rawFull(method, path, body: nil, token: try await accessToken(), headers: headers)
        if r.1 == 401 { access = nil; r = try await rawFull(method, path, body: nil, token: try await accessToken(), headers: headers) }
        return r
    }

    /// PB-164 (fix round 6): the call sync's request. `allowed` is asked after the token and before each send, also
    /// before the retry after a 401, so a Private or Don't sync change made while the token refreshed stops it.
    /// Throws `.held` when `allowed` said no (nothing more was sent).
    func api(_ method: String, _ path: String, body: Data? = nil, allowed: @escaping @MainActor () async -> Bool) async throws -> (Data, Int) {
        guard let r = try await CallSync.authorizedSend(token: { try await self.accessToken() }, dropToken: { self.access = nil },
                                                        allowed: allowed,
                                                        send: { try await self.raw(method, path, body: body, token: $0) }) else {
            throw PacenoteAccountError.held
        }
        return r
    }

    /// PB-15 A15: the call sync's request with the answer's headers (the `ETag` of a DELETE of the analysis part), gated
    /// like `api(_:_:body:allowed:)`.
    func apiWithHeaders(_ method: String, _ path: String, body: Data? = nil,
                        allowed: @escaping @MainActor () async -> Bool) async throws -> (Data, Int, [String: String]) {
        guard let r = try await CallSync.authorizedSend(token: { try await self.accessToken() }, dropToken: { self.access = nil },
                                                        allowed: allowed,
                                                        send: { tok -> ((Data, [String: String]), Int) in
                                                            let f = try await self.rawFull(method, path, body: body, token: tok)
                                                            return ((f.0, f.2), f.1)
                                                        }) else {
            throw PacenoteAccountError.held
        }
        return (r.0.0, r.1, r.0.1)
    }

    /// PB-162 T14: the signed-in connection for the app tokens (`AppsTokenServer`); nothing else uses it.
    func appsTokenCall(_ method: String, _ path: String, body: Data?) async throws -> (Data, Int) {
        try await call(method, path, body: body)
    }

    /// PB-385: the access token for the Ask your Mac link process (written to its stdin only) and the seconds it still
    /// lives. `stale`: the server refused the last one, so the cached token is dropped and a fresh one asked for.
    func appsLinkAccess(stale: Bool) async throws -> (token: String, seconds: Double) {
        if stale { access = nil }
        let t = try await accessToken()
        return (t, access.map { $0.expires.timeIntervalSince(ShotDemo.now) } ?? 60)
    }

    /// An authorized request; a 401 on a fresh-looking access token gets one refresh and one retry.
    private func call(_ method: String, _ path: String, body: Data? = nil, headers: [String: String] = [:]) async throws -> (Data, Int) {
        let r = try await raw(method, path, body: body, token: try await accessToken(), headers: headers)
        guard r.1 == 401 else { return r }
        access = nil
        return try await raw(method, path, body: body, token: try await accessToken(), headers: headers)
    }

    private func raw(_ method: String, _ path: String, body: Data?, token: String?, headers: [String: String] = [:]) async throws -> (Data, Int) {
        let r = try await rawFull(method, path, body: body, token: token, headers: headers)
        return (r.0, r.1)
    }

    private func rawFull(_ method: String, _ path: String, body: Data?, token: String?, headers: [String: String] = [:]) async throws -> (Data, Int, [String: String]) {
        // 0.17.0: a query ("?org_id=") stays a query, not a part of the path
        let parts = path.split(separator: "?", maxSplits: 1).map(String.init)
        var url = base.appendingPathComponent(String(parts[0].dropFirst()))
        if parts.count == 2, var comp = URLComponents(url: url, resolvingAgainstBaseURL: false) {
            comp.percentEncodedQuery = parts[1]; url = comp.url ?? url
        }
        var r = URLRequest(url: url)
        r.httpMethod = method
        r.timeoutInterval = 30
        r.setValue("application/json", forHTTPHeaderField: "Accept")
        r.setValue("Pacenote/\(Self.appVersion) (macOS)", forHTTPHeaderField: "User-Agent")
        if let token { r.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        // 0.18.0 (B3, contract 4): plan answers as 403 `type: plan`, quotas as 402 `type: quota`
        r.setValue(Entitlements.problemsHeader.value, forHTTPHeaderField: Entitlements.problemsHeader.name)
        for (k, v) in headers { r.setValue(v, forHTTPHeaderField: k) }
        if let body { r.httpBody = body; r.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        do {
            let (raw0, resp) = try await URLSession.shared.data(for: r)
            let h = resp as? HTTPURLResponse, code = h?.statusCode ?? 0
            // PB-122 (SX3, 8.4): 426 = this app is older than the server accepts; one text in the user's language for every caller
            let d = PacenoteServer.updateRequired(status: code) ? PacenoteServer.updateRequiredBody(text: L("sync.update.required")) : raw0
            // contract 2: any plan or quota answer means the rights changed; ask for them again
            if PacenoteServer.refreshesEntitlements(d, status: code), !path.hasPrefix(Entitlements.entitlementsPath) {
                EntitlementsStore.shared.planAnswer()
            }
            // PB-12: the server enforces an organization's two-factor requirement: the setup gate (idempotent)
            if TwoFactor.enrollmentRequired(d, status: code) { requireTwoFactorSetup() }
            var hs: [String: String] = [:]
            for (k, v) in h?.allHeaderFields ?? [:] { if let k = k as? String, let v = v as? String { hs[k.lowercased()] = v } }
            return (d, code, hs)
        } catch { throw PacenoteAccountError.network(error.localizedDescription) }
    }
}

private func json(_ d: Data) -> [String: Any] { ((try? JSONSerialization.jsonObject(with: d)) as? [String: Any]) ?? [:] }
