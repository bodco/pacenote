import SwiftUI
import LiveTipsCore

/// PB-15 A19 (spec docs/specs/PB-15-call-analysis-presets.md, 10.3, 6.1): Settings > Team. The team type of each team
/// the person may set, the organization default, and the lead's view of call analysis with the evidence confirmation.
/// Who sees which control, the plan, the bodies and the answers are Core (CallAnalysisTeamSettings, CoreChecks
/// callAnalysisTeamSettingsPB15); this page draws them. It reads the settings from the server on open (`GET
/// /v1/orgs/{id}/analysis` and `/teams`), not from the cached `/v1/me` block, and after a change it asks for `/v1/me`
/// again, so this Mac's sync and the Home notice follow the new level at once.
@MainActor
final class TeamSettingsModel: ObservableObject {
    @Published var teams: [OrgSetup.Team] = []
    @Published var state: CallAnalysisTeamSettings.State?
    @Published var loading = false
    @Published var busy = false
    /// The line under the page after a refused or failed request ("" when none).
    @Published var problem = ""
    /// PB-330: the organization's `lead_items` policy for its owner (nil: not the owner, or an older server)
    @Published var leadItemsOn: Bool?
    private(set) var loadedFor = ""

    func load(_ org: PacenoteServer.Org, force: Bool = false) async {
        guard !SheetShots.active, force || loadedFor != org.id else { return }
        // another organization: nothing of the previous one stays on screen (its level would be the base of a change)
        if loadedFor != org.id { state = nil; teams = []; leadItemsOn = nil }
        loadedFor = org.id; loading = true; problem = ""
        defer { if loadedFor == org.id { loading = false } }
        let acct = PacenoteAccount.shared
        if LeadItems.ownsSwitch(org), let r = try? await acct.api("GET", "/v1/orgs/\(org.id)/policy"), r.1 == 200, loadedFor == org.id {
            leadItemsOn = ((try? JSONSerialization.jsonObject(with: r.0)) as? [String: Any]).flatMap(LeadItems.policyOn)
        }
        do {
            let (d, c) = try await acct.api("GET", "/v1/orgs/\(org.id)/analysis")
            guard loadedFor == org.id else { return }
            state = c == 200 ? CallAnalysisTeamSettings.state(d) : nil
            if c != 200 { problem = text(c, d) }
            let ctl = CallAnalysisTeamSettings.controls(org)
            if ctl.allTeams || !ctl.ledTeams.isEmpty {
                let (td, tc) = try await acct.api("GET", "/v1/orgs/\(org.id)/teams")
                guard loadedFor == org.id else { return }
                teams = tc == 200 ? OrgSetup.teams(((try? JSONSerialization.jsonObject(with: td)) as? [[String: Any]]) ?? []) : []
            } else {
                teams = []
            }
        } catch {
            guard loadedFor == org.id else { return }
            if Task.isCancelled { loadedFor = "" } else { problem = L("team.err.network") }     // a cancelled read is read again on open
        }
    }

    private func text(_ status: Int, _ d: Data) -> String {
        guard let k = CallAnalysisTeamSettings.problemKey(status: status, data: d) else { return "" }
        return k == "team.err.server" ? L(k, ["text": PacenoteServer.problem(d, status: status)]) : L(k)
    }

    /// One PATCH; on success the answer's state (analysis) is kept and `/v1/me` asked again.
    private func patch(_ path: String, _ body: [String: Any]) async -> Data? {
        guard !busy, let data = try? JSONSerialization.data(withJSONObject: body) else { return nil }
        busy = true; problem = ""
        defer { busy = false }
        do {
            let (d, c) = try await PacenoteAccount.shared.api("PATCH", path, body: data)
            if let p = CallAnalysisTeamSettings.problemKey(status: c, data: d) {
                problem = p == "team.err.server" ? L(p, ["text": PacenoteServer.problem(d, status: c)]) : L(p)
                AppLog.app("team settings: \(path.split(separator: "/").last ?? "") refused status=\(c)")
                return nil
            }
            Task { await PacenoteAccount.shared.refreshInfo() }       // the block, its epoch and the Home notice follow
            return d
        } catch {
            problem = L("team.err.network")
            return nil
        }
    }

    func setLevel(_ org: PacenoteServer.Org, _ body: [String: Any]) async {
        if let d = await patch("/v1/orgs/\(org.id)/analysis", body), let s = CallAnalysisTeamSettings.state(d), loadedFor == org.id { state = s }
    }

    func setDefault(_ org: PacenoteServer.Org, _ preset: String) async {
        guard let b = CallAnalysisTeamSettings.defaultBody(preset, rules: callAnalysisRules) else { return }
        if let d = await patch("/v1/orgs/\(org.id)/analysis", b), let s = CallAnalysisTeamSettings.state(d), loadedFor == org.id { state = s }
    }

    /// PB-330: PATCH /v1/orgs/{id}/policy {lead_items}; the switch moves only when the server took it.
    func setLeadItems(_ org: PacenoteServer.Org, _ on: Bool) async {
        guard await patch("/v1/orgs/\(org.id)/policy", [LeadItems.policyKey: on]) != nil, loadedFor == org.id else { return }
        leadItemsOn = on
    }

    func setTeam(_ org: PacenoteServer.Org, _ team: OrgSetup.Team, _ preset: String?) async {
        guard let b = CallAnalysisTeamSettings.teamTypeBody(preset, rules: callAnalysisRules) else { return }
        guard await patch("/v1/orgs/\(org.id)/teams/\(team.id)", b) != nil, loadedFor == org.id else { return }
        if let i = teams.firstIndex(where: { $0.id == team.id }) { teams[i].teamType = preset }
    }
}

struct TeamSettingsPane: View {
    typealias S = CallAnalysisTeamSettings
    @ObservedObject private var acct = PacenoteAccount.shared
    @ObservedObject private var ent = EntitlementsStore.shared
    @StateObject private var m = TeamSettingsModel()
    @State private var orgID = ""
    @State private var confirming = false
    @State private var confirm = S.EvidenceConfirm()

    private var presets: [String] { callAnalysisRules.presets.map(\.key) }
    private func name(_ key: String) -> String { L("preset." + key) }
    private func when(_ key: String) -> String { callAnalysisRules.preset(key)?.when.text(L10n.lang) ?? "" }

    var body: some View {
        let orgs = S.orgs(acct.me)
        Form {
            if let org = orgs.first(where: { $0.id == orgID }) ?? orgs.first {
                content(org, orgs: orgs)
            } else {
                // a member (or signed out) who reached the page from the search: who can change it
                Section {
                    Text(L("team.only_leads")).font(PN.Font.body).foregroundStyle(PN.C.text2)
                        .fixedSize(horizontal: false, vertical: true)
                } header: { Text(L("team.lead_view")).settingsAnchor("team.leadView") }
            }
        }
        .formStyle(.grouped).toggleStyle(.pnSwitch)
        .task(id: (orgs.first(where: { $0.id == orgID }) ?? orgs.first)?.id ?? "") {
            if let o = orgs.first(where: { $0.id == orgID }) ?? orgs.first { await m.load(o) }
        }
        .sheet(isPresented: $confirming) {
            EvidenceConfirmSheet(confirm: $confirm, busy: m.busy) {
                confirming = false
            } share: {
                guard let o = orgs.first(where: { $0.id == orgID }) ?? orgs.first, let b = confirm.body else { return }
                confirming = false
                Task { await m.setLevel(o, b) }
            }
        }
    }

    @ViewBuilder private func content(_ org: PacenoteServer.Org, orgs: [PacenoteServer.Org]) -> some View {
        let c = S.controls(org)
        let def = m.state?.defaultPreset ?? org.analysis?.defaultPreset ?? "regular"
        if orgs.count > 1 {
            Section {
                Picker(L("team.org"), selection: Binding(get: { org.id }, set: { orgID = $0 })) {
                    ForEach(orgs) { Text($0.name).tag($0.id) }
                }
            }
        }
        if c.orgDefault || c.allTeams || !c.ledTeams.isEmpty {
            Section {
                if c.orgDefault {
                    VStack(alignment: .leading, spacing: 2) {
                        Picker(L("team.org_default"), selection: Binding(get: { def }, set: { k in Task { await m.setDefault(org, k) } })) {
                            ForEach(presets, id: \.self) { Text(name($0)).tag($0) }
                        }
                        .disabled(m.busy || m.state == nil)
                        Text(when(def)).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    }
                }
                ForEach(S.teams(m.teams, controls: c)) { t in
                    VStack(alignment: .leading, spacing: 2) {
                        Picker(t.name, selection: Binding(get: { t.teamType ?? "" },
                                                          set: { k in Task { await m.setTeam(org, t, k.isEmpty ? nil : k) } })) {
                            Text(L("team.type.follow", ["preset": name(def)])).tag("")
                            ForEach(presets, id: \.self) { Text(name($0)).tag($0) }
                        }
                        .disabled(m.busy)
                        Text(when(t.teamType ?? def)).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    }
                }
            } header: { Text(L("team.type")).settingsAnchor("team.type") } footer: {
                Text(L("team.type_hint")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
        }
        if c.leadView {
            let planOpen = ent.rights.can("manager_view", org: org.id)
            let current = m.state?.policy ?? .off
            Section {
                // Decision 12 (a), 1 (b): the switch turns the view on at Scores and criteria; evidence is a separate,
                // confirmed choice once it is on. Off reads "Nothing".
                Toggle(isOn: Binding(get: { current != .off },
                                     set: { choose(org, from: current, to: S.toggled(on: $0, current: current), planOpen: planOpen) })) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(L("team.lead_view"))
                        if current == .off { Text(L("team.lead_view.off")).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
                    }
                }
                .disabled(m.busy || m.state == nil || (current == .off && !planOpen))
                if current != .off {
                    Picker(L("team.lead_view"), selection: Binding(get: { current }, set: { choose(org, from: current, to: $0, planOpen: planOpen) })) {
                        ForEach(S.choices(current: current, planOpen: planOpen).filter { $0.level != .off }, id: \.level) { ch in
                            Text(L("team.lead_view." + ch.level.rawValue)).tag(ch.level).selectionDisabled(!ch.enabled)
                        }
                    }
                    .pickerStyle(.radioGroup).labelsHidden()
                    .disabled(m.busy || m.state == nil)
                }
                if !planOpen {
                    Text(L("team.err.plan")).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                }
                Text(L("team.lead_view_note")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    .fixedSize(horizontal: false, vertical: true)
            } header: { Text(L("team.lead_view")).settingsAnchor("team.leadView") } footer: {
                Text(L("team.privacy_note")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
        }
        // PB-330: the owner's switch for a lead's tasks and comments in members' calls (on by default)
        LeadItemsPolicySection(org: org, on: m.leadItemsOn, busy: m.busy) { v in Task { await m.setLeadItems(org, v) } }
        if m.loading || m.busy || !m.problem.isEmpty {
            Section {
                if m.loading || m.busy { PNSpinner(size: 16) }
                if !m.problem.isEmpty {
                    Text(m.problem).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private func choose(_ org: PacenoteServer.Org, from: S.Policy, to: S.Policy, planOpen: Bool) {
        switch S.step(from: from, to: to, planOpen: planOpen) {
        case .nothing, .needsPlan: return
        case .confirm:
            confirm = S.EvidenceConfirm()          // the box starts unticked every time
            confirming = true
        case .send(let p):
            guard let b = S.policyBody(p, confirmed: false) else { return }
            Task { await m.setLevel(org, b) }
        }
    }
}

/// The confirmation of 6.1: the text, a box to tick, "Share evidence" disabled until it is ticked, Cancel leaves the
/// level as it was.
struct EvidenceConfirmSheet: View {
    @Binding var confirm: CallAnalysisTeamSettings.EvidenceConfirm
    var busy: Bool
    var cancel: () -> Void
    var share: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(L("team.evidence_confirm.title")).font(PN.sys(16, .semibold))
            Text(L("team.evidence_confirm.body")).font(PN.Font.body).foregroundStyle(PN.C.text2)
                .fixedSize(horizontal: false, vertical: true)
            Toggle(isOn: $confirm.ticked) {
                Text(L("team.evidence_confirm.check")).fixedSize(horizontal: false, vertical: true)
            }
            .toggleStyle(.pnCheckbox)
            HStack {
                Spacer()
                Button(L("common.cancel"), action: cancel).buttonStyle(.pnSecondary).keyboardShortcut(.cancelAction)
                Button(L("team.evidence_confirm.ok"), action: share).buttonStyle(.pnPrimary)
                    .disabled(!confirm.canShare || busy)
            }
        }
        .padding(22)
        .frame(width: 460)
    }
}

/// PB-15 A19 (Decision 12 (a)): "Call analysis is available. Set it up" on Home for the owner of a team organization
/// whose lead's view is off and whose plan has the Team tab (CallAnalysisTeamSettings.homeNotice). "Set up…" opens
/// Settings > Team; "Not now" hides it for that organization on this Mac (off is a fair final choice).
@MainActor
enum AnalysisAvailableMemory {
    static let key = "pn.analysisAvailableDismissed"
    static var dismissed: Set<String> { Set(UserDefaults.standard.stringArray(forKey: key) ?? []) }
    static func dismiss(_ orgID: String) {
        UserDefaults.standard.set(Array(dismissed.union([orgID.lowercased()])).sorted(), forKey: key)
        NotificationCenter.default.post(name: changed, object: nil)
    }
    static let changed = Notification.Name("PacenoteAnalysisAvailableChanged")
}

struct AnalysisAvailableHomeLine: View {
    @ObservedObject private var acct = PacenoteAccount.shared
    @ObservedObject private var ent = EntitlementsStore.shared
    @State private var tick = 0

    /// The organization the notice is for; nil when none, and in the offscreen picture modes, which keep a fixed page.
    static func org(_ acct: PacenoteAccount) -> PacenoteServer.Org? {
        guard acct.signedIn, !SheetShots.active, !ShotDemo.active else { return nil }
        return CallAnalysisTeamSettings.homeNotice(acct.me, planOpen: { EntitlementsStore.shared.rights.can("manager_view", org: $0) },
                                                   dismissed: AnalysisAvailableMemory.dismissed)
    }

    var body: some View {
        let _ = tick
        if let o = Self.org(acct) {
            HomeBanner(icon: "◆", title: L("home.analysis_available"), sub: o.name,
                       edge: PN.C.text3, iconFill: PN.C.text, iconInk: PN.C.bg,
                       later: (L("orgsetup.notNow"), { AnalysisAvailableMemory.dismiss(o.id) }), go: L("orgsetup.start")) {
                SettingsWindow.show(tab: "team")
            }
            .onReceive(NotificationCenter.default.publisher(for: AnalysisAvailableMemory.changed)) { _ in tick += 1 }
        }
    }
}
