import Foundation
import LiveTipsCore

/// PB-15 A17 (spec docs/specs/PB-15-call-analysis-presets.md, 6.5 read gate, 7.2, 7.3, 10.4, Decision 3 (a)): the calls
/// part of callAnalysisVisibilityPB15, the lead's Team tab calls and the colleague's call page.
/// Who: only a team lead or C-level of a team organization gets the analysis (admin or owner by role sees none); the
/// organization's policy `off`, a missing block (an older server) or a private call show nothing and ask for nothing.
/// The row: "Support 78%" for a scored part, "No score" for a part in another state, nothing for a call with no part.
/// The page: the score or the state and the criteria with their levels; the explanation, quotes with plain times and the
/// better phrase only at `evidence` and only on a call whose answer carries them; "Scores only for this call" for a call
/// read at `scores` under an `evidence` policy; never a summary, went well or next time line, a hard flag or a name.
/// The person's own page is not gated by the policy.
func callAnalysisVisibilityPB15() {
    typealias V = TeamCallAnalysis
    typealias Block = CallAnalysisTeamType.Block
    typealias Text = CallAnalysisSection.Text
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let yaml = try? String(contentsOf: repo.appendingPathComponent("rules/call-analysis.yaml"), encoding: .utf8) else {
        expect(false, "PB-15 A17: rules/call-analysis.yaml not found"); return
    }
    let rules = CallAnalysisPresets.parse(yaml)
    let orgID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"

    // 1) who gets the analysis in the Team tab (Decision 3 (a)), and at which level
    func org(role: String = "member", lead: Bool = false, cLevel: Bool = false, kind: String = "team",
             _ p: CallAnalysisTeamType.Policy?) -> PacenoteServer.Org {
        var o = PacenoteServer.Org(id: orgID, name: "Acme", kind: kind, role: role, plan: "team")
        o.cLevel = cLevel
        o.leadsTeams = lead ? ["t1"] : []
        o.analysis = p.map { Block(preset: "support", source: "team", policy: $0, evidenceSince: Date(timeIntervalSince1970: 1_796_000_000), epoch: 2) }
        return o
    }
    expect(V.level(org(lead: true, .scores)) == .scores && V.level(org(lead: true, .evidence)) == .evidence,
           "PB-15 A17: a team lead sees the analysis at scores and evidence")
    expect(V.level(org(cLevel: true, .scores)) == .scores, "PB-15 A17: C-level sees the analysis")
    for role in ["owner", "admin"] {
        expect(V.level(org(role: role, .evidence)) == nil && V.level(org(role: role, .scores)) == nil,
               "PB-15 A17: \(role) without a lead or C-level role sees no analysis (Decision 3 (a))")
        expect(V.level(org(role: role, lead: true, .scores)) == .scores, "PB-15 A17: \(role) who also leads a team sees it as a lead")
    }
    expect(V.level(org(.evidence)) == nil, "PB-15 A17: a plain member sees no analysis")
    expect(V.level(org(lead: true, .off)) == nil, "PB-15 A17: policy off: no analysis in the Team tab")
    expect(V.level(org(lead: true, nil)) == nil, "PB-15 A17: no analysis block (an older server): no analysis")
    expect(V.level(org(lead: true, kind: "personal", .scores)) == nil, "PB-15 A17: a personal space has no Team tab analysis")
    expect(V.level(nil) == nil, "PB-15 A17: no organization: no analysis")

    // 2) the row: the score chip from the list item, never for a private call or at off
    func item(_ id: String, priv: Bool = false, analysis: Any? = nil) -> TeamCalls.Item? {
        var o: [String: Any] = ["id": id, "owner_id": "u2", "owner_name": "Emily", "title": "Weekly support review",
                                "started_at": "2026-12-03T10:00:00Z", "duration_s": 1800, "is_private": priv]
        if let analysis { o["call_analysis"] = analysis }
        return TeamCalls.page(CallSync.json(["items": [o]]))?.items.first
    }
    let scored = item("c1", analysis: ["preset": "support", "state": "scored", "score": 78])
    let thin = item("c2", analysis: ["preset": "support", "state": "thin_evidence", "score": NSNull()])
    let bare = item("c3")
    let privateCall = item("c4", priv: true, analysis: ["preset": "support", "state": "scored", "score": 78])
    expect(scored?.analysis == V.Summary(preset: "support", state: "scored", score: 78), "PB-15 A17: the list item's analysis reads")
    guard let scored, let thin, let bare, let privateCall else { expect(false, "PB-15 A17: the fixture rows read"); return }
    let chip = V.chip(scored, level: .scores, rules: rules)
    expect(chip == V.Chip(presetNameKey: "preset.support", preset: "support", score: 78), "PB-15 A17: a scored call: its standard and percent")
    expect(chip?.text(name: "Support") == Text("teamtab.analysis.chip", ["preset": "Support", "n": "78"]), "PB-15 A17: the chip reads Support 78%")
    expect(V.chip(scored, level: .evidence, rules: rules) == chip, "PB-15 A17: the chip is the same at evidence")
    let noScore = V.chip(thin, level: .scores, rules: rules)
    expect(noScore?.score == nil && noScore?.text(name: "Support") == Text("teamtab.analysis.no_score"),
           "PB-15 A17: a part in another state: No score")
    expect(V.chip(bare, level: .scores, rules: rules) == nil, "PB-15 A17: a call with no part: no chip")
    expect(V.chip(privateCall, level: .scores, rules: rules) == nil && V.chip(privateCall, level: .evidence, rules: rules) == nil,
           "PB-15 A17: a private call: no chip, whatever the list says")
    expect(V.chip(scored, level: nil, rules: rules) == nil, "PB-15 A17: off, no block, or admin by role: no chip")
    // what the list says is checked: a score only with `scored`, a whole percent 0 to 100, a known key shape
    for (what, a) in [("a score on another state", ["preset": "support", "state": "too_short", "score": 50] as [String: Any]),
                      ("a score over 100", ["preset": "support", "state": "scored", "score": 140]),
                      ("an unknown state", ["preset": "support", "state": "graded", "score": 70]),
                      ("a preset that is not a key", ["preset": "Support team!", "state": "scored", "score": 70])] {
        let i = item("c5", analysis: a)
        expect(i != nil && i?.analysis == nil, "PB-15 A17: \(what): the row shows no chip")
    }
    // a preset the rules file does not know: shown by its key
    if let i = item("c7", analysis: ["preset": "field_sales", "state": "scored", "score": 61]) {
        let c = V.chip(i, level: .scores, rules: rules)
        expect(c?.presetNameKey == nil && c?.preset == "field_sales", "PB-15 A17: an unknown standard is shown by its key")
    }
    // 3) the colleague's call page: GET /v1/calls/{id}/analysis, only when the level allows and the call is not private
    expect(V.path(org: orgID, call: "c1") == "/v1/calls/c1/analysis?org_id=" + orgID, "PB-15 A17: the read path")
    expect(V.fetches(level: .scores, isPrivate: false) && V.fetches(level: .evidence, isPrivate: false),
           "PB-15 A17: the page reads the analysis at scores and evidence")
    expect(!V.fetches(level: nil, isPrivate: false) && !V.fetches(level: .off, isPrivate: false) && !V.fetches(level: .evidence, isPrivate: true),
           "PB-15 A17: off, no level, a private call: no request (no Who viewed line either)")

    let quote1 = "we will send the fix by Friday", why = "The fix and its day were said.", better = "I will send the fix by Friday noon."
    func answer(detail: String, text: Bool, state: String = "scored", score: Any = 78, extra: [String: Any] = [:]) -> Data {
        var c1: [String: Any] = ["criterion": "problem_restated", "level": 2, "t": ["00:03:10"], "code": ""]
        var c2: [String: Any] = ["criterion": "clarifying_questions", "level": 1, "t": ["00:05:00"], "code": ""]
        let c3: [String: Any] = ["criterion": "unlawful_questions", "level": 0, "t": [], "code": ""]
        let c4: [String: Any] = ["criterion": "empathy", "level": "not_observed", "t": [], "code": "no_evidence"]
        if text {
            c1["explanation"] = why; c1["evidence"] = [["quote": quote1, "t": "00:03:10"]]; c1["better"] = "a phrase at level two"
            c2["explanation"] = "Asked when it started."; c2["evidence"] = [["quote": "when did it start", "t": "00:05:00"]]
            c2["better"] = better
        }
        var o: [String: Any] = ["call_id": "c1", "org_id": orgID, "owner_id": "u2", "rev": 3,
                                "run_id": "22222222-2222-2222-2222-222222222222", "preset": "support", "preset_source": "team",
                                "run_at": "2026-12-03T10:40:00+00:00", "state": state, "score": score, "detail": detail,
                                "criteria": [c1, c2, c3, c4]]
        for (k, v) in extra { o[k] = v }
        return CallSync.json(o)
    }
    func page(_ d: Data, _ level: CallAnalysisTeamType.Policy?, priv: Bool = false) -> V.Shown? {
        V.shown(d, level: level, isPrivate: priv, rules: rules, lang: "en", methodNames: [:])
    }
    func texts(_ s: V.Shown?) -> [String] {
        (s?.rows ?? []).flatMap { [$0.explanation, $0.better] + $0.evidence.map(\.quote) }.filter { !$0.isEmpty }
    }

    // scores: the bars and levels, no text from the call
    let atScores = page(answer(detail: "scores", text: false), .scores)
    expect(atScores?.headline == Text("analysis.score", ["n": "78"]) && atScores?.score == 78 && atScores?.presetNameKey == "preset.support",
           "PB-15 A17: scores: the standard and its percent")
    expect(atScores?.rows.map(\.key) == ["problem_restated", "clarifying_questions", "empathy"],
           "PB-15 A17: the criteria in the stored order, a hard flag never shown to the lead")
    expect(atScores?.rows.map(\.glyph) == [.met, .partly, .notObserved], "PB-15 A17: the level marks")
    expect(atScores?.rows.first?.name == "Problem restated and confirmed", "PB-15 A17: the criterion names from the preset file")
    expect(texts(atScores).isEmpty && atScores?.scoresOnly == false, "PB-15 A17: scores: no text, no Scores only line (the whole team is at scores)")
    // a server that would answer text at scores (or an old copy): the app still shows none
    let leaked = page(answer(detail: "evidence", text: true), .scores)
    expect(texts(leaked).isEmpty, "PB-15 A17: policy scores: text in an answer is never shown")

    // evidence, a call that carries it: explanation, quotes with plain times, better phrase
    let atEvidence = page(answer(detail: "evidence", text: true), .evidence)
    expect(atEvidence?.scoresOnly == false && atEvidence?.withEvidence == true, "PB-15 A17: evidence: the detail is there")
    let r1 = atEvidence?.rows.first, r2 = atEvidence?.rows.dropFirst().first
    expect(r1?.explanation == why && r1?.evidence == [CallAnalysisSection.Quote(quote: quote1, t: "00:03:10")],
           "PB-15 A17: evidence: the explanation and the quote with its time")
    expect(r1?.better == "" && r2?.better == better, "PB-15 A17: the better phrase, empty at level 2")
    expect(atEvidence?.rows.contains { $0.key == "unlawful_questions" } == false, "PB-15 A17: evidence: still no hard flag")

    // evidence policy, a call read at scores: "Scores only for this call", no text
    let scoresOnly = page(answer(detail: "scores", text: false), .evidence)
    expect(scoresOnly?.scoresOnly == true && texts(scoresOnly).isEmpty && scoresOnly?.note == Text("teamtab.analysis.scores_only"),
           "PB-15 A17: evidence policy, a call synced at scores: Scores only for this call")
    expect(atEvidence?.note == nil && atScores?.note == nil, "PB-15 A17: the Scores only line only under evidence")
    // `detail: scores` with stray text (a copy before a purge): still shown as scores only, no text
    let stray = page(answer(detail: "scores", text: true), .evidence)
    expect(stray?.scoresOnly == true && texts(stray).isEmpty, "PB-15 A17: detail scores: text is dropped")

    // the states of 4.1 without a percent
    let thinPage = page(answer(detail: "scores", text: false, state: "thin_evidence", score: NSNull()), .scores)
    expect(thinPage?.headline == Text("analysis.thin_evidence") && thinPage?.score == nil, "PB-15 A17: the state when there is no score")
    // off, no level, a private call: nothing, whatever came back
    expect(page(answer(detail: "evidence", text: true), .off) == nil && page(answer(detail: "evidence", text: true), nil) == nil,
           "PB-15 A17: off or no level: no section")
    expect(page(answer(detail: "evidence", text: true), .evidence, priv: true) == nil, "PB-15 A17: a private call: no section")
    expect(page(Data("not json".utf8), .scores) == nil, "PB-15 A17: an answer that does not read: no section")
    // never more than the part: a summary, a name or lines the server never stores are not read even if present
    let extra = page(answer(detail: "evidence", text: true, extra: ["summary": "A call with Mike.", "went_well": ["problem_restated"],
                                                                  "next_time": ["clarifying_questions"], "owner_name": "Emily"]), .evidence)
    expect(extra == atEvidence, "PB-15 A17: summary, went well, next time and names are never shown to the lead")
    // at most two quotes per criterion, quotes without text dropped
    var many = (try? JSONSerialization.jsonObject(with: answer(detail: "evidence", text: true))) as? [String: Any] ?? [:]
    if var cs = many["criteria"] as? [[String: Any]] {
        cs[0]["evidence"] = [["quote": "one", "t": "00:01:00"], ["quote": "", "t": "00:02:00"], ["quote": "two", "t": "00:03:00"],
                             ["quote": "three", "t": "00:04:00"]]
        many["criteria"] = cs
    }
    expect(page(CallSync.json(many), .evidence)?.rows.first?.evidence.map(\.quote) == ["one", "two"], "PB-15 A17: at most two quotes")

    // the answer codes of the read: 404 (nothing served), 403 (plan), 405 (older server) give no section and no error text
    for code in [404, 403, 405, 410] { expect(V.quietMiss(code), "PB-15 A17: \(code) on the analysis read: no section, no error") }
    expect(!V.quietMiss(500) && !V.quietMiss(429), "PB-15 A17: a server error is said")

    // the page's tab: an Analysis tab only when the page may read it and the call is not private
    expect(V.tab(level: .scores, isPrivate: false) && !V.tab(level: nil, isPrivate: false) && !V.tab(level: .scores, isPrivate: true),
           "PB-15 A17: the Analysis tab of the colleague's page")

    // 4) the person always sees their own analysis in full, whatever the organization's policy (7.1)
    let ownRun: [String: Any] = ["id": "22222222-2222-2222-2222-222222222222", "at": "2026-12-03T10:40:00Z", "preset": "support",
                                 "preset_source": "team", "route": "claude", "model": "m",
                                 "result": ["criteria": [["criterion": "problem_restated", "level": 2, "code": "", "explanation": why,
                                                          "evidence": [["quote": quote1, "t": "00:03:10"]], "better": ""]],
                                            "summary": "", "went_well": [], "next_time": [], "state": "scored", "score": 78]]
    if let own = CallAnalysisRuns.decode(CallSync.json(["version": 1, "runs": [ownRun]]))?.first {
        let s = CallAnalysisSection.shown(own, rules: rules, lang: "en", methodNames: [:])
        expect(s.rows.first?.explanation == why && s.rows.first?.evidence.first?.quote == quote1,
               "PB-15 A17: the person's own page shows the explanation and the quote at any policy")
    } else {
        expect(false, "PB-15 A17: the person's run reads")
    }

    // 5) i18n of 10.4 (calls part): en and uk together, the spec's texts, no em dash
    func strings(_ lang: String) -> [String: String] {
        let f = repo.appendingPathComponent("app/Resources/i18n/\(lang).json")
        let o = (try? JSONSerialization.jsonObject(with: (try? Data(contentsOf: f)) ?? Data())) as? [String: Any]
        return (o ?? [:]).compactMapValues { $0 as? String }
    }
    let en = strings("en"), uk = strings("uk")
    for k in V.keys {
        expect(!(en[k] ?? "").isEmpty && !(uk[k] ?? "").isEmpty, "PB-15 A17: \(k) in en.json and uk.json")
        expect(!(en[k] ?? "").contains("\u{2014}") && !(uk[k] ?? "").contains("\u{2014}"), "PB-15 A17: \(k) has no em dash")
    }
    expect(en["teamtab.analysis.score"] == "Score" && uk["teamtab.analysis.score"] == "Оцінка", "PB-15 A17: Score")
    expect(en["teamtab.analysis.chip"] == "{preset} {n}%" && uk["teamtab.analysis.chip"] == "{preset} {n}%", "PB-15 A17: the chip")
    expect(en["teamtab.analysis.no_score"] == "No score" && uk["teamtab.analysis.no_score"] == "Без оцінки", "PB-15 A17: No score")
    expect(en["teamtab.analysis.scores_only"] == "Scores only for this call" && uk["teamtab.analysis.scores_only"] == "Для цього дзвінка лише оцінки",
           "PB-15 A17: Scores only for this call")
}
