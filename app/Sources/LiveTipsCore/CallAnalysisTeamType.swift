import Foundation

/// PB-15 A5 (spec docs/specs/PB-15-call-analysis-presets.md, 7.4, 5.2): the call's preset and its `preset_source`, app
/// side. The Mac applies rules 1 (an organization project with a team type), 5 (personal space: the person's choice)
/// and 6 (an organization call with no `analysis` block yet: Regular, `regular_fallback`); rules 2 to 4 (membership)
/// are the server's answer in the `/v1/me` block, taken as given but only when it is one of those three sources and a
/// preset of rules/call-analysis.yaml, else rule 6 (fails closed: never a shareable source by guess, never "the first
/// team"). With no account known (signed out, never fetched) any organization id the call has on this Mac gives rule 6,
/// since a personal and a team organization cannot be told apart there. Checked by CoreChecks callAnalysisTeamTypePB15.
///
/// The block, per organization in `/v1/me` (contract in the spec, 7.4, for server task S2; A13 adds `policy`,
/// `evidence_since`, the epoch and the cache):
///
///     "analysis": {"preset": {"key": "support", "source": "team"},
///                  "teams": [{"id": "t1", "team_type": "support"}],
///                  "projects": [{"id": "op1", "team_type": "sales"}]}
///
/// `preset` is the person's resolved preset (rules 2 to 4), `teams` the team types of the person's teams, `projects`
/// the team type of each organization project that has one.
public enum CallAnalysisTeamType {
    public typealias Resolved = CallAnalysisRuns.Resolved
    public typealias Source = CallAnalysisRuns.Source

    /// The sources the server may answer (rules 2 to 4).
    public static let serverSources: Set<Source> = [.team, .orgDefaultNoTeam, .orgDefaultManyTeams]

    /// The `analysis` block of one organization in `/v1/me`, as far as resolution needs it.
    public struct Block: Equatable, Sendable {
        /// The server's resolved preset and its source, as sent ("" when missing).
        public var preset = "", source = ""
        /// The team types of the person's teams in this organization, as sent.
        public var teamPresets: [String] = []
        /// Organization project id (lowercased) -> its team type.
        public var projectTypes: [String: String] = [:]
        public init(preset: String = "", source: String = "", teamPresets: [String] = [], projectTypes: [String: String] = [:]) {
            self.preset = preset; self.source = source; self.teamPresets = teamPresets
            self.projectTypes = Dictionary(projectTypes.map { ($0.key.lowercased(), $0.value) }, uniquingKeysWith: { a, _ in a })
        }
    }

    /// The block of an organization entry of `/v1/me`; nil when there is none (an older server).
    public static func block(_ v: Any?) -> Block? {
        guard let o = v as? [String: Any] else { return nil }
        let p = (o["preset"] as? [String: Any]) ?? [:]
        let teams = ((o["teams"] as? [Any]) ?? []).compactMap { ($0 as? [String: Any])?["team_type"] as? String }
        var projects: [String: String] = [:]
        for e in (o["projects"] as? [Any]) ?? [] {
            guard let d = e as? [String: Any], let id = d["id"] as? String, !id.isEmpty, let t = d["team_type"] as? String else { continue }
            projects[id.lowercased()] = projects[id.lowercased()] ?? t
        }
        return Block(preset: (p["key"] as? String) ?? "", source: (p["source"] as? String) ?? "", teamPresets: teams, projectTypes: projects)
    }

    /// The organization a call belongs to, as far as the Mac knows it.
    public enum CallOrg: Equatable {
        /// The account is known: the organization the call's sync goes to (nil when there is none).
        case known(PacenoteServer.Org?)
        /// The account is not known (signed out, `/v1/me` never fetched): the call's organization id from what is on
        /// this Mac, "" when it goes to the personal space by default. Personal or team cannot be told apart here.
        case unknownAccount(id: String)

        public var org: PacenoteServer.Org? { if case .known(let o) = self { return o }; return nil }
    }

    /// The organization a call belongs to: the one its sync goes to (`PacenoteServer.orgForCall`: the stored one,
    /// else the personal one for a call synced before 0.17.0, else the project's `homeOrg`, else the default
    /// organization), so resolution and sync never disagree. With no account known, the same order on what is stored on
    /// this Mac.
    public static func callOrg(project: Project?, me: PacenoteServer.Me?, stored: String, onServer: Bool) -> CallOrg {
        guard let me else {
            if !stored.isEmpty { return .unknownAccount(id: stored) }
            if onServer { return .unknownAccount(id: "") }      // synced before 0.17.0: always the personal organization
            return .unknownAccount(id: project?.homeOrg ?? "")
        }
        return .known(me.org(PacenoteServer.orgForCall(stored: stored, onServer: onServer, linkedOrg: project?.homeOrg ?? "", me: me)))
    }

    /// The call's preset and source (7.4), first match wins. `call` is the call's organization (`callOrg`),
    /// `personalChoice` the person's choice in Settings > Team for the personal space.
    public static func resolve(project: Project?, call: CallOrg, personalChoice: String, rules: CallAnalysisPresets.File) -> Resolved {
        let known = Set(rules.presets.map(\.key))
        let regular = Resolved(preset: fallbackPreset(rules), source: .regularFallback)
        let org: PacenoteServer.Org
        switch call {
        case .unknownAccount(let id):
            // no account known: any organization id (stored, moved or linked project) may be a team organization, so
            // the call is an organization call with no block (rule 6, fails closed); none at all is the personal space
            return id.isEmpty ? personal(personalChoice, rules: rules) : regular
        case .known(nil):
            // no organization in /v1/me for the call: an organization project still means an organization call (rule 6)
            return project?.linkedToOrgProject == true ? regular : personal(personalChoice, rules: rules)
        case .known(let o?):
            org = o
        }
        if org.isPersonal { return personal(personalChoice, rules: rules) }                      // rule 5
        guard let b = org.analysis else { return regular }                                         // rule 6
        if let p = project, p.linkedToOrgProject, p.orgProjectOrg.lowercased() == org.id.lowercased(),
           let t = b.projectTypes[p.orgProjectID.lowercased()], known.contains(t) {
            return Resolved(preset: t, source: .project)                                          // rule 1
        }
        if let s = Source(rawValue: b.source), serverSources.contains(s), known.contains(b.preset) {
            return Resolved(preset: b.preset, source: s)                                          // rules 2 to 4
        }
        return regular
    }

    /// The presets of the person's teams that count as team presets of this call (`team_choice` on a re-analysis):
    /// only when the call resolved by membership (7.4 rules 2 to 4). Empty for a project's preset, the personal space
    /// and the fallback, so there a run with another preset is "For me only". Known keys only, no repeats, in the
    /// block's order. The list must agree with the source: none with `org_default_no_team`, only the resolved preset
    /// with `team` (all the person's teams share it), so a contradictory block never adds a shareable run.
    public static func teamPresets(resolved: Resolved, call: CallOrg, rules: CallAnalysisPresets.File) -> [String] {
        guard serverSources.contains(resolved.source), let org = call.org, !org.isPersonal, let b = org.analysis else { return [] }
        let known = Set(rules.presets.map(\.key))
        var out: [String] = []
        for t in b.teamPresets where known.contains(t) && !out.contains(t) {
            switch resolved.source {
            case .orgDefaultNoTeam: continue
            case .team where t != resolved.preset: continue
            default: out.append(t)
            }
        }
        return out
    }

    /// One entry of "Analyse again with..." (5.2): the preset, the source its run would get, and whether it is the
    /// call's current preset.
    public struct Option: Equatable, Sendable {
        public var preset: String, source: Source, current: Bool
        public init(preset: String, source: Source, current: Bool) { self.preset = preset; self.source = source; self.current = current }
        /// Labelled "For me only" (never shared).
        public var forMeOnly: Bool { source == .personChoice }
    }

    /// "Analyse again with...": the person's team presets first, then the rest of the file's presets in file order;
    /// each with the source `CallAnalysisRuns.source` gives it, so the menu and the stored run never disagree.
    public static func again(resolved: Resolved, teamPresets: [String], rules: CallAnalysisPresets.File) -> [Option] {
        let keys = rules.presets.map(\.key)
        let team = teamPresets.filter { keys.contains($0) }
        var order: [String] = []
        for k in team + keys where !order.contains(k) { order.append(k) }
        return order.map {
            Option(preset: $0, source: CallAnalysisRuns.source(preset: $0, resolved: resolved, teamPresets: team), current: $0 == resolved.preset)
        }
    }

    /// A9: the call's resolution and the person's team presets in one step, the same for the job (CallAnalysisService)
    /// and the call page's menu, so what the menu says and what the run stores never diverge. `personalChoice` is ""
    /// until Settings > Team exists (A19).
    public static func forCall(project: Project?, me: PacenoteServer.Me?, stored: String, onServer: Bool,
                               personalChoice: String = "", rules: CallAnalysisPresets.File) -> (resolved: Resolved, teamPresets: [String]) {
        let call = callOrg(project: project, me: me, stored: stored, onServer: onServer)
        let r = resolve(project: project, call: call, personalChoice: personalChoice, rules: rules)
        return (r, teamPresets(resolved: r, call: call, rules: rules))
    }

    static func fallbackPreset(_ rules: CallAnalysisPresets.File) -> String {
        rules.preset("regular") != nil ? "regular" : (rules.preset(rules.defaultPreset) != nil ? rules.defaultPreset : rules.presets.first?.key ?? "regular")
    }

    static func personal(_ choice: String, rules: CallAnalysisPresets.File) -> Resolved {
        let p = rules.preset(choice) != nil ? choice : (rules.preset(rules.defaultPreset) != nil ? rules.defaultPreset : fallbackPreset(rules))
        return Resolved(preset: p, source: .personal)
    }
}
