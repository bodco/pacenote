import AppKit
import SwiftUI
import UniformTypeIdentifiers
import LiveTipsCore

/// B7 (server ADR 5.1, 12.2): Settings > Account. 0.22.0 (D50): the account is required, signing in happens on the
/// sign-in screen (SignInWindow) before anything else; the page says what goes to the server and what never does, lists the signed-in devices, signs out here or everywhere and deletes the server
/// data. The Mac and Google Drive are never touched from here.
struct AccountSettingsPane: View {
    @ObservedObject private var acct = PacenoteAccount.shared
    @State private var confirmDelete = false
    @State private var confirmDeleteAgain = false
    @State private var confirmEverywhere = false
    @State private var confirmKeysReset = false     // PB-189: remove every Pacenote key from this Mac's Keychain
    @State private var keysResetNote = ""
    @State private var showKeysResult = false
    @State private var exporting = false          // 0.12.1 (B8): Export server data
    @State private var exportNote = ""
    @State private var twoFactorLatched = false   // PB-12: the section stays where it came up while the pane is open
    // PB-122 app-T10 (spec 4.5): with the flag `sx3` on the server may hold the only copy, so Export is shown outside
    // Advanced, Delete server data asks Export first, and the 14-day retention notice is loaded
    @State private var sx3 = false
    @State private var confirmSX3Delete = false
    @State private var retention: DeleteText?

    @AppStorage(SettingsSearch.advancedKey("account")) private var adv = "0"      // 0.25 (R5)

    var body: some View {
        Form {
            if let s = acct.session { signedIn(s) } else { whatGoes }
        }
        .formStyle(.grouped).toggleStyle(.pnSwitch)
        .onAppear { if acct.signedIn { Task { await acct.refreshInfo() } } }
        .task(id: acct.me?.userID) {
            // the flag `sx3` is read off the main thread (config.json)
            let on = await Task.detached(priority: .utility) { SX3Flag.on(AppConfig.load(from: AppPaths.config)) }.value
            sx3 = on
            retention = on ? await loadRetention() : nil
        }
        .alert(L("account.delete.q1"), isPresented: $confirmSX3Delete) {
            // PB-122 app-T10: Export first is the default and deletes nothing; Delete everywhere goes on to the two
            // confirmations of today
            Button(L("storage.delete.exportFirst")) { exportServerData() }
            Button(L("storage.delete.everywhere"), role: .destructive) { confirmDelete = true }
            Button(L("common.cancel"), role: .cancel) {}
        } message: { Text(L("storage.delete.choose")) }
        .onChange(of: acct.me?.auth?.twoFactor, initial: true) { _, st in
            if TwoFactor.prompt(st) != .none { twoFactorLatched = true }
        }
        .alert(L("account.delete.q1"), isPresented: $confirmDelete) {
            Button(L("account.delete.continue"), role: .destructive) { confirmDeleteAgain = true }
            Button(L("common.cancel"), role: .cancel) {}
        } message: { Text(L("account.delete.m1")) }
        .alert(L("account.delete.q2"), isPresented: $confirmDeleteAgain) {
            Button(L("account.delete.final"), role: .destructive) { Task { await acct.deleteServerData() } }
            Button(L("common.cancel"), role: .cancel) {}
        } message: { Text(L("account.delete.m2")) }
        .alert(L("keys.reset.q"), isPresented: $confirmKeysReset) {
            Button(L("keys.reset.button"), role: .destructive) {
                Task {
                    let names = await acct.removeAllKeys()
                    let list = names.map { L("keys.name." + $0) }.joined(separator: ", ")
                    keysResetNote = names.isEmpty ? L("keys.reset.none") : L("keys.reset.done", ["keys": list])
                    showKeysResult = true
                }
            }
            Button(L("common.cancel"), role: .cancel) {}
        } message: { Text(L("keys.reset.m")) }
        .alert(L("keys.reset.head"), isPresented: $showKeysResult) {
            Button(L("common.ok"), role: .cancel) {}
        } message: { Text(keysResetNote) }
        .alert(L("account.everywhere.q"), isPresented: $confirmEverywhere) {
            Button(L("account.signOutEverywhere"), role: .destructive) { Task { await acct.signOut(everywhere: true) } }
            Button(L("common.cancel"), role: .cancel) {}
        } message: { Text(L("account.everywhere.m")) }
    }

    /// What goes to the server and what never does.
    private var whatGoes: some View {
            Section {
                Text(L("account.what.goes")).fixedSize(horizontal: false, vertical: true)
                Text(L("account.what.never")).fixedSize(horizontal: false, vertical: true)
                Text(L("account.what.where")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 14) {
                    // PB-23: the links of this build variant, hidden when it has none
                    if let u = BuildVariant.link(BuildVariant.current.privacy) { Link(L("account.privacy"), destination: u) }
                    if let u = BuildVariant.link(BuildVariant.current.terms) { Link(L("account.terms"), destination: u) }
                }
                .font(PN.Font.caption)
            } header: { DaySetHead(L("account.what.head")) }
    }

    // 0.25 (R5, owner 18.11): who is signed in and the plan on top; the sign-in methods, organizations, your use, who
    // opened your calls, the devices, the data on the server and what goes there under Advanced.
    @ViewBuilder private func signedIn(_ s: PacenoteServer.Session) -> some View {
        Section {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: "person.crop.circle.fill").font(PN.sys(.title2, 17)).foregroundStyle(PN.C.text2)
                VStack(alignment: .leading, spacing: 2) {
                    Text(acct.me?.name.isEmpty == false ? acct.me!.name : (s.name.isEmpty ? s.email : s.name)).font(PN.sys(.headline, 13, .semibold))
                    if !s.email.isEmpty { Text(s.email).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
                }
                Spacer()
                if acct.busy { PNSpinner(size: 16) }
                Button(L("account.signOut")) { Task { await acct.signOut(everywhere: false) } }.buttonStyle(.pnSecondary).disabled(acct.busy)
            }
            Text(L("account.syncLater")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            if let p = acct.problem {
                Label(p, systemImage: "exclamationmark.triangle.fill").font(PN.Font.caption).foregroundStyle(PN.C.pending)
                    .fixedSize(horizontal: false, vertical: true)
            }
        } header: { DaySetHead(L("account.head")).settingsAnchor("acc.head") }

        if sx3 { exportAndDelete }   // PB-122 app-T10: outside Advanced, so Export first lands on it
        AccountPlanSection()       // 0.18.0 (B3): the plan of each organization, the beta mark, trial, limits
        // 0.25 (R5, item 5): an invite waiting for an answer brings the organizations up from Advanced, once.
        if !acct.invites.isEmpty { AccountOrgsSection() }
        // PB-12: two-factor sign-in comes up from Advanced while it is offered (support reset) or required
        // (latched: turning it on must not move the section, its sheet still shows the recovery codes)
        let twoFactorUp = twoFactorLatched || TwoFactor.prompt(acct.me?.auth?.twoFactor) != .none
        if twoFactorUp { TwoFactorSection() }
        SettingsAdvancedHeader("account", summary: L("adv.sum.account"))
        if adv == "1" {
        Group {
        AccountSignInMethodsSection()   // 0.22.0 (B13): Google and the password, add, change, remove
        if !twoFactorUp { TwoFactorSection() }   // PB-12: two-factor sign-in, Touch ID or the Mac password
        if acct.invites.isEmpty { AccountOrgsSection() }   // 0.17.0 (B6b): organizations, where new calls go, invites, Manage organization
        AccountUsageSection()      // 0.19.0: my own use (GET /v1/me/usage), also on Solo
        AppsSettingsSection()      // PB-162 T16: apps that use my AI routes, off by default
        AccountCallViewsSection()  // 0.20.0 (B9, D47.7): who opened my calls, when a lead or C-level sees them
        }

        Section {
            if acct.devices.isEmpty {
                Text(L(acct.busy ? "common.checking" : "account.devices.none")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
            ForEach(acct.devices) { d in
                HStack {
                    Image(systemName: "laptopcomputer").foregroundStyle(PN.C.text2)
                    VStack(alignment: .leading, spacing: 2) {
                        HStack(spacing: 6) {
                            Text(d.name.isEmpty ? "Mac" : d.name)
                            if d.current { Text(L("account.devices.this")).font(PN.Font.caption).foregroundStyle(PN.C.turn) }
                        }
                        Text(Self.deviceLine(d)).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    }
                    Spacer()
                    if !d.current {
                        Button(L("account.signOut")) { Task { await acct.revoke(d) } }.buttonStyle(.pnTertiary).disabled(acct.busy)
                    }
                }
            }
            HStack {
                Button(L("account.signOutEverywhere")) { confirmEverywhere = true }.buttonStyle(.pnTertiary).disabled(acct.busy)
                Spacer()
                Button(L("account.refresh")) { Task { await acct.refreshInfo() } }.buttonStyle(.pnTertiary).disabled(acct.busy)
            }
        } header: { DaySetHead(L("account.devices.head")).settingsAnchor("acc.devices") }

        Section {
            HStack(alignment: .top) {
                Text(L("keys.reset.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                Spacer()
                Button(L("keys.reset.button"), role: .destructive) { confirmKeysReset = true }.buttonStyle(.pnSecondary).disabled(acct.busy)
            }
            if !keysResetNote.isEmpty { Text(keysResetNote).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true) }
        } header: { DaySetHead(L("keys.reset.head")) }

        if !sx3 { exportAndDelete }
        whatGoes
        }
    }

    /// Export and Delete server data. PB-122 app-T10: with the flag on, the retention notice sits on top and Delete
    /// asks Export first (the default) or Delete everywhere before the two confirmations.
    private var exportAndDelete: some View {
        Section {
            if let r = retention {
                Label(L(r.key, r.args), systemImage: "clock.badge.exclamationmark").font(PN.Font.caption).foregroundStyle(PN.C.pending)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(L("account.export.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                    if !exportNote.isEmpty { Text(exportNote).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true) }
                }
                Spacer()
                Button(L(exporting ? "account.export.busy" : "account.export")) { exportServerData() }
                    .buttonStyle(.pnSecondary).disabled(acct.busy || exporting)
            }
            HStack(alignment: .top) {
                Text(L("account.delete.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                Spacer()
                Button(L("account.delete")) {
                    if SX3Delete.accountNeedsChoice(flagOn: sx3) { confirmSX3Delete = true } else { confirmDelete = true }
                }
                .buttonStyle(.pnSecondary).disabled(acct.busy)
            }
        } header: { DaySetHead(L("account.delete.head")).settingsAnchor("acc.delete") }
    }

    /// PB-122 app-T10 (spec 4.5): the in-app retention notice. Every project of every organization of the account
    /// (`GET /v1/projects`), each project's recordings (`GET /v1/objects`, pages followed to the end, a repeated cursor
    /// stops). Only the person's own confirmed recordings count (`SX3Retention.expiries`). A failed read shows no
    /// notice; the server's email 14 days before (server-T7b) still goes.
    private func loadRetention() async -> DeleteText? {
        guard let me = acct.me, !me.userID.isEmpty else { return nil }
        var dates: [Date] = [], seen = Set<String>()
        for o in me.orgs {
            guard let (d, c) = try? await acct.api("GET", "/v1/projects" + CallSync.orgQuery(o.id)), c == 200 else {
                AppLog.app("retention: projects not read, no notice"); return nil
            }
            for id in SX3Retention.projectIDs(d) where seen.insert(id).inserted {
                var cursor: String?, cursors = Set<String>()
                for _ in 0..<SX3Retention.maxPages {
                    guard let (b, s) = try? await acct.api("GET", SX3Retention.listPath(projectID: id, cursor: cursor)), s == 200,
                          let page = (try? JSONSerialization.jsonObject(with: b)) as? [String: Any] else {
                        AppLog.app("retention: recordings not read, no notice"); return nil
                    }
                    dates += SX3Retention.expiries(page, ownerID: me.userID)
                    guard let next = SX3Retention.nextCursor(page), cursors.insert(next).inserted else { break }
                    cursor = next
                }
            }
        }
        return SX3Retention.notice(dates, now: ShotDemo.now)
    }

    /// 0.12.1 (B8): downloads the export zip and asks where to keep it.
    private func exportServerData() {
        exporting = true; exportNote = ""
        Task {
            defer { exporting = false }
            do {
                let data = try await acct.exportData()
                let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"
                let p = NSSavePanel()
                p.allowedContentTypes = [UTType(filenameExtension: "zip") ?? .data]
                p.nameFieldStringValue = "pacenote-export-" + f.string(from: Date()) + ".zip"
                guard p.runModal() == .OK, let url = p.url else { return }
                try data.write(to: url, options: .atomic)
                exportNote = L("account.export.saved", ["file": url.lastPathComponent])
            } catch { exportNote = error.localizedDescription }
        }
    }

    static func deviceLine(_ d: PacenoteServer.Device) -> String {
        let v = d.appVersion.isEmpty ? "" : "Pacenote " + d.appVersion
        guard let seen = d.lastSeen else { return v }
        let f = RelativeDateTimeFormatter(); f.unitsStyle = .full
        f.locale = Locale(identifier: L10n.lang)
        let now = ShotDemo.now
        // "in 0 seconds" for this Mac (seen just now, or a server clock a little ahead): say "active now" instead
        let when = now.timeIntervalSince(seen) < 60 ? L("account.devices.now")
            : L("account.devices.seen", ["when": f.localizedString(for: min(seen, now), relativeTo: now)])
        return v.isEmpty ? when : v + " · " + when
    }
}

/// 0.18.0 (B3, spec 6.3, 7, 11; D32, D42): Settings > Account > Plan. The current plan (PB-135: one organization, `currentPlanOrg`) from the signed
/// entitlements (a hidden plan reads "Custom"), the beta mark (planned price struck through, 0, until further
/// notice, 30 days' notice), a trial, the limits, Request plan for owner and admin, and a quiet line when the plan
/// info is old. Nothing here is decided by the app: it shows what the server signed.
struct AccountPlanSection: View {
    @ObservedObject private var acct = PacenoteAccount.shared
    @ObservedObject private var store = EntitlementsStore.shared
    static let shownQuotas = ["seats", "storage_mb", "tip_minutes", "org_projects_max"]

    var body: some View {
        let r = store.rights
        if let me = acct.me {
            Section {
                if case .stale(let days) = r.basis {
                    Label(L("plan.stale", ["n": "\(days)"]), systemImage: "clock.arrow.circlepath")
                        .font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
                if r.basis == .soloFallback {
                    Label(L("plan.fallback"), systemImage: "exclamationmark.triangle").font(PN.Font.caption).foregroundStyle(PN.C.pending)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if r.allPlansFree {
                    VStack(alignment: .leading, spacing: 3) {
                        Label(L("plan.beta"), systemImage: "sparkles").font(PN.Font.body.weight(.semibold)).foregroundStyle(PN.C.turn)
                        Text(L("plan.beta.note", ["days": "\(r.billingNoticeDays)"])).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                if let o = me.currentPlanOrg {   // PB-135: one current plan, not one row per organization
                    Text(L("plan.current")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    orgRow(o, r.record(o.id), free: r.allPlansFree)
                }
                HStack {
                    Button(L("plans.compare")) { PlansWindow.show(org: me.currentPlanOrg?.id, from: "account") }
                        .buttonStyle(.pnSecondary).help(L("plans.compare.help"))
                    Spacer()
                }
            } header: { DaySetHead(L("plan.head")).settingsAnchor("acc.plan") }
        }
    }

    @ViewBuilder private func orgRow(_ o: PacenoteServer.Org, _ rec: Entitlements.Record?, free: Bool) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(o.isPersonal ? L("org.personal") : o.name).foregroundStyle(PN.C.text2)
                Text(rec?.plan.label ?? (o.plan.isEmpty ? L("plan.unknown") : o.plan.capitalized)).font(PN.Font.body.weight(.semibold))
                if let p = rec?.plan.plannedPrice { price(p, free: free) }
                Spacer()
                if rec?.canRequestPlan == true || o.isPersonal {
                    // 0.19.0: the plans in the app (switch, or start a team from the personal space); a custom plan still
                    // goes to the console, where Pacenote changes it
                    if rec?.plan.id == nil && rec != nil {
                        Button(L("plan.request")) { UsageLog.log("plan_request_opened", ["from": "account"]); ConsoleLink.openPlan(o.id) }
                            .buttonStyle(.pnTertiary).help(L("plan.request.help"))
                    } else {
                        Button(L("plans.change")) { PlansWindow.show(org: o.id, from: "account") }
                            .buttonStyle(.pnTertiary).help(L("plans.compare.help"))
                    }
                }
            }
            if let t = rec?.plan.trial { Text(trialLine(t, free: free)).font(PN.Font.caption).foregroundStyle(t.ended ? PN.C.text3 : PN.C.turn) }
            if let rec {
                ForEach(Self.shownQuotas.filter { rec.quotas[$0]?.limit != nil }, id: \.self) { id in
                    let q = rec.quotas[id]!
                    Text(QuotaText.line(id, q)).font(PN.Font.caption)
                        .foregroundStyle(q.state == "exhausted" ? PN.C.danger : q.state == "warn" ? PN.C.pending : PN.C.text3)
                }
            }
        }
        .padding(.vertical, 2)
    }

    /// "$12" struck through, then "$0 until further notice" (beta), or the price as it is.
    @ViewBuilder private func price(_ p: Entitlements.Price, free: Bool) -> some View {
        let per = p.per == "seat_month" ? " " + L("plan.perSeat") : ""
        if free {
            Text(Entitlements.priceText(p) + per).strikethrough().font(PN.Font.caption).foregroundStyle(PN.C.text3)
            Text(L("plan.free", ["zero": Entitlements.zeroText(p.currency)])).font(PN.Font.caption).foregroundStyle(PN.C.text2)
        } else {
            Text(Entitlements.priceText(p) + per).font(PN.Font.caption).foregroundStyle(PN.C.text2)
        }
    }

    private func trialLine(_ t: Entitlements.Trial, free: Bool) -> String {
        if !t.ended && t.endsAt > ShotDemo.now { return L("plan.trial.left", ["n": "\(t.daysLeft(now: ShotDemo.now))"]) }
        return L(free ? "plan.trial.endedBeta" : "plan.trial.ended")
    }
}

/// 0.19.0 (server 0.11.0): Settings > Account > Your use. The person's own numbers for the last 30 days from the
/// server (what Help improve Pacenote sent), with Open my overview (the console's /me). Nothing about anyone else.
struct AccountUsageSection: View {
    @ObservedObject private var acct = PacenoteAccount.shared
    @State private var usage: SelfServe.Usage?
    @State private var failed = false

    var body: some View {
        if acct.me != nil {
            Section {
                if let u = usage {
                    if u.calls == 0 && u.activeDays == 0 {
                        Text(L("usage.none", ["days": "\(u.days)"])).foregroundStyle(PN.C.text2)
                    } else {
                        Text(L("usage.line", ["days": "\(u.days)", "active": "\(u.activeDays)", "calls": "\(u.calls)", "hours": u.hoursText]))
                            .fixedSize(horizontal: false, vertical: true)
                        bars(u.callsByDay)
                    }
                } else if failed {
                    Text(L("usage.failed")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                } else {
                    PNSpinner(size: 16)
                }
                Text(L("usage.note")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                HStack {
                    Button(L("usage.open")) { ConsoleLink.open(path: "/me") }.buttonStyle(.pnTertiary).help(L("usage.open.help"))
                    Spacer()
                }
            } header: { DaySetHead(L("usage.head")).settingsAnchor("acc.usage") }
            .task { await load() }
        }
    }

    /// Calls by day as small bars, for the shape only (the numbers are above and in the console).
    private func bars(_ v: [Int]) -> some View {
        let top = max(v.max() ?? 0, 1)
        return HStack(alignment: .bottom, spacing: 2) {
            ForEach(Array(v.enumerated()), id: \.offset) { _, n in
                RoundedRectangle(cornerRadius: PN.r(1)).fill(n > 0 ? PN.C.brand : PN.C.surface2)
                    .frame(width: 6, height: max(2, 28 * CGFloat(n) / CGFloat(top)))
            }
        }
        .frame(height: 30, alignment: .bottom)
        .accessibilityHidden(true)
    }

    private func load() async {
        guard let r = try? await acct.api("GET", "/v1/me/usage?days=30"), r.1 == 200, let u = SelfServe.usage(r.0) else { failed = true; return }
        usage = u; failed = false
    }
}

/// 0.22.0 (B13, D48): Settings > Account > Sign-in methods. Google and the password, each with its action; the last way
/// to sign in cannot be removed. Changing the password signs out the other devices (the server does it).
struct AccountSignInMethodsSection: View {
    @ObservedObject private var acct = PacenoteAccount.shared
    @State private var sheet: MethodSheet.Kind?
    @State private var confirmRemove = false
    @State private var problem: String?
    @State private var working = false

    var body: some View {
        if let a = acct.me?.auth {
            Section {
                row(icon: "globe", title: L(a.google ? "account.methods.google.on" : "account.methods.google.off")) {
                    if a.google {
                        Button(L("account.methods.google.remove")) { sheet = .disconnectGoogle }
                            .buttonStyle(.pnTertiary).disabled(!a.canDisconnectGoogle || working)
                            .help(a.canDisconnectGoogle ? "" : L("account.methods.last"))
                    } else {
                        Button(L("account.methods.google.connect")) { sheet = .connectGoogle }.buttonStyle(.pnSecondary).disabled(working)
                    }
                }
                row(icon: "key.fill", title: passwordTitle(a)) {
                    if a.password {
                        Button(L("account.methods.password.change")) { sheet = .change }.buttonStyle(.pnSecondary).disabled(working)
                        Button(L("account.methods.password.remove")) { confirmRemove = true }
                            .buttonStyle(.pnTertiary).disabled(!a.canRemovePassword || working)
                            .help(a.canRemovePassword ? "" : L("account.methods.last"))
                    } else {
                        Button(L("account.methods.password.set")) { sheet = .set }.buttonStyle(.pnSecondary).disabled(working)
                    }
                }
                if !(a.google && a.password) {
                    Text(L("account.methods.last")).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                }
                if working { HStack(spacing: 8) { PNSpinner(size: 16); Text(L("google.waiting")).font(PN.Font.caption).foregroundStyle(PN.C.text2) } }
                if let p = problem {
                    Label(p, systemImage: "exclamationmark.circle.fill").font(PN.Font.caption).foregroundStyle(PN.C.danger)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let n = acct.notice {
                    Label(n, systemImage: "checkmark.circle").font(PN.Font.caption).foregroundStyle(PN.C.text2)
                        .fixedSize(horizontal: false, vertical: true)
                        .task(id: n) { try? await Task.sleep(nanoseconds: 10_000_000_000); if acct.notice == n { acct.notice = nil } }
                }
            } header: { DaySetHead(L("account.methods.head")).settingsAnchor("acc.methods") }
            .sheet(item: $sheet) { k in MethodSheet(kind: k, email: acct.session?.email ?? "") { sheet = nil } }
            .alert(L("account.methods.remove.q"), isPresented: $confirmRemove) {
                Button(L("account.methods.password.remove"), role: .destructive) { removePassword() }
                Button(L("common.cancel"), role: .cancel) {}
            } message: { Text(L("account.methods.remove.m") + " " + L("account.methods.confirmGoogle")) }
        }
    }

    private func passwordTitle(_ a: PacenoteServer.AuthInfo) -> String {
        guard a.password else { return L("account.methods.password.off") }
        guard let d = a.passwordChangedAt else { return L("account.methods.password.onNoDate") }
        let f = DateFormatter(); f.dateStyle = .medium; f.timeStyle = .none; f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
        return L("account.methods.password.on", ["when": f.string(from: d)])
    }

    @ViewBuilder private func row<B: View>(icon: String, title: String, @ViewBuilder _ buttons: () -> B) -> some View {
        HStack(spacing: 10) {
            Image(systemName: icon).foregroundStyle(PN.C.text2).frame(width: 18)
            Text(title)
            Spacer()
            buttons()
        }
    }

    private func removePassword() {
        working = true; problem = nil
        Task {
            defer { working = false }
            do { try await acct.removePassword() } catch { problem = error.localizedDescription }
        }
    }
}

/// The small sheet for one change: the current password and/or a new one. Google steps open the browser.
struct MethodSheet: View {
    typealias Kind = PacenoteServer.MethodAction   // PB-110: the fields each sheet asks for live in LiveTipsCore (CoreChecks)
    let kind: Kind
    let email: String
    let done: () -> Void
    @ObservedObject private var acct = PacenoteAccount.shared
    @State private var current = ""
    @State private var new = ""
    @State private var show = false
    @State private var busy = false
    @State private var error: String?
    @FocusState private var focus: Int?

    private var needsCurrent: Bool { kind.needsCurrent }
    private var needsNew: Bool { kind.needsNew }
    private var title: String {
        switch kind {
        case .change: return L("account.methods.password.change")
        case .set: return L("account.methods.password.set")
        case .connectGoogle: return L("account.methods.google.connect")
        case .disconnectGoogle: return L("account.methods.disconnect.q")
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: PN.Space.x3) {
            Text(title).pnSection()
            if kind == .disconnectGoogle {
                Text(L("account.methods.disconnect.m")).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            }
            if kind == .set || kind == .connectGoogle {
                Text(L("account.methods.confirmGoogle")).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            }
            if needsCurrent { secret(L("account.methods.current"), $current, 0) }
            if needsNew {
                secret(L("auth.reset.new"), $new, 1)
                let ok = PacenoteServer.passwordProblem(new) == nil
                Label(L("auth.password.rule"), systemImage: ok ? "checkmark.circle.fill" : "circle")
                    .font(PN.Font.caption).foregroundStyle(ok ? PN.C.turn : PN.C.text3)
            }
            if let e = error {
                Label { Text(e).fixedSize(horizontal: false, vertical: true) } icon: { Image(systemName: "exclamationmark.circle.fill") }
                    .font(PN.Font.caption).foregroundStyle(PN.C.danger)
            }
            HStack {
                Toggle(L("auth.password.show"), isOn: $show).toggleStyle(.pnCheckbox).font(PN.Font.caption)
                Spacer()
                if busy { PNSpinner(size: 16) }
                Button(L("common.cancel"), action: done).buttonStyle(.pnTertiary).keyboardShortcut(.cancelAction)
                Button(kind == .disconnectGoogle ? L("account.methods.google.remove") : L("account.methods.save"), action: save)
                    .buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction).disabled(busy)
            }
        }
        .padding(PN.Space.x6)
        .frame(width: 420)
        .onAppear { focus = needsCurrent ? 0 : 1 }
    }

    private func secret(_ label: String, _ t: Binding<String>, _ tag: Int) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label).font(PN.Font.caption).foregroundStyle(PN.C.text2)
            Group { if show { TextField("", text: t) } else { SecureField("", text: t) } }
                .textFieldStyle(.roundedBorder).textContentType(.password).focused($focus, equals: tag).accessibilityLabel(label)
        }
    }

    private func save() {
        error = nil
        if needsCurrent, current.isEmpty { error = L("account.methods.wrongPassword"); focus = 0; return }
        if needsNew, let r = PacenoteServer.passwordProblem(new) {
            error = L(PacenoteServer.authMessage(PacenoteServer.AuthProblem(status: 422, type: "weak_password", reason: r), context: .methods)?.key ?? "auth.err.weak.short")
            focus = 1; return
        }
        busy = true
        Task {
            defer { busy = false }
            do {
                switch kind {
                case .change: try await acct.setPassword(current: current, new: new)
                case .set: try await acct.setPassword(current: nil, new: new)
                case .connectGoogle: try await acct.connectGoogle(currentPassword: current)
                case .disconnectGoogle: try await acct.disconnectGoogle(currentPassword: current)
                }
                current = ""; new = ""
                done()
            } catch { self.error = error.localizedDescription }
        }
    }
}
