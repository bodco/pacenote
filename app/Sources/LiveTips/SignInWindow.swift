import AppKit
import SwiftUI
import LiveTipsCore

// 0.22.0 (B13, D48; D50 Bohdan 18.11): the sign-in screen. Pacenote needs an account, so this window comes before
// onboarding and Home and stays until the person is signed in. Google or email: one form with Sign in / Create account
// (the address stays when switching), the 8-digit code from the email, a password reset, and joining Google to a
// password account after `link_required`. Texts: research/pacenote-b13-copy-and-signin-critique-2026-11-17.md.
// The password lives only in the field and the request; every field is cleared once signed in.

@MainActor
final class SignInModel: ObservableObject {
    enum Step: String { case choose, email, code, resetAsk = "reset", resetCode = "reset_code", link, twoFactor = "two_factor" }
    enum Field: Hashable { case email, password, name, code, newPassword, linkPassword, twoFactor }
    /// The analytics screen: the two-factor step counts as the code step (the catalog's list stays as it is).
    var screenSub: String { step == .resetCode ? "reset" : step == .twoFactor ? "code" : step.rawValue }

    @Published var step: Step = .choose { didSet { if step != oldValue { stepChanged() } } }
    @Published var creating = false
    @Published var email = ""
    @Published var password = ""
    @Published var name = ""
    @Published var code = ""
    @Published var newPassword = ""
    @Published var linkPassword = ""
    /// PB-12: the code from the authenticator app, or a recovery code when `useRecovery`.
    @Published var tfCode = ""
    @Published var useRecovery = false
    @Published var showPassword = false
    @Published var busy = false
    @Published var error: String?
    @Published var errorField: Field?
    @Published var info: String?
    @Published var codeEmail = ""
    @Published var resendAt: Date?
    @Published var lockedUntil: Date?
    private var signupID = "", resetID = ""
    let acct = PacenoteAccount.shared

    /// Set while the window resets after signing in: the reset is not a screen the person saw.
    var quiet = false

    private func stepChanged() {
        error = nil; errorField = nil; info = nil
        if quiet { return }
        AnalyticsTracker.shared.screen("sign_in", sub: screenSub)
    }

    /// Back to the start; the address stays, every secret goes.
    func restart() {
        password = ""; newPassword = ""; linkPassword = ""; code = ""; signupID = ""; resetID = ""
        tfCode = ""; useRecovery = false; acct.cancelTwoFactor()
        lockedUntil = nil; resendAt = nil; step = .choose
    }
    func clearSecrets() { password = ""; newPassword = ""; linkPassword = ""; code = ""; tfCode = "" }

    private func run(_ field: Field? = nil, _ f: @escaping () async throws -> Void) {
        guard !busy else { return }
        busy = true; error = nil; errorField = nil; info = nil
        Task {
            defer { busy = false }
            do { try await f() }
            catch let e as PacenoteAccount.AuthFailure { handle(e, field) }
            catch { self.error = error.localizedDescription; errorField = nil }
        }
    }

    private func handle(_ e: PacenoteAccount.AuthFailure, _ fallback: Field?) {
        guard let p = e.problem else { error = e.text; errorField = nil; return }
        // PB-12: the password was right; the code from the app comes next (no error, every password field goes)
        if p.type == "two_factor_required" {
            password = ""; newPassword = ""; linkPassword = ""; tfCode = ""; useRecovery = false
            step = .twoFactor; return
        }
        // the two-factor step ran out: back to the password, with the reason
        if step == .twoFactor, acct.pendingTwoFactor == nil {
            tfCode = ""; step = .email; error = e.text; errorField = nil; return
        }
        if p.type == "resend_wait", let w = p.retryAfter { resendAt = Date().addingTimeInterval(Double(w)); return }
        if p.status == 429, p.type != "code_limit", let w = p.retryAfter {
            lockedUntil = Date().addingTimeInterval(Double(w)); error = nil; errorField = nil; return
        }
        error = e.text
        switch p.type {
        case "invalid_email", "undeliverable": errorField = .email
        case "weak_password": errorField = step == .resetCode ? .newPassword : .password
        case "invalid_credentials": errorField = step == .link ? .linkPassword : .password
        case "invalid_code", "code_expired": errorField = step == .twoFactor ? .twoFactor : .code
        default: errorField = fallback
        }
    }

    private func local(_ key: String, _ f: Field, _ args: [String: String] = [:]) { error = L(key, args); errorField = f }
    private func weak(_ reason: String, _ f: Field) {
        let m = PacenoteServer.authMessage(PacenoteServer.AuthProblem(status: 422, type: "weak_password", reason: reason), context: .signUp)
        local(m?.key ?? "auth.err.weak.short", f)
    }
    var locked: Bool { PacenoteServer.secondsLeft(until: lockedUntil) > 0 }

    // MARK: actions

    func google() {
        AnalyticsTracker.shared.track("auth_method_chosen", ["method": "google"])
        acct.startSignIn()
    }
    func chooseEmail() {
        AnalyticsTracker.shared.track("auth_method_chosen", ["method": "password"])
        step = .email
    }

    func submitEmail() {
        guard PacenoteServer.emailLooksValid(email) else { return local("auth.err.emailFormat", .email) }
        if creating {
            if let r = PacenoteServer.passwordProblem(password) { return weak(r, .password) }
            run(.email) { [self] in
                let c = try await acct.register(email: email, password: password, name: name)
                signupID = c.id; codeEmail = PacenoteServer.cleanEmail(email); code = ""
                resendAt = Date().addingTimeInterval(Double(c.resendIn)); password = ""
                step = .code
            }
        } else {
            guard !password.isEmpty else { return local("auth.err.credentials", .password) }
            run(.password) { [self] in try await acct.signInEmail(email: email, password: password) }
        }
    }

    func codeTyped(_ v: String) {
        let f = PacenoteServer.formatCode(v)
        // only the keystroke that completes the code sends it: a 9th digit or the field's end-of-editing set with the
        // same 8 digits must not send a wrong code again and spend an attempt
        let wasComplete = PacenoteServer.codeComplete(code)
        if f != code { code = f }
        if step == .code, !wasComplete, PacenoteServer.codeComplete(f), !busy { verify() }
    }
    func verify() {
        guard PacenoteServer.codeComplete(code) else { return local("auth.code.enter", .code) }
        run(.code) { [self] in try await acct.verify(signupID: signupID, code: code, email: codeEmail) }
    }
    func resend() {
        run(.code) { [self] in
            try await acct.resend(signupID: step == .code ? signupID : nil, resetID: step == .resetCode ? resetID : nil)
            resendAt = Date().addingTimeInterval(60); code = ""; info = L("auth.code.resent")
        }
    }
    func otherEmail() { code = ""; signupID = ""; resendAt = nil; step = .email }

    func forgot() { password = ""; step = .resetAsk }
    func sendReset() {
        guard PacenoteServer.emailLooksValid(email) else { return local("auth.err.emailFormat", .email) }
        run(.email) { [self] in
            let c = try await acct.forgot(email: email)
            resetID = c.id; codeEmail = PacenoteServer.cleanEmail(email); code = ""; newPassword = ""
            resendAt = Date().addingTimeInterval(Double(c.resendIn))
            step = .resetCode
        }
    }
    func submitReset() {
        guard PacenoteServer.codeComplete(code) else { return local("auth.code.enter", .code) }
        if let r = PacenoteServer.passwordProblem(newPassword) { return weak(r, .newPassword) }
        run(.code) { [self] in try await acct.reset(resetID: resetID, code: code, newPassword: newPassword, email: codeEmail) }
    }

    func linkShown() { linkPassword = ""; step = .link }
    func submitLink() {
        guard !linkPassword.isEmpty else { return local("account.methods.wrongPassword", .linkPassword) }
        run(.linkPassword) { [self] in try await acct.linkGoogle(password: linkPassword) }
    }
    func cancelLink() { acct.cancelLink(); restart() }

    // PB-12: two-factor sign-in
    func tfTyped(_ v: String) {
        if useRecovery { if v != tfCode { tfCode = v }; return }
        let f = TwoFactor.formatCode(v)
        // like the email code: only the keystroke that completes the six digits sends them
        let wasComplete = TwoFactor.codeComplete(tfCode)
        if f != tfCode { tfCode = f }
        if step == .twoFactor, !wasComplete, TwoFactor.codeComplete(f), !busy { submitTwoFactor() }
    }
    func submitTwoFactor() {
        let p = TwoFactor.proof(tfCode)
        let isCode: Bool
        if case .code = p { isCode = true } else { isCode = false }
        guard let p, isCode != useRecovery else {
            return local(useRecovery ? "auth.2fa.recovery.field" : "auth.2fa.code.field", .twoFactor)
        }
        run(.twoFactor) { [self] in try await acct.verifyTwoFactor(p) }
    }
    func toggleRecovery() { useRecovery.toggle(); tfCode = ""; error = nil; errorField = nil }
    func linkForgot() { email = acct.pendingLink?.email ?? email; acct.cancelLink(); forgot() }
}

struct SignInView: View {
    @ObservedObject var m: SignInModel
    @ObservedObject private var acct = PacenoteAccount.shared
    @FocusState private var focus: SignInModel.Field?
    let quit: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: PN.Space.x4) {
            if acct.signedIn && acct.twoFactorGate {
                enrollStep       // PB-12: signed in, the organization requires two-factor sign-in
            } else {
            switch m.step {
            case .choose: choose
            case .email: emailForm
            case .code: codeStep
            case .resetAsk: resetAsk
            case .resetCode: resetCode
            case .link: linkStep
            case .twoFactor: twoFactorStep
            }
            }
        }
        .padding(28)
        .frame(width: 420, alignment: .leading)
        .disabled(m.busy)
        .onChange(of: acct.pendingLink) { _, l in if l != nil { m.linkShown() } }
        .onChange(of: m.errorField) { _, f in if let f { focus = f } }
        .onChange(of: m.error) { _, e in
            guard let e else { return }
            NSAccessibility.post(element: NSApp as Any, notification: .announcementRequested,
                                 userInfo: [.announcement: e, .priority: NSAccessibilityPriorityLevel.high.rawValue])
        }
        .onAppear {
            AnalyticsTracker.shared.screen("sign_in", sub: m.screenSub)
            Task { await acct.loadMethods() }
        }
    }

    // MARK: steps

    @ViewBuilder private var choose: some View {
        ServiceHead(title: L("gate.title"), sub: L("gate.intro"))      // PB-9 (R6): the head of the service windows
        if let s = acct.lockedSession {
            // PB-12 (acceptance 9): the saved session waits for Touch ID or the Mac password
            VStack(alignment: .leading, spacing: PN.Space.x2) {
                Button(action: acct.unlock) {
                    Label(L("auth.lock.unlock", ["email": s.email]), systemImage: "touchid").frame(maxWidth: .infinity)
                }
                .buttonStyle(.pnPrimary)
                Text(L("auth.lock.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                if let e = acct.unlockProblem, !e.isEmpty { problemLine(e) }
            }
            .onAppear { acct.unlockOnce() }      // asks by itself once; coming back to this screen does not ask again
        }
        VStack(alignment: .leading, spacing: PN.Space.x2) {
            Button(action: m.google) { Text(L("account.signIn")).frame(maxWidth: .infinity) }
                .buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction)
                .disabled(!GoogleService.shared.configured || acct.signIn == .waiting)
            Text(L("auth.google.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            switch acct.signIn {
            case .waiting:
                HStack(spacing: 8) {
                    PNSpinner(size: 16)
                    Text(L("google.waiting")).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                    Spacer()
                    Button(L("auth.cancel")) { acct.cancelSignIn() }.buttonStyle(.pnTertiary)
                }
            case .failed(let e): problemLine(e)
            case .idle: EmptyView()
            }
            if !GoogleService.shared.configured { problemLine(L("google.err.noClient")) }
        }
        if acct.methods.email {
            Button(action: m.chooseEmail) { Text(L("account.signIn.email")).frame(maxWidth: .infinity) }.buttonStyle(.pnSecondary)
        }
        if !acct.serverReachable {
            ServiceProblem {
                HStack(alignment: .top, spacing: 8) {
                    errorLine(L("gate.offline"))
                    Spacer()
                    Button(L("gate.retry")) { Task { await acct.loadMethods() } }.buttonStyle(.pnTertiary)
                }
            }
        }
        if let n = acct.notice { Text(n).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true) }
        // PB-9 fix round 7 (owner 04.12): no link or button is clipped or squeezed into two lines; when the row does not
        // fit (Classic, Ukrainian) the links take their own row above "Quit Pacenote", then one row each.
        ViewThatFits(in: .horizontal) {
            HStack { legalLinks; Spacer(minLength: 12); quitButton }
            VStack(alignment: .leading, spacing: PN.Space.x2) { HStack(spacing: 16) { legalLinks }; quitButton }
            VStack(alignment: .leading, spacing: PN.Space.x2) { legalLinks; quitButton }
        }
        .font(PN.Font.caption)
    }

    /// PB-23: the links of this build variant, hidden when it has none; each on one line.
    @ViewBuilder private var legalLinks: some View {
        if let u = BuildVariant.link(BuildVariant.current.privacy) { Link(L("account.privacy"), destination: u).fixedSize() }
        if let u = BuildVariant.link(BuildVariant.current.terms) { Link(L("account.terms"), destination: u).fixedSize() }
    }

    private var quitButton: some View {
        Button(L("gate.quit"), action: quit).buttonStyle(.pnTertiary).fixedSize()
    }

    @ViewBuilder private var emailForm: some View {
        PNSegmented(selection: $m.creating, options: [
            (false, L("auth.tab.signIn")),
            (true, L("auth.tab.create"))
        ]).labelsHidden()
        .onChange(of: m.creating) { _, _ in m.error = nil; m.errorField = nil }
        field(L("auth.email"), .email) {
            TextField("name@example.com", text: $m.email).textContentType(.username).focused($focus, equals: .email)
        }
        passwordField(L("auth.password"), $m.password, .password)
        if m.creating {
            rule(m.password)
            field(L("auth.name"), .name) {
                TextField("Mike", text: $m.name).focused($focus, equals: .name)
            }
            Text(L("auth.name.hint")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
        }
        lockedLine
        if m.error != nil, m.errorField == nil { problemLine(m.error!) }
        if m.creating {
            Text(L("auth.create.legal")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        }
        HStack {
            Button(L("auth.code.back")) { m.restart() }.buttonStyle(.pnTertiary)
            if !m.creating { Button(L("auth.forgot"), action: m.forgot).buttonStyle(.pnTertiary) }
            Spacer()
            if m.busy { PNSpinner(size: 16) }
            Button(L(m.creating ? "auth.submit.create" : "auth.submit.signIn"), action: m.submitEmail)
                .buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction).disabled(m.locked)
        }
        .onAppear { focus = m.email.isEmpty ? .email : .password }
    }

    @ViewBuilder private var codeStep: some View {
        ServiceHead(title: L("auth.code.title"), sub: L("auth.code.sent", ["email": m.codeEmail]))
        codeField
        lockedLine
        if let i = m.info { Text(i).font(PN.Font.caption).foregroundStyle(PN.C.text2) }
        Text(L("auth.code.exists")).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
        resendRow
        HStack {
            Button(L("auth.code.other"), action: m.otherEmail).buttonStyle(.pnTertiary)
            Button(L("auth.code.back")) { m.restart() }.buttonStyle(.pnTertiary)
            Spacer()
            if m.busy { PNSpinner(size: 16) }
        }
        .onAppear { focus = .code }
    }

    @ViewBuilder private var resetAsk: some View {
        ServiceHead(title: L("auth.reset.title"), sub: L("auth.reset.intro"))
        field(L("auth.email"), .email) {
            TextField("name@example.com", text: $m.email).textContentType(.username).focused($focus, equals: .email)
        }
        lockedLine
        if m.error != nil, m.errorField == nil { problemLine(m.error!) }
        HStack {
            Button(L("auth.code.back")) { m.step = .email }.buttonStyle(.pnTertiary)
            Spacer()
            if m.busy { PNSpinner(size: 16) }
            Button(L("auth.reset.send"), action: m.sendReset).buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction).disabled(m.locked)
        }
        .onAppear { focus = .email }
    }

    @ViewBuilder private var resetCode: some View {
        ServiceHead(title: L("auth.reset.title"), sub: L("auth.code.sent", ["email": m.codeEmail]))
        codeField
        passwordField(L("auth.reset.new"), $m.newPassword, .newPassword)
        rule(m.newPassword)
        lockedLine
        if let i = m.info { Text(i).font(PN.Font.caption).foregroundStyle(PN.C.text2) }
        if m.error != nil, m.errorField == nil { problemLine(m.error!) }
        resendRow
        HStack {
            Button(L("auth.code.back")) { m.restart() }.buttonStyle(.pnTertiary)
            Spacer()
            if m.busy { PNSpinner(size: 16) }
            Button(L("auth.reset.submit"), action: m.submitReset).buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction).disabled(m.locked)
        }
        .onAppear { focus = .code }
    }

    @ViewBuilder private var linkStep: some View {
        ServiceHead(title: L("auth.link.title"), sub: L("auth.link.body", ["email": acct.pendingLink?.email ?? ""]))
        passwordField(L("auth.password"), $m.linkPassword, .linkPassword)
        lockedLine
        if m.error != nil, m.errorField == nil { problemLine(m.error!) }
        HStack {
            Button(L("auth.cancel"), action: m.cancelLink).buttonStyle(.pnTertiary)
            Button(L("auth.forgot"), action: m.linkForgot).buttonStyle(.pnTertiary)
            Spacer()
            if m.busy { PNSpinner(size: 16) }
            Button(L("auth.link.submit"), action: m.submitLink).buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction).disabled(m.locked)
        }
        .onAppear { focus = .linkPassword }
    }

    /// PB-12 (acceptance 6, 8): the organization requires two-factor sign-in and it is off: the setup, with Sign out in
    /// place of Cancel. Closing it (after the recovery codes) opens the app; a failed setup starts again.
    @ViewBuilder private var enrollStep: some View {
        ServiceHead(title: L("auth.2fa.gate.title"), sub: L("account.2fa.required"))
        TwoFactorSheet(kind: .enable, email: acct.session?.email ?? "",
                       cancel: (L("account.signOut"), { Task { await acct.signOut(everywhere: false) } }),
                       close: { Task { await acct.leaveTwoFactorGate() } }, embedded: true)
            .id(acct.twoFactorGateRound)
    }

    /// PB-12: the code from the authenticator app after the password, or a recovery code; what to do without the phone.
    @ViewBuilder private var twoFactorStep: some View {
        ServiceHead(title: L("auth.2fa.title"), sub: L(m.useRecovery ? "auth.2fa.recovery.intro" : "auth.2fa.intro"))
        field(L(m.useRecovery ? "auth.2fa.recovery.field" : "auth.2fa.code.field"), .twoFactor, height: 44) {
            TextField(m.useRecovery ? "xxxxx-xxxxx" : "123 456", text: Binding(get: { m.tfCode }, set: { m.tfTyped($0) }))
                .font(PN.sys(22, .semibold, mono: true))
                .textContentType(.oneTimeCode).focused($focus, equals: .twoFactor)
                .onSubmit { m.submitTwoFactor() }
        }
        lockedLine
        if m.error != nil, m.errorField == nil { problemLine(m.error!) }
        Button(L(m.useRecovery ? "auth.2fa.useApp" : "auth.2fa.useRecovery"), action: m.toggleRecovery).buttonStyle(.pnTertiary)
        Text(L("auth.2fa.lost")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        HStack {
            Button(L("auth.code.back")) { m.restart() }.buttonStyle(.pnTertiary)
            Spacer()
            if m.busy { PNSpinner(size: 16) }
            Button(L("auth.2fa.submit"), action: m.submitTwoFactor).buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction).disabled(m.locked)
        }
        .onAppear { focus = .twoFactor }
    }

    // MARK: parts

    /// A label above the field and the error under it, with an icon (never colour alone).
    /// PB-9 (R6): the label and the frame of the service windows (square in the boards, rounded in Volya); the field
    /// with the error gets the error border too.
    @ViewBuilder private func field<F: View>(_ label: String, _ f: SignInModel.Field, height: CGFloat = 36, labelAll: Bool = true,
                                             @ViewBuilder _ content: () -> F) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            ServiceFieldLabel(text: label)
            // PB-419: a label on the whole content would also name a button inside it (the eye read as the field)
            if labelAll {
                content().serviceField(height: height, error: m.errorField == f && m.error != nil).accessibilityLabel(label)
            } else {
                content().serviceField(height: height, error: m.errorField == f && m.error != nil)
            }
            if m.errorField == f, let e = m.error { errorLine(e) }
        }
    }

    @ViewBuilder private func passwordField(_ label: String, _ text: Binding<String>, _ f: SignInModel.Field) -> some View {
        field(label, f, labelAll: false) {
            HStack(spacing: 6) {
                Group {
                    if m.showPassword { TextField("", text: text) } else { SecureField("", text: text) }
                }
                .textContentType(.password).focused($focus, equals: f).accessibilityLabel(label)
                Button { m.showPassword.toggle() } label: { Image(systemName: m.showPassword ? "eye.slash" : "eye") }
                    .buttonStyle(.borderless)
                    .help(L(m.showPassword ? "auth.password.hide" : "auth.password.show"))
                    .accessibilityLabel(L(m.showPassword ? "auth.password.hide" : "auth.password.show"))
            }
        }
    }

    /// The one rule shown while typing, with a tick (not a colour).
    private func rule(_ p: String) -> some View {
        let ok = PacenoteServer.passwordProblem(p) == nil
        return Label(L("auth.password.rule"), systemImage: ok ? "checkmark.circle.fill" : "circle")
            .font(PN.Font.caption).foregroundStyle(ok ? PN.C.turn : PN.C.text3)
    }

    private var codeField: some View {
        field(L("auth.code.field"), .code, height: 44) {
            TextField("1234 5678", text: Binding(get: { m.code }, set: { m.codeTyped($0) }))
                .font(PN.sys(22, .semibold, mono: true))
                .textContentType(.oneTimeCode).focused($focus, equals: .code)
                .onSubmit { if m.step == .code { m.verify() } }
        }
    }

    /// "Send again in 0:42" until the server allows a new code, then the button.
    private var resendRow: some View {
        TimelineView(.periodic(from: .now, by: 1)) { ctx in
            let left = PacenoteServer.secondsLeft(until: m.resendAt, now: ctx.date)
            if left > 0 {
                Text(L("auth.code.resendIn", ["time": PacenoteServer.countdown(left)])).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    .accessibilityHidden(true)
            } else {
                Button(L("auth.code.resend"), action: m.resend).buttonStyle(.pnTertiary)
            }
        }
    }

    /// "Too many attempts. Try again in 0:27." while the address waits; the buttons stay off till then.
    private var lockedLine: some View {
        TimelineView(.periodic(from: .now, by: 1)) { ctx in
            let left = PacenoteServer.secondsLeft(until: m.lockedUntil, now: ctx.date)
            if left > 0 { errorLine(L("auth.err.locked", ["time": PacenoteServer.countdown(left)])) }
        }
    }

    /// PB-9 (R6): an error that belongs to no field, on the error block of the service windows.
    private func problemLine(_ e: String) -> some View {
        ServiceProblem { errorLine(e) }
    }

    private func errorLine(_ e: String) -> some View {
        Label { Text(e).fixedSize(horizontal: false, vertical: true) } icon: { Image(systemName: "exclamationmark.circle.fill") }
            .font(PN.Font.caption).foregroundStyle(PN.C.danger)
    }
}

/// The window that holds SignInView. Shown by AppDelegate.routeSignIn while there is no session.
@MainActor
final class SignInWindow {
    static var window: NSWindow?
    static let model = SignInModel()

    static var isVisible: Bool { window?.isVisible == true }

    static func show() {
        if window == nil {
            let host = NSHostingController(rootView: Localized { SignInView(m: model, quit: { NSApp.terminate(nil) }) })
            let w = NSWindow(contentViewController: host)
            w.tabbingMode = .disallowed
            w.styleMask = [.titled, .closable]
            w.isReleasedWhenClosed = false
            // the close button too: no password or code stays in memory behind a closed window
            NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification, object: w, queue: .main) { _ in
                MainActor.assumeIsolated { model.clearSecrets() }
            }
            window = w
        }
        window?.title = L("app.name")
        window?.center()
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    /// Signed in: the window goes and every field with it.
    static func close() {
        model.quiet = true
        model.restart()
        model.quiet = false
        window?.close()
    }
}
