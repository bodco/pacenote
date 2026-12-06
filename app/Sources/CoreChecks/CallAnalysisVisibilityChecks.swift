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

    callAnalysisOverviewPB15(rules: rules, org: { org(role: $0 == "admin" ? "admin" : "member", lead: $0 == "lead", cLevel: $0 == "c", $1) },
                             repo: repo, en: en, uk: uk)
}

/// PB-15 A18 (7.2, 8, 10.4, Decision 5 (b)): the overview part of callAnalysisVisibilityPB15, from a canned
/// `/v1/team/overview` with the S6 `analysis` block. Averages per person and standard with the number of calls, "No score"
/// for a person with no scored run, "N without a score" apart; people in name order whatever the answer's order; the
/// lead's sort by one standard's score changes the order only on that action and is never saved; no rank, position,
/// "top" or "best" in the rendered model; nothing at off, with no block, or for an owner or admin by role.
private func callAnalysisOverviewPB15(rules: CallAnalysisPresets.File,
                                      org: (String, CallAnalysisTeamType.Policy?) -> PacenoteServer.Org,
                                      repo: URL, en: [String: String], uk: [String: String]) {
    typealias V = TeamCallAnalysis
    typealias Text = CallAnalysisSection.Text
    func preset(_ p: String, _ avg: Any, _ scored: Any, _ unscored: Any) -> [String: Any] {
        ["preset": p, "average": avg, "scored_calls": scored, "unscored_calls": unscored]
    }
    // the answer's order is not name order (u3 with no name, Mike, Emily), and the score order is not name order either
    let people: [[String: Any]] = [
        ["user_id": "u3", "name": NSNull(), "presets": []],
        ["user_id": "u1", "name": "Mike", "presets": [preset("support", 81, 9, 0), preset("sales", NSNull(), 0, 3),
                                                       preset("field_sales", 55, 2, 0)]],
        ["user_id": "u2", "name": "Emily", "presets": [preset("support", 62, 4, 2),
                                                        // never read: not a key, over 100, an average with no scored run, a flag
                                                        preset("Support team!", 70, 1, 0), preset("recruiting", 140, 3, 0),
                                                        preset("cs", 70, 0, 0), preset("project", true, 1, 0)]]
    ]
    func answer(policy: String = "scores", block: Bool = true) -> Data {
        var o: [String: Any] = ["org_id": "o1", "people": [], "team": ["calls": 0], "weeks": []]
        if block { o["analysis"] = ["policy": policy, "people": people] }
        return CallSync.json(o)
    }
    func cards(_ d: Data, _ level: CallAnalysisTeamType.Policy?) -> V.Averages? { V.averages(d, level: level, rules: rules) }

    // 1) who gets the card
    let a = cards(answer(), V.level(org("lead", .scores)))
    expect(a != nil, "PB-15 A18: a lead at scores gets the averages")
    expect(cards(answer(policy: "evidence"), V.level(org("c", .evidence))) != nil, "PB-15 A18: C-level at evidence gets the averages")
    expect(cards(answer(), V.level(org("admin", .scores))) == nil, "PB-15 A18: an admin or owner by role gets no averages (Decision 3 (a))")
    expect(cards(answer(), V.level(org("lead", .off))) == nil && cards(answer(), nil) == nil, "PB-15 A18: policy off or no level: no averages")
    expect(cards(answer(policy: "off"), .scores) == nil, "PB-15 A18: the answer's policy off: no averages, whatever it holds")
    expect(cards(answer(block: false), .scores) == nil, "PB-15 A18: an older server without the block: no card")
    expect(cards(Data("not json".utf8), .scores) == nil, "PB-15 A18: an answer that does not read: no card")
    expect(TeamCalls.overview(answer()) != nil, "PB-15 A18: the usage overview still reads with the analysis block")
    guard let a else { return }

    // 2) one column per standard, never mixed; a standard the rules file does not know is shown by its key
    let order = rules.presets.map(\.key)
    func rank(_ k: String) -> Int { order.firstIndex(of: k) ?? order.count }
    expect(Set(a.columns.map(\.preset)) == ["support", "sales", "field_sales"], "PB-15 A18: a column per standard that has runs")
    expect(a.columns.map(\.preset) == a.columns.map(\.preset).sorted { (rank($0), $0) < (rank($1), $1) },
           "PB-15 A18: the standards in the rules file's order")
    expect(a.columns.first { $0.preset == "support" }?.presetNameKey == "preset.support"
           && a.columns.first { $0.preset == "field_sales" }?.presetNameKey == nil, "PB-15 A18: the standard's name key")
    expect(!a.columns.contains { ["recruiting", "cs", "project"].contains($0.preset) } && !a.columns.contains { $0.preset.contains(" ") },
           "PB-15 A18: entries that do not read are dropped (not a key, over 100, an average with no scored run, not a number)")

    // 3) name order by default, whatever the answer's order; a person without a name goes last
    expect(a.rows.map(\.id) == ["u2", "u1", "u3"], "PB-15 A18: people in name order (Emily, Mike, then the unnamed)")
    expect(V.sorted(a, by: .name).map(\.id) == ["u2", "u1", "u3"], "PB-15 A18: the name order is the default sort")
    let named = V.averages(answer(), level: .scores, rules: rules) { $0 == "u3" ? "Emily" : "" }
    expect(named?.rows.map(\.id) == ["u2", "u3", "u1"] && named?.rows[1].name == "Emily",
           "PB-15 A18: an empty name takes the team list's name and its place (same names: by id)")

    // 4) the values: "74%, 9 calls", "No score", "3 without a score"
    let emily = a.rows.first { $0.id == "u2" }, mike = a.rows.first { $0.id == "u1" }, u3 = a.rows.first { $0.id == "u3" }
    expect(emily?.value("support") == Text("teamtab.overview.average_value", ["n": "62", "count": "4"]),
           "PB-15 A18: the average with the number of scored calls")
    expect(emily?.unscoredText("support") == Text("teamtab.overview.unscored", ["count": "2"]), "PB-15 A18: runs without a score counted apart")
    expect(mike?.unscoredText("support") == nil, "PB-15 A18: no unscored line when every run was scored")
    expect(mike?.value("sales") == Text("teamtab.analysis.no_score") && mike?.unscoredText("sales") == Text("teamtab.overview.unscored", ["count": "3"]),
           "PB-15 A18: no scored run in a standard: No score, the other runs counted")
    expect(emily?.value("sales") == Text("teamtab.analysis.no_score"), "PB-15 A18: no run in a standard: No score")
    expect(u3?.cells.isEmpty == true && u3?.value("support") == Text("teamtab.analysis.no_score"), "PB-15 A18: a person with no run: No score")
    // nobody has a run yet: no standard column, but every person still reads "No score" (the view's single Score column)
    let none = V.averages(CallSync.json(["people": [], "team": [:], "analysis": ["policy": "scores", "people": [
        ["user_id": "u1", "name": "Mike", "presets": []], ["user_id": "u2", "name": "Emily", "presets": []]]]]), level: .scores, rules: rules)
    expect(none?.columns.isEmpty == true && none?.rows.map(\.id) == ["u2", "u1"]
           && none?.rows.allSatisfy { $0.value("") == Text("teamtab.analysis.no_score") && $0.unscoredText("") == nil } == true,
           "PB-15 A18: no runs at all: each person shows No score")
    expect(mike?.cells["support"] == V.AverageCell(preset: "support", average: 81, scored: 9, unscored: 0), "PB-15 A18: the numbers as served")

    // 5) the lead's sort: only on the action, within one standard, people without an average last; never saved
    let desc = V.AverageSort.score(preset: "support", descending: true), asc = V.AverageSort.score(preset: "support", descending: false)
    expect(V.sorted(a, by: desc).map(\.id) == ["u1", "u2", "u3"], "PB-15 A18: the lead's sort, high to low")
    expect(V.sorted(a, by: asc).map(\.id) == ["u2", "u1", "u3"], "PB-15 A18: the lead's sort, low to high, No score still last")
    expect(V.sorted(a, by: .score(preset: "sales", descending: true)).map(\.id) == ["u2", "u1", "u3"],
           "PB-15 A18: a standard with no average: name order")
    expect(V.sorted(a, by: .score(preset: "support_gone", descending: true)).map(\.id) == ["u2", "u1", "u3"],
           "PB-15 A18: a sort on a standard that is not a column (after a reload): name order")
    expect(V.nextSort(.name, preset: "support") == desc && V.nextSort(desc, preset: "support") == asc && V.nextSort(asc, preset: "support") == .name,
           "PB-15 A18: the header click cycles high to low, low to high, name")
    expect(V.nextSort(desc, preset: "field_sales") == .score(preset: "field_sales", descending: true), "PB-15 A18: another standard starts high to low")
    _ = V.sorted(a, by: desc)
    expect(V.averages(answer(), level: .scores, rules: rules)?.rows.map(\.id) == ["u2", "u1", "u3"],
           "PB-15 A18: a new overview is in name order again (the sort is not kept)")
    // the sort lives only in the Overview view's own state: never in the store, AppStorage or UserDefaults
    for file in ["app/Sources/LiveTips/TeamTab.swift", "app/Sources/LiveTips/Volya/VolyaTeam.swift"] {
        let src = (try? String(contentsOf: repo.appendingPathComponent(file), encoding: .utf8)) ?? ""
        let lines = src.components(separatedBy: "\n").filter { $0.contains("AverageSort") }
        expect(lines.allSatisfy { !$0.contains("AppStorage") && !$0.contains("UserDefaults") && !$0.contains("@Published") },
               "PB-15 A18: \(file): the lead's sort is never saved")
        if file.hasSuffix("TeamTab.swift") {
            expect(lines.contains { $0.contains("@State private var") }, "PB-15 A18: the lead's sort is the Overview view's own state")
        }
    }

    // 6) no rank number, position, "top" or "best" label, no mark of the highest or lowest
    let allowed: Set<String> = ["id", "name", "cells", "preset", "average", "scored", "unscored", "columns", "rows", "presetNameKey"]
    let labels = [Mirror(reflecting: a), Mirror(reflecting: a.rows[0]), Mirror(reflecting: a.columns[0])].flatMap { $0.children.compactMap(\.label) }
        + (mike?.cells.values.first.map { Mirror(reflecting: $0).children.compactMap(\.label) } ?? [])
    expect(Set(labels).isSubset(of: allowed), "PB-15 A18: the model holds no rank, position or highlight field: \(Set(labels).subtracting(allowed))")
    let shown = a.rows.flatMap { r in a.columns.flatMap { [r.value($0.preset)] + (r.unscoredText($0.preset).map { [$0] } ?? []) } }
    expect(Set(shown.map(\.key)).isSubset(of: ["teamtab.overview.average_value", "teamtab.overview.unscored", "teamtab.analysis.no_score"]),
           "PB-15 A18: only the average, the unscored count and No score are shown")
    let words = ["top", "best", "rank", "grade", "leader", "worst", "#", "топ", "найкращ", "рейтинг", "місце"]
    for k in V.averageKeys + ["teamtab.analysis.no_score"] {
        let t = ((en[k] ?? "") + " " + (uk[k] ?? "")).lowercased()
        expect(!words.contains { t.range(of: "(^|[^\\p{L}])" + NSRegularExpression.escapedPattern(for: $0), options: .regularExpression) != nil },
               "PB-15 A18: \(k) has no rank word")
    }

    // 7) i18n of 10.4 (overview part): en and uk together, the spec's texts, no em dash
    for k in V.averageKeys {
        expect(!(en[k] ?? "").isEmpty && !(uk[k] ?? "").isEmpty, "PB-15 A18: \(k) in en.json and uk.json")
        expect(!(en[k] ?? "").contains("\u{2014}") && !(uk[k] ?? "").contains("\u{2014}"), "PB-15 A18: \(k) has no em dash")
    }
    expect(en["teamtab.overview.average"] == "Average score by person" && uk["teamtab.overview.average"] == "Середня оцінка за людиною",
           "PB-15 A18: Average score by person")
    expect(en["teamtab.overview.average_value"] == "{n}%, {count} calls" && uk["teamtab.overview.average_value"] == "{n}%, дзвінків: {count}",
           "PB-15 A18: 74%, 9 calls")
    expect(en["teamtab.overview.unscored"] == "{count} without a score" && uk["teamtab.overview.unscored"] == "Без оцінки: {count}",
           "PB-15 A18: 3 without a score")
}
