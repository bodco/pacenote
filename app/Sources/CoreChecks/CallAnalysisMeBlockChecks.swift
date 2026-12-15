import Foundation
import LiveTipsCore

/// PB-15 A13 (spec docs/specs/PB-15-call-analysis-presets.md, 7.4, 6.1, 6.5, 5.4; server S2, openapi MeAnalysis): the
/// `/v1/me` `analysis` block in the app. Parsing of `policy`, `evidence_since`, the epoch and the default preset in the
/// server's own shape; the cache of the last `/v1/me` that an offline Mac uses (bound to the signed-in person, cleared
/// with the session); rule 6 (`regular_fallback`) when the block is absent; the Decision 6 (a) default switching from
/// the release-1 rule ("member of an organization") to the block's answer ("the organization has set a team type or an
/// organization default").
func callAnalysisMeBlockPB15() {
    typealias T = CallAnalysisTeamType
    typealias Cache = CallAnalysisMeCache
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let text = try? String(contentsOf: repo.appendingPathComponent("rules/call-analysis.yaml"), encoding: .utf8) else {
        expect(false, "PB-15 A13: rules/call-analysis.yaml not found"); return
    }
    let rules = CallAnalysisPresets.parse(text)

    // the block as the server sends it (analysis_policy.me_block: Python isoformat with microseconds)
    func block(policy: Any? = "scores", since: Any? = NSNull(), epoch: Any? = 3, def: Any? = "regular", preset: Any? = "support",
               source: Any? = "team", teams: [Any] = [["team_id": "t1", "team_type": "support"]],
               projects: [Any] = [["project_id": "op1", "team_type": "sales"], ["project_id": "op2", "team_type": NSNull()]]) -> [String: Any] {
        var b: [String: Any] = ["team_types": teams, "project_types": projects]
        if let policy { b["policy"] = policy }
        if let since { b["evidence_since"] = since }
        if let epoch { b["epoch"] = epoch }
        if let def { b["default_preset"] = def }
        if let preset { b["preset"] = preset }
        if let source { b["preset_source"] = source }
        return b
    }
    func date(_ s: String) -> Date? {
        let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f.date(from: s)
    }

    // 1. parsing: every field of the block
    let full = T.block(block(policy: "evidence", since: "2026-12-04T10:15:30.123456+00:00"))
    expect(full == T.Block(preset: "support", source: "team", teamPresets: ["support"], projectTypes: ["op1": "sales"],
                           policy: .evidence, evidenceSince: date("2026-12-04T10:15:30.123Z"), epoch: 3, defaultPreset: "regular"),
           "PB-15 A13: the whole block in the server's shape (\(String(describing: full)))")
    expect(T.block(block(policy: "scores"))?.policy == .scores && T.block(block(policy: "off"))?.policy == .off,
           "PB-15 A13: the three policy levels")
    expect(T.block(block(policy: "evidence", since: "2026-12-04T10:15:30+00:00"))?.evidenceSince == date("2026-12-04T10:15:30.000Z"),
           "PB-15 A13: evidence_since without a fraction")
    expect(T.block(block(policy: "evidence", since: "2026-12-04T10:15:30.5Z"))?.evidenceSince == date("2026-12-04T10:15:30.500Z"),
           "PB-15 A13: evidence_since with Z and one fraction digit")
    // fails closed: an unknown or missing policy is off; evidence with no readable evidence_since shares no text (scores)
    expect(T.block(block(policy: "everything"))?.policy == .off && T.block(block(policy: nil))?.policy == .off
           && T.block(block(policy: 2))?.policy == .off, "PB-15 A13: an unknown or missing policy is off")
    for bad in [NSNull(), "yesterday", "", 1733307330] as [Any] {
        let b = T.block(block(policy: "evidence", since: bad))
        expect(b?.policy == .scores && b?.evidenceSince == nil, "PB-15 A13: evidence with evidence_since \(bad) is scores")
    }
    expect(T.block(block(policy: "evidence", since: nil))?.policy == .scores, "PB-15 A13: evidence without evidence_since is scores")
    // evidence_since only belongs to evidence: at a lower level it is not kept
    expect(T.block(block(policy: "scores", since: "2026-12-04T10:15:30Z"))?.evidenceSince == nil, "PB-15 A13: no evidence_since at scores")
    expect(T.block(block(epoch: nil))?.epoch == 0 && T.block(block(epoch: "7"))?.epoch == 0 && T.block(block(epoch: -2))?.epoch == 0,
           "PB-15 A13: a missing or unreadable epoch is 0")
    expect(T.block(block(epoch: 12))?.epoch == 12, "PB-15 A13: the epoch")
    expect(T.block(block(def: nil))?.defaultPreset == "" && T.block(block(def: "sales"))?.defaultPreset == "sales",
           "PB-15 A13: the default preset as sent")
    // a personal organization gets null; an older server sends nothing
    let me0 = PacenoteServer.me(["user": ["id": "u1", "email": "mike@example.com"], "default_org_id": "acme", "organizations": [
        ["id": "p1", "kind": "personal", "analysis": NSNull()], ["id": "acme", "kind": "team", "analysis": block()],
        ["id": "oldco", "kind": "team"]]])
    expect(me0?.org("p1")?.analysis == nil && me0?.org("oldco")?.analysis == nil && me0?.org("acme")?.analysis?.policy == .scores,
           "PB-15 A13: null and absent blocks are nil")

    // 2. rule 6 when the block is absent: Regular with regular_fallback, never a shareable source
    func resolve(_ me: PacenoteServer.Me?, org: String) -> CallAnalysisRuns.Resolved {
        var p = Project(name: "Weekly sync", slug: "weekly-sync", root: "/p"); p.orgID = org
        return T.forCall(project: p, me: me, stored: "", onServer: false, rules: rules).resolved
    }
    expect(resolve(me0, org: "oldco") == .init(preset: "regular", source: .regularFallback), "PB-15 A13: no block, regular_fallback")
    expect(resolve(me0, org: "acme") == .init(preset: "support", source: .team), "PB-15 A13: the block's answer")

    // 3. the cache: the last /v1/me, trimmed to what analysis needs, bound to the person
    guard let me = me0 else { expect(false, "PB-15 A13: the canned /v1/me parses"); return }
    var named = me; named.name = "Mike Smith"
    named.orgs[1].name = "Acme"; named.orgs[1].visibleTo = ["team_lead"]; named.orgs[1].allowPrivateCalls = false
    guard let data = Cache.encode(named) else { expect(false, "PB-15 A13: the cache encodes"); return }
    let saved = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
    let raw = String(decoding: data, as: UTF8.self)
    expect(!raw.contains("Mike") && !raw.contains("mike@example.com") && !raw.contains("Acme") && !raw.contains("visible")
           && !raw.contains("allow_private"), "PB-15 A13: the cache holds no name, email or other policy (\(raw))")
    expect(saved["user_id"] as? String == "u1", "PB-15 A13: the cache names its person")
    let back = Cache.decode(data, userID: "U1")
    expect(back?.userID == "u1" && back?.defaultOrgID == "acme" && back?.orgs.map(\.id) == ["p1", "acme", "oldco"]
           && back?.orgs.map(\.kind) == ["personal", "team", "team"], "PB-15 A13: ids, kinds and the default organization come back")
    expect(back?.org("acme")?.analysis == me.org("acme")?.analysis && back?.org("oldco")?.analysis == nil && back?.org("p1")?.analysis == nil,
           "PB-15 A13: the blocks come back as they were (\(String(describing: back?.org("acme")?.analysis)))")
    // an evidence block keeps its moment through the cache
    var ev = me; ev.orgs[1].analysis = T.block(block(policy: "evidence", since: "2026-12-04T10:15:30.123456+00:00"))
    let evBack = Cache.decode(Cache.encode(ev), userID: "u1")?.org("acme")?.analysis
    expect(evBack?.policy == .evidence && evBack?.evidenceSince == ev.orgs[1].analysis?.evidenceSince,
           "PB-15 A13: evidence_since survives the cache (\(String(describing: evBack)))")
    // another person, no person, a broken file: nothing
    expect(Cache.decode(data, userID: "u2") == nil && Cache.decode(data, userID: "") == nil, "PB-15 A13: another person's cache is not used")
    expect(Cache.decode(nil, userID: "u1") == nil && Cache.decode(Data("{".utf8), userID: "u1") == nil
           && Cache.decode(Data("{\"v\": 99, \"user_id\": \"u1\", \"organizations\": []}".utf8), userID: "u1") == nil,
           "PB-15 A13: a missing, broken or newer cache is not used")
    var noID = me; noID.userID = ""
    expect(Cache.encode(noID) == nil, "PB-15 A13: no cache without the person's id")

    // 4. which /v1/me analysis uses: the live one, else the cache of the same person, never without a session
    expect(Cache.pick(live: me, cached: back, sessionUserID: "u1") == me, "PB-15 A13: online, the live /v1/me")
    expect(Cache.pick(live: nil, cached: back, sessionUserID: "u1") == back, "PB-15 A13: offline, the last values")
    expect(Cache.pick(live: nil, cached: back, sessionUserID: "u2") == nil && Cache.pick(live: nil, cached: back, sessionUserID: nil) == nil
           && Cache.pick(live: nil, cached: back, sessionUserID: "") == nil, "PB-15 A13: signed out, locked or another person: no cache")
    // offline, the call resolves as it did online (not regular_fallback)
    let offline = Cache.pick(live: nil, cached: back, sessionUserID: "u1")
    expect(resolve(offline, org: "acme") == .init(preset: "support", source: .team) && resolve(offline, org: "oldco").source == .regularFallback,
           "PB-15 A13: offline, the cached block resolves the call")
    // a good fetch replaces the cache: a block the server no longer sends gives rule 6
    var gone = me; gone.orgs[1].analysis = nil
    let replaced = Cache.decode(Cache.encode(gone), userID: "u1")
    expect(resolve(replaced, org: "acme").source == .regularFallback, "PB-15 A13: a block gone from /v1/me is gone from the cache")

    // 5. the Decision 6 (a) default: the block's answer, the release-1 rule only where there is no block
    func meWith(_ orgs: [[String: Any]]) -> PacenoteServer.Me? {
        PacenoteServer.me(["user": ["id": "u1", "email": "mike@example.com"], "organizations": [["id": "p1", "kind": "personal"]] + orgs])
    }
    let J = CallAnalysisJob.self
    let unset = block(def: "regular", teams: [["team_id": "t1", "team_type": "regular"]], projects: [["project_id": "op1", "team_type": NSNull()]])
    expect(!J.autoDefault(meWith([])) && !J.autoDefault(nil), "PB-15 A13: personal space only or no account: off")
    expect(!J.autoDefault(meWith([["id": "acme", "kind": "team", "analysis": unset]])),
           "PB-15 A13: an organization that has set nothing: off")
    expect(!J.autoDefault(meWith([["id": "acme", "kind": "team", "analysis": block(def: "regular", teams: [], projects: [])]])),
           "PB-15 A13: no team, no default, no project type: off")
    expect(J.autoDefault(meWith([["id": "acme", "kind": "team", "analysis": block(def: "support", teams: [], projects: [])]])),
           "PB-15 A13: an organization default: on")
    expect(J.autoDefault(meWith([["id": "acme", "kind": "team", "analysis": block(def: "regular", teams: [["team_id": "t1", "team_type": "sales"]], projects: [])]])),
           "PB-15 A13: a team type: on")
    expect(J.autoDefault(meWith([["id": "acme", "kind": "team", "analysis": block(def: "regular", teams: [], projects: [["project_id": "op1", "team_type": "cs"]])]])),
           "PB-15 A13: an organization project's team type: on")
    expect(J.autoDefault(meWith([["id": "acme", "kind": "team", "analysis": unset], ["id": "globex", "kind": "team", "analysis": block(def: "cs")]])),
           "PB-15 A13: any organization that has set one: on")
    // an older server (no block): the release-1 rule stays, member of an organization: on
    expect(J.autoDefault(meWith([["id": "oldco", "kind": "team"]])), "PB-15 A13: no block, the release-1 rule")
    // the policy level does not matter for the person's own analysis (6.1: separate from the lead view)
    expect(J.autoDefault(meWith([["id": "acme", "kind": "team", "analysis": block(policy: "off", def: "sales")]])),
           "PB-15 A13: policy off, a team type still turns the person's analysis on")
    // offline, the cached block answers the same
    expect(J.autoDefault(offline) == J.autoDefault(me), "PB-15 A13: offline, the same default")
    // 6. the app's wiring (source pins: the app target is not run here): the cache is saved after a good /v1/me, cleared
    // at sign-out, and every call analysis reader uses analysisMe, never the bare `me`
    func source(_ rel: String) -> String {
        (try? String(contentsOf: repo.appendingPathComponent("app/Sources/LiveTips/" + rel), encoding: .utf8)) ?? ""
    }
    let acct = source("PacenoteAccount.swift")
    expect(acct.contains("me = m\n            saveAnalysisSnapshot(m)") && acct.contains("saveAnalysisSnapshot(nil)")
           && acct.contains("CallAnalysisMeCache.pick(live: me, cached: analysisSnapshot, sessionUserID: session?.userID)")
           && acct.contains("BackgroundIO.saveQueue.async") && acct.contains("Task.detached(priority: .utility)"),
           "PB-15 A13: PacenoteAccount saves, clears and picks the cache off the main thread")
    for f in ["CallAnalysisService.swift", "CallAnalysisSectionView.swift", "SettingsView.swift"] {
        let s = source(f)
        expect(s.contains("analysisMe") && !s.contains("memberOfOrganization("), "PB-15 A13: \(f) reads analysisMe and the new default")
    }
    expect(!source("CallAnalysisService.swift").contains("me: PacenoteAccount.shared.me,"), "PB-15 A13: no bare me for resolution")

    // the person's own setting wins
    expect(J.autoOn(setting: false, me: meWith([["id": "acme", "kind": "team", "analysis": block(def: "cs")]])) == false
           && J.autoOn(setting: true, me: meWith([])) == true && J.autoOn(setting: nil, me: meWith([["id": "acme", "kind": "team", "analysis": unset]])) == false,
           "PB-15 A13: analysis.auto as the person left it wins over the default")
}
