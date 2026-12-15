import Foundation
import LiveTipsCore

/// PB-15 A19 (spec docs/specs/PB-15-call-analysis-presets.md, 10.3, 6.1 "Who switches it" and "Consent", 7.4, owner
/// decisions 1, 3, 12 and 13; server S1 `analysis_policy.py`, `orgs.patch_team`): Settings > Team.
/// Who sees which control, per team organization: a team lead sets the type of the teams they lead only; owner, admin and
/// C-level set every team's type, the organization default and the lead's view; a member sets nothing (the page says
/// so); a personal space has no controls. The plan: raising the lead's view above "Nothing" needs the Team tab
/// (`manager_view`), lowering never does, team types and the default are not gated by it. Evidence: choosing it asks
/// for the confirmation, and no request body exists until the box is ticked. The owner's Home notice: owner of a team
/// organization whose block says `off`, the plan opens the Team tab, not dismissed on this Mac. The Settings search
/// entries jump to the page.
func callAnalysisTeamSettingsPB15() {
    typealias T = CallAnalysisTeamSettings
    typealias Policy = CallAnalysisTeamType.Policy
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let text = try? String(contentsOf: repo.appendingPathComponent("rules/call-analysis.yaml"), encoding: .utf8) else {
        expect(false, "PB-15 A19: rules/call-analysis.yaml not found"); return
    }
    let rules = CallAnalysisPresets.parse(text)

    // the organizations as /v1/me sends them (org_role, c_level, leads_teams, flags.teams, the analysis block)
    let acme = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", hooli = "99999999-9999-9999-9999-999999999999"
    let personalID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
    let t1 = "11111111-1111-1111-1111-111111111111", t2 = "22222222-2222-2222-2222-222222222222"
    let t3 = "33333333-3333-3333-3333-333333333333"
    func org(_ id: String, kind: String = "team", role: String = "member", cLevel: Bool = false, leads: [String] = [],
             teams: Bool = true, policy: String? = "off") -> [String: Any] {
        var g: [String: Any] = ["id": id, "name": "Acme", "kind": kind, "org_role": role, "plan": "team", "c_level": cLevel,
                                "leads_teams": leads, "flags": ["teams": teams]]
        if let policy {
            g["analysis"] = ["policy": policy, "evidence_since": policy == "evidence" ? "2026-12-04T10:15:30.123456+00:00" : NSNull(),
                             "epoch": 1, "default_preset": "regular", "preset": "regular", "preset_source": "org_default_no_team",
                             "team_types": [], "project_types": []]
        }
        return g
    }
    func me(_ orgs: [[String: Any]]) -> PacenoteServer.Me? {
        PacenoteServer.me(["user": ["id": "u1", "email": "mike@example.com", "name": "Mike"], "organizations": orgs])
    }
    func one(_ g: [String: Any]) -> PacenoteServer.Org? { me([g])?.orgs.first }

    // 1) who sees which control (10.3, 6.1 "Who switches it", Decision 3 (a))
    for role in ["owner", "admin"] {
        guard let o = one(org(acme, role: role)) else { expect(false, "PB-15 A19: \(role) parsed"); continue }
        let c = T.controls(o)
        expect(c.allTeams && c.orgDefault && c.leadView && c.any, "PB-15 A19: \(role): every team, the default and the lead's view")
        expect(c.setsTeam(t1) && c.setsTeam(t3.uppercased()), "PB-15 A19: \(role) sets any team's type, ids in any case")
    }
    if let o = one(org(acme, role: "member", cLevel: true)) {
        let c = T.controls(o)
        expect(c.allTeams && c.orgDefault && c.leadView, "PB-15 A19: C-level (a member by role): every team, the default and the lead's view")
    }
    if let o = one(org(acme, role: "member", leads: [t1.uppercased()])) {
        let c = T.controls(o)
        expect(!c.allTeams && c.setsTeam(t1) && !c.setsTeam(t2), "PB-15 A19: a team lead sets only the teams they lead")
        expect(!c.orgDefault && !c.leadView && c.any, "PB-15 A19: a team lead never sets the default or the lead's view")
    }
    if let o = one(org(acme, role: "member")) {
        let c = T.controls(o)
        expect(c == T.Controls() && !c.any && !c.setsTeam(t1), "PB-15 A19: a member sets nothing")
    }
    if let o = one(org(acme, role: "owner", teams: false)) {
        let c = T.controls(o)
        expect(!c.allTeams && c.orgDefault && c.leadView, "PB-15 A19: without the teams flag there are no team types to set, the rest stays")
    }
    if let o = one(org(personalID, kind: "personal", role: "owner", policy: nil)) {
        expect(!T.controls(o).any, "PB-15 A19: a personal space has no team controls (it has no teams or lead's view)")
    }
    // the page: shown when any organization gives a control, listing only those organizations, in /v1/me order
    let mixed = me([org(personalID, kind: "personal", role: "owner", policy: nil), org(acme, role: "member"),
                    org(hooli, role: "member", leads: [t2])])
    expect(T.orgs(mixed).map(\.id) == [hooli] && T.showsPage(mixed), "PB-15 A19: two organizations: only the one with a control (a lead in Hooli)")
    expect(!T.showsPage(me([org(personalID, kind: "personal", role: "owner", policy: nil), org(acme, role: "member")])),
           "PB-15 A19: a member everywhere: no Team page in the sidebar")
    expect(!T.showsPage(nil), "PB-15 A19: signed out: no Team page")
    // the teams a lead may set, in name order; every team for a manager
    let teams = OrgSetup.teams([["id": t2, "name": "Support", "team_type": "support"], ["id": t1, "name": "Field", "team_type": NSNull()],
                                ["id": t3, "name": "Accounts"]])
    expect(teams.first { $0.id == t2 }?.teamType == "support" && teams.first { $0.id == t1 }?.teamType == nil
           && teams.first { $0.id == t3 }?.teamType == nil, "PB-15 A19: GET /teams team_type is read (null and missing: the organization default)")
    if let lead = one(org(acme, leads: [t1])), let owner = one(org(acme, role: "owner")) {
        expect(T.teams(teams, controls: T.controls(lead)).map(\.id) == [t1], "PB-15 A19: a lead's list holds only their team")
        expect(T.teams(teams, controls: T.controls(owner)).map(\.name) == ["Accounts", "Field", "Support"], "PB-15 A19: an owner sees every team, name order")
    }

    // 2) the plan entitlement (Decision 13 (a)): a raise above Nothing needs the Team tab; lowering never does
    func enabled(_ cs: [T.Choice]) -> [Policy] { cs.filter(\.enabled).map(\.level) }
    expect(T.choices(current: .off, planOpen: true).map(\.level) == [.off, .scores, .evidence], "PB-15 A19: three choices, Nothing first")
    expect(enabled(T.choices(current: .off, planOpen: true)) == [.off, .scores, .evidence], "PB-15 A19: with the plan every level can be chosen")
    expect(enabled(T.choices(current: .off, planOpen: false)) == [.off], "PB-15 A19: without the plan only Nothing")
    expect(enabled(T.choices(current: .scores, planOpen: false)) == [.off, .scores], "PB-15 A19: without the plan, going down still works")
    expect(enabled(T.choices(current: .evidence, planOpen: false)) == [.off, .scores, .evidence], "PB-15 A19: without the plan, from evidence every lowering works")
    expect(T.step(from: .off, to: .scores, planOpen: false) == .needsPlan && T.step(from: .scores, to: .evidence, planOpen: false) == .needsPlan,
           "PB-15 A19: a raise without the plan is refused on the Mac (the server's 403 plan says the same)")
    expect(T.step(from: .evidence, to: .off, planOpen: false) == .send(.off) && T.step(from: .scores, to: .off, planOpen: false) == .send(.off),
           "PB-15 A19: lowering never needs the plan")
    expect(T.step(from: .scores, to: .scores, planOpen: true) == .nothing, "PB-15 A19: the same level sends nothing")
    expect(T.step(from: .off, to: .scores, planOpen: true) == .send(.scores), "PB-15 A19: Scores and criteria needs no confirmation")

    // Decision 12 (a), 1 (b): the switch turns the view on at Scores and criteria (preselected), evidence is apart
    expect(T.toggled(on: true, current: .off) == .scores, "PB-15 A19: turning the lead's view on preselects Scores and criteria")
    expect(T.step(from: .off, to: T.toggled(on: true, current: .off), planOpen: true) == .send(.scores),
           "PB-15 A19: turning it on sends scores, with no confirmation")
    expect(T.toggled(on: true, current: .evidence) == .evidence && T.toggled(on: true, current: .scores) == .scores,
           "PB-15 A19: a view already on keeps its level")
    expect(T.toggled(on: false, current: .evidence) == .off && T.toggled(on: false, current: .scores) == .off,
           "PB-15 A19: turning it off is Nothing")
    expect(T.step(from: .off, to: T.toggled(on: true, current: .off), planOpen: false) == .needsPlan,
           "PB-15 A19: without the plan the switch cannot turn the view on")

    // 3) evidence cannot be chosen without the ticked confirmation (6.1 "Consent")
    expect(T.step(from: .off, to: .evidence, planOpen: true) == .confirm && T.step(from: .scores, to: .evidence, planOpen: true) == .confirm,
           "PB-15 A19: choosing evidence opens the confirmation")
    expect(T.step(from: .evidence, to: .scores, planOpen: true) == .send(.scores), "PB-15 A19: going down from evidence needs no confirmation")
    expect(T.policyBody(.evidence, confirmed: false) == nil, "PB-15 A19: evidence without the tick has no request body")
    if let b = T.policyBody(.evidence, confirmed: true) {
        expect(Set(b.keys) == ["policy", "evidence_consent"] && b["policy"] as? String == "evidence" && b["evidence_consent"] as? Bool == true,
               "PB-15 A19: evidence with the tick sends the consent (server S1 needs evidence_consent)")
    } else { expect(false, "PB-15 A19: evidence with the tick has a body") }
    for p in [Policy.off, .scores] {
        let b = T.policyBody(p, confirmed: false)
        expect(b.map { Set($0.keys) } == ["policy"] && b?["policy"] as? String == p.rawValue, "PB-15 A19: \(p.rawValue) sends only the policy")
    }
    var confirm = T.EvidenceConfirm()
    expect(!confirm.canShare && confirm.body == nil, "PB-15 A19: Share evidence is disabled until the box is ticked")
    confirm.ticked = true
    expect(confirm.canShare && confirm.body?["evidence_consent"] as? Bool == true, "PB-15 A19: ticked: Share evidence sends the consent")

    // 4) team type and the default: the server's strict bodies (a known preset; null puts a team back on the default)
    let byType = T.teamTypeBody("support", rules: rules)
    expect(byType.map { Set($0.keys) } == ["team_type"] && byType?["team_type"] as? String == "support", "PB-15 A19: a team's type")
    let cleared = T.teamTypeBody(nil, rules: rules)
    expect(cleared.map { Set($0.keys) } == ["team_type"] && cleared?["team_type"] is NSNull,
           "PB-15 A19: Organization default sends team_type null (not a missing field)")
    expect(T.teamTypeBody("astrology", rules: rules) == nil && T.defaultBody("astrology", rules: rules) == nil,
           "PB-15 A19: a preset outside rules/call-analysis.yaml is never sent")
    let def = T.defaultBody("sales", rules: rules)
    expect(def.map { Set($0.keys) } == ["default_preset"] && def?["default_preset"] as? String == "sales", "PB-15 A19: the organization default")
    // the page reads the settings from GET /v1/orgs/{id}/analysis, not from the cached block
    let st = T.state(Data(#"{"policy": "evidence", "evidence_since": "2026-12-04T10:15:30.123456+00:00", "epoch": 4, "default_preset": "support"}"#.utf8))
    expect(st?.policy == .evidence && st?.defaultPreset == "support" && st?.epoch == 4 && st?.evidenceSince != nil,
           "PB-15 A19: GET analysis read in the server's shape")
    expect(T.state(Data(#"{"policy": "everything"}"#.utf8)) == nil && T.state(Data("[]".utf8)) == nil,
           "PB-15 A19: an unknown policy is not shown as a level (no guess)")
    // the answers
    expect(T.problemKey(status: 403, data: Data(#"{"type": "plan", "module": "manager_view"}"#.utf8)) == "team.err.plan",
           "PB-15 A19: 403 plan: the plan line")
    expect(T.problemKey(status: 403, data: Data()) == "team.only_leads", "PB-15 A19: 403: only leads, admins, owners and C-level")
    expect(T.problemKey(status: 200, data: Data()) == nil, "PB-15 A19: 200 is no problem")
    expect(T.problemKey(status: 422, data: Data()) == "team.err.server", "PB-15 A19: any other answer: the server's words")

    // 5) the owner's Home notice (Decision 12 (a)): "Call analysis is available. Set it up"
    let open: (String) -> Bool = { _ in true }
    expect(T.homeNotice(me([org(acme, role: "owner")]), planOpen: open, dismissed: [])?.id == acme, "PB-15 A19: owner, policy off: the notice")
    for (what, g) in [("admin", org(acme, role: "admin")), ("C-level", org(acme, cLevel: true)), ("lead", org(acme, leads: [t1])),
                      ("member", org(acme))] {
        expect(T.homeNotice(me([g]), planOpen: open, dismissed: []) == nil, "PB-15 A19: no notice for a \(what) (owner only)")
    }
    expect(T.homeNotice(me([org(acme, role: "owner", policy: "scores")]), planOpen: open, dismissed: []) == nil
           && T.homeNotice(me([org(acme, role: "owner", policy: "evidence")]), planOpen: open, dismissed: []) == nil,
           "PB-15 A19: no notice once the lead's view is on")
    expect(T.homeNotice(me([org(acme, role: "owner", policy: nil)]), planOpen: open, dismissed: []) == nil,
           "PB-15 A19: no notice from a server without the analysis block")
    expect(T.homeNotice(me([org(acme, role: "owner")]), planOpen: { _ in false }, dismissed: []) == nil,
           "PB-15 A19: no notice when the plan has no Team tab")
    expect(T.homeNotice(me([org(acme, role: "owner")]), planOpen: open, dismissed: [acme.uppercased()]) == nil,
           "PB-15 A19: Not now hides it for that organization")
    expect(T.homeNotice(me([org(personalID, kind: "personal", role: "owner")]), planOpen: open, dismissed: []) == nil,
           "PB-15 A19: never for a personal space")
    expect(T.homeNotice(me([org(acme, role: "owner"), org(hooli, role: "owner")]), planOpen: open, dismissed: [acme])?.id == hooli,
           "PB-15 A19: the next organization after one is dismissed")

    // 6) the Settings search finds the page (10.3)
    for (id, key) in [("team.type", "team.type"), ("team.leadView", "team.lead_view")] {
        let e = SettingsSearch.entries.first { $0.id == id }
        expect(e?.pane == "team" && e?.titleKey == key && e?.advanced == false, "PB-15 A19: settings search \(id) opens Settings > Team")
    }
    let words: (SettingsSearchEntry) -> [String] = { _ in [] }
    for q in ["team type", "standard", "evidence", "lead", "тип команди", "докази"] {
        expect(SettingsSearch.find(q, titles: words).contains { $0.pane == "team" }, "PB-15 A19: \"\(q)\" finds Settings > Team")
    }

    // 7) the texts of 10.3 in en.json and uk.json together, with no em dash
    func i18n(_ lang: String) -> [String: String] {
        let f = repo.appendingPathComponent("app/Resources/i18n/\(lang).json")
        return ((try? JSONSerialization.jsonObject(with: (try? Data(contentsOf: f)) ?? Data())) as? [String: Any] ?? [:]).compactMapValues { $0 as? String }
    }
    let en = i18n("en"), uk = i18n("uk")
    let keys = ["settings.tab.team", "settings.pane.team", "team.type", "team.type_hint", "team.type.follow", "team.org_default",
                "team.lead_view", "team.lead_view.off", "team.lead_view.scores", "team.lead_view.evidence", "team.lead_view_note",
                "team.evidence_confirm.title", "team.evidence_confirm.body", "team.evidence_confirm.check", "team.evidence_confirm.ok",
                "team.privacy_note", "team.only_leads", "team.err.plan", "team.err.server", "home.analysis_available"]
    for k in keys {
        expect(!(en[k] ?? "").isEmpty && !(uk[k] ?? "").isEmpty, "PB-15 A19: \(k) in en and uk")
        expect(!(en[k] ?? "").contains("\u{2014}") && !(uk[k] ?? "").contains("\u{2014}"), "PB-15 A19: \(k) has no em dash")
    }
    expect(en["team.evidence_confirm.check"] == "I confirm our people have been told and we may use call content for coaching.",
           "PB-15 A19: the confirmation's checkbox says the spec's words")
}
