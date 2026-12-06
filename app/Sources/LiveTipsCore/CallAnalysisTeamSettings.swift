import Foundation

/// PB-15 A19 (spec docs/specs/PB-15-call-analysis-presets.md, 10.3, 6.1 "Who switches it" and "Consent", 7.4, owner
/// decisions 1, 3, 12 and 13): Settings > Team, the pure rules. The page (TeamSettingsPane) only draws what these say.
///
/// Server S1 is the authority and checks everything again: `PATCH /v1/orgs/{id}/teams/{team}` `{"team_type"}` (the
/// team's lead, owner, admin, C-level; null puts the team back on the organization default), `PATCH
/// /v1/orgs/{id}/analysis` `{"policy", "default_preset", "evidence_consent"}` (owner, admin, C-level; a raise above `off`
/// needs `manager_view`, 403 `type: plan`; `evidence` needs `evidence_consent: true`, 422), `GET /v1/orgs/{id}/analysis`
/// and `GET /v1/orgs/{id}/teams` for any member. Checked by CoreChecks callAnalysisTeamSettingsPB15.
public enum CallAnalysisTeamSettings {
    public typealias Policy = CallAnalysisTeamType.Policy

    /// The lead's view levels in order: a higher index is a wider view.
    public static let levels: [Policy] = [.off, .scores, .evidence]
    static func rank(_ p: Policy) -> Int { levels.firstIndex(of: p) ?? 0 }

    // MARK: who sees which control

    /// What the person may set in one organization.
    public struct Controls: Equatable, Sendable {
        /// Every team's type (owner, admin, C-level, where the plan has teams).
        public var allTeams = false
        /// The teams (ids, lowercased) whose type a lead sets: the teams they lead.
        public var ledTeams: Set<String> = []
        /// The organization default preset (owner, admin, C-level).
        public var orgDefault = false
        /// The lead's view of call analysis (owner, admin, C-level; Decision 12 (a)).
        public var leadView = false
        public init(allTeams: Bool = false, ledTeams: Set<String> = [], orgDefault: Bool = false, leadView: Bool = false) {
            self.allTeams = allTeams; self.ledTeams = Set(ledTeams.map { $0.lowercased() })
            self.orgDefault = orgDefault; self.leadView = leadView
        }
        public var any: Bool { allTeams || !ledTeams.isEmpty || orgDefault || leadView }
        public func setsTeam(_ id: String) -> Bool { allTeams || ledTeams.contains(id.lowercased()) }
    }

    /// The controls of one organization: none in a personal space; owner, admin and C-level get all of them (team types
    /// only where the plan has teams); a lead gets the type of the teams they lead; a member gets none. Decision 3 (a):
    /// this is about setting, not seeing: an owner who leads nothing still sets them.
    public static func controls(_ o: PacenoteServer.Org) -> Controls {
        guard o.kind == "team" else { return Controls() }
        let manager = ["owner", "admin"].contains(o.role) || o.cLevel
        if manager { return Controls(allTeams: o.teams, orgDefault: true, leadView: true) }
        return Controls(ledTeams: Set(o.leadsTeams))
    }

    /// The organizations the page lists: those where the person has a control, in `/v1/me` order.
    public static func orgs(_ me: PacenoteServer.Me?) -> [PacenoteServer.Org] { (me?.orgs ?? []).filter { controls($0).any } }

    /// The Team page shows in the Settings sidebar for a team lead, admin, owner or C-level (10.3). The search still
    /// reaches it for anyone, and then it says who can change it (`team.only_leads`).
    public static func showsPage(_ me: PacenoteServer.Me?) -> Bool { !orgs(me).isEmpty }

    /// The teams whose type the person may set, in name order.
    public static func teams(_ all: [OrgSetup.Team], controls c: Controls) -> [OrgSetup.Team] {
        all.filter { c.setsTeam($0.id) }.sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
    }

    // MARK: the lead's view (6.1, Decision 1 (b), 13 (a))

    public struct Choice: Equatable, Sendable {
        public var level: Policy
        public var enabled: Bool
    }

    /// Nothing, Scores and criteria, Scores, criteria and evidence. Without the plan's Team tab only the levels up to
    /// the current one can be chosen: lowering never needs the plan, a raise does.
    public static func choices(current: Policy, planOpen: Bool) -> [Choice] {
        levels.map { Choice(level: $0, enabled: planOpen || rank($0) <= rank(current)) }
    }

    /// The switch of the lead's view (Decision 12 (a), Decision 1 (b)): turning it on chooses Scores and criteria, never
    /// evidence (that is a separate, confirmed choice once the view is on); turning it off is Nothing; turning on a view
    /// that is already on keeps its level.
    public static func toggled(on: Bool, current: Policy) -> Policy {
        guard on else { return .off }
        return current == .off ? .scores : current
    }

    public enum Step: Equatable, Sendable {
        /// The level is already set.
        case nothing
        /// A raise the plan does not allow (the server answers 403 plan).
        case needsPlan
        /// Evidence: the confirmation with the box to tick comes first.
        case confirm
        /// Send this level.
        case send(Policy)
    }

    /// What choosing `to` does when the level is `from`. Going down never asks; evidence is always confirmed.
    public static func step(from: Policy, to: Policy, planOpen: Bool) -> Step {
        if from == to { return .nothing }
        if rank(to) > rank(from) && !planOpen { return .needsPlan }
        if to == .evidence { return .confirm }
        return .send(to)
    }

    /// The `PATCH /v1/orgs/{id}/analysis` body for a level. Evidence has no body until the box is ticked.
    public static func policyBody(_ p: Policy, confirmed: Bool) -> [String: Any]? {
        if p == .evidence { return confirmed ? ["policy": p.rawValue, "evidence_consent": true] : nil }
        return ["policy": p.rawValue]
    }

    /// The confirmation of 6.1: "Share evidence" stays disabled until the box is ticked.
    public struct EvidenceConfirm: Equatable, Sendable {
        public var ticked = false
        public init(ticked: Bool = false) { self.ticked = ticked }
        public var canShare: Bool { ticked }
        public var body: [String: Any]? { CallAnalysisTeamSettings.policyBody(.evidence, confirmed: ticked) }
    }

    // MARK: team type and the organization default

    /// `PATCH /v1/orgs/{id}/teams/{team}`: a preset of rules/call-analysis.yaml, or nil for the organization default
    /// (sent as `team_type: null`). nil for any other key.
    public static func teamTypeBody(_ preset: String?, rules: CallAnalysisPresets.File) -> [String: Any]? {
        guard let p = preset else { return ["team_type": NSNull()] }
        return rules.preset(p) != nil ? ["team_type": p] : nil
    }

    /// `PATCH /v1/orgs/{id}/analysis` with the organization default; nil for a key outside the presets file.
    public static func defaultBody(_ preset: String, rules: CallAnalysisPresets.File) -> [String: Any]? {
        rules.preset(preset) != nil ? ["default_preset": preset] : nil
    }

    // MARK: the server's answers

    /// The organization's settings as `GET` and `PATCH /v1/orgs/{id}/analysis` answer.
    public struct State: Equatable, Sendable {
        public var policy: Policy
        public var defaultPreset: String
        public var evidenceSince: Date?
        public var epoch: Int
    }

    /// nil when the answer is unreadable or names a level this app does not know (the page then shows no level at all
    /// rather than a guess).
    public static func state(_ data: Data) -> State? {
        guard let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let p = (o["policy"] as? String).flatMap(Policy.init(rawValue:)) else { return nil }
        return State(policy: p, defaultPreset: (o["default_preset"] as? String) ?? "regular",
                     evidenceSince: CallAnalysisTeamType.serverDate(o["evidence_since"]), epoch: (o["epoch"] as? Int) ?? 0)
    }

    /// The L10n key of a refused write; nil when it went through.
    public static func problemKey(status: Int, data: Data) -> String? {
        if (200..<300).contains(status) { return nil }
        if status == 403 {
            let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            return (o?["type"] as? String) == "plan" ? "team.err.plan" : "team.only_leads"
        }
        return "team.err.server"
    }

    // MARK: the owner's Home notice (Decision 12 (a))

    /// "Call analysis is available. Set it up": for the owner of a team organization whose `/v1/me` block says the
    /// lead's view is off and whose plan has the Team tab, until it is turned on or "Not now" on this Mac (`dismissed`:
    /// organization ids). The first such organization.
    public static func homeNotice(_ me: PacenoteServer.Me?, planOpen: (String) -> Bool, dismissed: Set<String>) -> PacenoteServer.Org? {
        let gone = Set(dismissed.map { $0.lowercased() })
        return (me?.orgs ?? []).first { o in
            o.kind == "team" && o.role == "owner" && o.analysis?.policy == .off && !gone.contains(o.id.lowercased()) && planOpen(o.id)
        }
    }
}
