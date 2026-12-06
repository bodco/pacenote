import Foundation
import LiveTipsCore

/// PB-15 A5 (spec docs/specs/PB-15-call-analysis-presets.md, 7.4, 5.2, 9): the app's side of preset resolution, from a
/// canned /v1/me. An organization project with a team type wins (rule 1); the server's resolved preset and source are
/// taken as given (rules 2 to 4, including org_default_no_team and org_default_many_teams), but only a known source and
/// preset; the personal space uses the person's choice (rule 5); an organization call with no `analysis` block gives
/// Regular with regular_fallback (rule 6); "Analyse again" lists the person's team presets first and marks them
/// team_choice, only where the call resolved by membership.
func callAnalysisTeamTypePB15() {
    typealias T = CallAnalysisTeamType
    typealias R = CallAnalysisRuns.Resolved
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let text = try? String(contentsOf: repo.appendingPathComponent("rules/call-analysis.yaml"), encoding: .utf8) else {
        expect(false, "PB-15 A5: rules/call-analysis.yaml not found"); return
    }
    let rules = CallAnalysisPresets.parse(text)
    expect(rules.presets.map(\.key) == ["regular", "sales", "project", "cs", "recruiting", "support"], "PB-15 A5: the six presets")

    // a canned /v1/me: personal space, one team (Acme), no team (Globex), teams of different types (Initech), an older
    // server without the block (Oldco), and a block whose answer is not one of rules 2 to 4 (Weird). A13: the block in
    // the server's own shape (S2, server openapi MeAnalysis): flat `preset` and `preset_source`, `team_types` with
    // `team_id`, `project_types` with `project_id` (the spec's 7.4 example lists the content, not the keys)
    func block(_ key: Any?, _ source: Any?, teams: [Any] = [], projects: [Any] = []) -> [String: Any] {
        var b: [String: Any] = ["policy": "off", "evidence_since": NSNull(), "epoch": 1, "default_preset": "regular"]
        if let key { b["preset"] = key }
        if let source { b["preset_source"] = source }
        func renamed(_ list: [Any], _ id: String) -> [Any] {
            list.map { e -> Any in
                guard var d = e as? [String: Any] else { return e }
                if let v = d.removeValue(forKey: "id") { d[id] = v }
                return d
            }
        }
        b["team_types"] = renamed(teams, "team_id")
        b["project_types"] = renamed(projects, "project_id")
        return b
    }
    func org(_ id: String, _ name: String, _ kind: String, _ analysis: Any?) -> [String: Any] {
        var o: [String: Any] = ["id": id, "name": name, "kind": kind, "org_role": "member", "plan": "team"]
        if let analysis { o["analysis"] = analysis }
        return o
    }
    let canned: [String: Any] = ["user": ["id": "u1", "email": "mike@example.com", "name": "Mike"], "default_org_id": "acme",
        "organizations": [
            org("p1", "Mike", "personal", block("sales", "team", teams: [["id": "x", "team_type": "sales"]])),
            org("acme", "Acme", "team", block("support", "team",
                teams: [["id": "t1", "team_type": "support"], ["id": "t2", "team_type": "support"]],
                projects: [["id": "op1", "team_type": "sales"], ["id": "op2", "team_type": "astrology"], ["id": "op3"],
                           ["id": "OP4", "team_type": "recruiting"]])),
            org("globex", "Globex", "team", block("regular", "org_default_no_team")),
            org("initech", "Initech", "team", block("regular", "org_default_many_teams",
                teams: [["id": "t3", "team_type": "support"], ["id": "t4", "team_type": "sales"], ["id": "t5", "team_type": "astrology"],
                        ["id": "t6", "team_type": "sales"], "support"])),
            org("hooli", "Hooli", "team", block("regular", "org_default_no_team", teams: [["id": "t7", "team_type": "sales"]])),
            org("umbrella", "Umbrella", "team", block("support", "team",
                teams: [["id": "t8", "team_type": "support"], ["id": "t9", "team_type": "sales"]])),
            org("oldco", "Oldco", "team", nil),
            org("weird1", "Weird", "team", block("support", "project")),
            org("weird2", "Weird", "team", block("support", "person_choice")),
            org("weird3", "Weird", "team", block("support", "team_choice")),
            org("weird4", "Weird", "team", block("astrology", "team")),
            org("weird5", "Weird", "team", block(nil, "team")),
            org("weird6", "Weird", "team", block("support", nil)),
            org("weird7", "Weird", "team", block(7, ["team"])),
            org("weird8", "Weird", "team", "not a block"),
        ]]
    guard let me = PacenoteServer.me(canned) else { expect(false, "PB-15 A5: the canned /v1/me parses"); return }

    // the block read from /v1/me
    expect(me.org("acme")?.analysis == T.Block(preset: "support", source: "team", teamPresets: ["support", "support"],
                                                projectTypes: ["op1": "sales", "op2": "astrology", "op4": "recruiting"],
                                                policy: .off, evidenceSince: nil, epoch: 1, defaultPreset: "regular"),
           "PB-15 A5: the block of /v1/me (\(String(describing: me.org("acme")?.analysis)))")
    expect(me.org("oldco")?.analysis == nil && me.org("weird8")?.analysis == nil, "PB-15 A5: no block from an older server")
    expect(PacenoteServer.me(["user": ["email": "a@b.c"], "organizations": [["id": "o1", "kind": "team"]]])?.orgs.first?.analysis == nil,
           "PB-15 A5: a server before the block: nil")

    func project(org: String = "", linked: String = "", linkedOrg: String = "") -> Project {
        var p = Project(name: "Weekly sync", slug: "weekly-sync", root: "/p")
        p.orgID = org; p.orgProjectID = linked; p.orgProjectOrg = linkedOrg
        return p
    }
    func resolve(_ p: Project?, stored: String = "", onServer: Bool = false, choice: String = "", in m: PacenoteServer.Me? = me) -> R {
        T.resolve(project: p, call: T.callOrg(project: p, me: m, stored: stored, onServer: onServer), personalChoice: choice, rules: rules)
    }
    func check(_ got: R, _ preset: String, _ source: CallAnalysisRuns.Source, _ why: String) {
        expect(got == R(preset: preset, source: source), "PB-15 A5: \(why) gives \(preset) / \(source.rawValue) (\(got.preset) / \(got.source.rawValue))")
    }

    // rule 1: an organization project with a team type wins over the server's answer
    check(resolve(project(linked: "op1", linkedOrg: "acme")), "sales", .project, "an org project with a team type")
    check(resolve(project(linked: "op4", linkedOrg: "acme")), "recruiting", .project, "an org project id in another case")
    check(resolve(project(linked: "op3", linkedOrg: "acme")), "support", .team, "an org project without a team type")
    check(resolve(project(linked: "op2", linkedOrg: "acme")), "support", .team, "an org project with an unknown team type")
    check(resolve(project(linked: "op9", linkedOrg: "acme")), "support", .team, "an org project the block does not list")
    // the call stays in Acme (synced there) while the project is now linked to Initech: Acme's op1 type does not apply
    check(resolve(project(linked: "op1", linkedOrg: "initech"), stored: "acme"), "support", .team,
          "a call in another organization than the project's link")
    check(resolve(project(linked: "op1", linkedOrg: "initech")), "regular", .orgDefaultManyTeams, "a project linked in Initech")

    // rules 2 to 4: the server's answer as given
    check(resolve(project(org: "acme")), "support", .team, "one team (or teams of one type)")
    check(resolve(nil), "support", .team, "no project, the default organization")
    check(resolve(project(org: "globex")), "regular", .orgDefaultNoTeam, "no team")
    check(resolve(project(org: "initech")), "regular", .orgDefaultManyTeams, "teams of different types")
    // an answer that is not rules 2 to 4, or not a preset of the file, is never taken (fails closed)
    for w in ["weird1", "weird2", "weird3", "weird4", "weird5", "weird6", "weird7"] {
        check(resolve(project(org: w)), "regular", .regularFallback, "\(w)'s answer")
    }

    // rule 5: personal space, the person's choice
    check(resolve(project(org: "p1"), choice: "recruiting"), "recruiting", .personal, "the personal space")
    check(resolve(project(org: "p1")), "regular", .personal, "the personal space with no choice")
    check(resolve(project(org: "p1"), choice: "astrology"), "regular", .personal, "the personal space with an unknown choice")
    var personalDefault = me; personalDefault.defaultOrgID = "p1"
    check(resolve(nil, choice: "cs", in: personalDefault), "cs", .personal, "no project, new calls go to the personal space")
    check(resolve(project(), choice: "support", in: nil), "support", .personal, "signed out, a local project")

    // rule 6: an organization call with no block
    check(resolve(project(org: "oldco"), choice: "sales"), "regular", .regularFallback, "an older server")
    check(resolve(project(linked: "op1", linkedOrg: "oldco")), "regular", .regularFallback, "an org project with no block")
    check(resolve(project(linked: "op1", linkedOrg: "acme"), in: nil), "regular", .regularFallback, "signed out, an org project")
    // no account known (signed out, never fetched): any organization id on this Mac is an organization call with no
    // block, since personal and team cannot be told apart there (fails closed)
    check(resolve(project(org: "acme"), choice: "sales", in: nil), "regular", .regularFallback, "signed out, a project moved to an organization")
    check(resolve(project(org: "p1"), choice: "sales", in: nil), "regular", .regularFallback, "signed out, a project moved to an id not known as personal")
    check(resolve(project(), stored: "acme", choice: "sales", in: nil), "regular", .regularFallback, "signed out, a call stored in an organization")
    check(resolve(nil, stored: "acme", choice: "sales", in: nil), "regular", .regularFallback, "signed out, no project, a stored organization")
    check(resolve(project(), choice: "sales", in: nil), "sales", .personal, "signed out, no organization at all")
    // synced before 0.17.0: always the personal organization (orgForCall), even for a project moved later
    check(resolve(project(org: "acme"), onServer: true, choice: "cs", in: nil), "cs", .personal, "signed out, a call synced before 0.17.0")
    check(resolve(project(org: "acme"), onServer: true, choice: "cs"), "cs", .personal, "a call synced before 0.17.0")
    // a team organization the person left: the call goes home to the personal space (orgForCall), so rule 5
    check(resolve(project(org: "gone"), stored: "gone", choice: "project"), "project", .personal, "an organization the person left")

    // the presets of the person's teams count only where the call resolved by membership
    func teams(_ p: Project?, stored: String = "", in m: PacenoteServer.Me? = me) -> [String] {
        let o = T.callOrg(project: p, me: m, stored: stored, onServer: false)
        return T.teamPresets(resolved: T.resolve(project: p, call: o, personalChoice: "", rules: rules), call: o, rules: rules)
    }
    expect(teams(project(org: "acme"), in: nil).isEmpty && teams(nil, stored: "initech", in: nil).isEmpty,
           "PB-15 A5: signed out, no team presets")
    // a block whose team list contradicts its source never adds a team_choice run
    expect(teams(project(org: "hooli")).isEmpty, "PB-15 A5: no team but teams listed: no team presets (\(teams(project(org: "hooli"))))")
    expect(teams(project(org: "umbrella")) == ["support"], "PB-15 A5: one team type but other types listed: only the resolved one (\(teams(project(org: "umbrella"))))")
    expect(teams(project(org: "initech")) == ["support", "sales"], "PB-15 A5: many teams, known types once each in order (\(teams(project(org: "initech"))))")
    expect(teams(project(org: "acme")) == ["support"], "PB-15 A5: one team")
    expect(teams(project(org: "globex")).isEmpty, "PB-15 A5: no team")
    expect(teams(project(linked: "op1", linkedOrg: "acme")).isEmpty, "PB-15 A5: a project's preset, no team_choice")
    expect(teams(project(org: "p1")).isEmpty && teams(project(org: "oldco")).isEmpty && teams(project(org: "weird3")).isEmpty,
           "PB-15 A5: personal space, older server and a refused answer: no team presets")

    // "Analyse again with...": team presets first, marked team_choice; the call's own preset keeps its source
    func again(_ p: Project?, in m: PacenoteServer.Me? = me) -> [T.Option] {
        let o = T.callOrg(project: p, me: m, stored: "", onServer: false)
        let r = T.resolve(project: p, call: o, personalChoice: "", rules: rules)
        return T.again(resolved: r, teamPresets: T.teamPresets(resolved: r, call: o, rules: rules), rules: rules)
    }
    expect(!again(project(org: "initech"), in: nil).contains { $0.source == .teamChoice }, "PB-15 A5: signed out, no team_choice in the menu")
    let many = again(project(org: "initech"))
    expect(many.map(\.preset) == ["support", "sales", "regular", "project", "cs", "recruiting"],
           "PB-15 A5: many teams, team presets first (\(many.map(\.preset)))")
    expect(many.map(\.source) == [.teamChoice, .teamChoice, .orgDefaultManyTeams, .personChoice, .personChoice, .personChoice],
           "PB-15 A5: team_choice for the team presets (\(many.map(\.source.rawValue)))")
    expect(many.filter(\.current).map(\.preset) == ["regular"] && many.filter(\.forMeOnly).map(\.preset) == ["project", "cs", "recruiting"],
           "PB-15 A5: the call's preset marked, the rest For me only")
    let one = again(project(org: "acme"))
    expect(one.map(\.preset) == ["support", "regular", "sales", "project", "cs", "recruiting"] && one[0].current && one[0].source == .team
           && one.dropFirst().allSatisfy { $0.source == .personChoice && !$0.current }, "PB-15 A5: one team")
    let proj = again(project(linked: "op1", linkedOrg: "acme"))
    expect(proj.map(\.preset) == ["regular", "sales", "project", "cs", "recruiting", "support"]
           && proj.first { $0.preset == "sales" }?.source == .project && proj.first { $0.preset == "support" }?.source == .personChoice,
           "PB-15 A5: a project call re-run with the person's team preset is person_choice")
    let fb = again(project(org: "oldco"))
    expect(fb.first { $0.current }?.source == .regularFallback && fb.filter { !$0.current }.allSatisfy(\.forMeOnly),
           "PB-15 A5: rule 6, any other preset is person_choice")
    // the menu and the stored run agree
    let o = T.callOrg(project: project(org: "initech"), me: me, stored: "", onServer: false)
    let r = T.resolve(project: project(org: "initech"), call: o, personalChoice: "", rules: rules)
    let tp = T.teamPresets(resolved: r, call: o, rules: rules)
    for opt in many {
        expect(CallAnalysisRuns.source(preset: opt.preset, resolved: r, teamPresets: tp) == opt.source, "PB-15 A5: \(opt.preset) menu and run agree")
    }
}
