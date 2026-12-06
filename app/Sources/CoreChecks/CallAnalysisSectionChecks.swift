import Foundation
import LiveTipsCore

/// PB-15 A8 (spec docs/specs/PB-15-call-analysis-presets.md, 10.1, 10.2, 4.1, 4.3, 7.1, 7.3): the Analysis section of
/// the call page, its pure parts. Level glyphs (filled, half, empty, dashed for "Not observed", a dash for "Did not
/// apply"); the header (the standard, its source, the percent or the state text); rows in the stored order with names
/// from the rules file or the Sales method; hard flags only when raised and never as a scored row; what went well and
/// what to say next time; the "who sees it" line ("Only you see this analysis" in release 1, where the app has no
/// policy yet); the job's state line (running, failed with or without the AI's words, no AI, local only, too short);
/// and every key of 10.1 and 10.2 in en.json and uk.json together, with the same placeholders.
func callAnalysisSectionPB15() {
    typealias S = CallAnalysisSection
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let text = try? String(contentsOf: repo.appendingPathComponent("rules/call-analysis.yaml"), encoding: .utf8) else {
        expect(false, "PB-15 A8: rules/call-analysis.yaml not found"); return
    }
    let rules = CallAnalysisPresets.parse(text)

    // 1) level glyphs (10.1 layout): 2 filled, 1 half, 0 empty in the neutral tone, not_observed dashed, na a dash
    expect(S.glyph(.two) == .met && S.glyph(.one) == .partly && S.glyph(.zero) == .notMet
           && S.glyph(.notObserved) == .notObserved && S.glyph(.na) == .na, "PB-15 A8: one glyph per level")
    expect(Set(S.Glyph.allCases.map(\.labelKey)).count == 5, "PB-15 A8: each glyph has its own spoken label")
    expect(S.Glyph.notObserved.labelKey == "analysis.not_observed" && S.Glyph.na.labelKey == "analysis.na",
           "PB-15 A8: not observed and did not apply read the texts of 10.1")

    // 2) a stored run read back for the page: Regular, scored 50% (worked example 1 of 4.1)
    func file(_ runs: [[String: Any]]) -> [CallAnalysisRuns.Stored] {
        let d = (try? JSONSerialization.data(withJSONObject: ["version": 1, "runs": runs])) ?? Data()
        return CallAnalysisRuns.decode(d) ?? []
    }
    func crit(_ k: String, _ level: Any, code: String = "", explanation: String = "", evidence: [[String: String]] = [], better: String = "") -> [String: Any] {
        ["criterion": k, "level": level, "code": code, "explanation": explanation, "evidence": evidence, "better": better]
    }
    func run(_ preset: String, _ source: String, state: String, score: Any?, criteria: [[String: Any]],
             wentWell: [String] = [], nextTime: [String] = [], id: String = "r1") -> [String: Any] {
        ["id": id, "at": "2026-12-05T10:30:00Z", "preset": preset, "preset_source": source, "route": "claude", "model": "m",
         "result": ["criteria": criteria, "summary": "A weekly sync with Emily.", "went_well": wentWell, "next_time": nextTime,
                    "state": state, "score": score ?? NSNull()]]
    }
    let regularRun = run("regular", "team", state: "scored", score: 50, criteria: [
        crit("goal", 2, explanation: "The goal was said at the start.", evidence: [["quote": "our goal today is the budget", "t": "00:00:05"]]),
        crit("agenda", "na"),
        crit("everyone_heard", 1, explanation: "Emily spoke little.", evidence: [["quote": "Emily, what do you think", "t": "00:10:00"]],
             better: "Emily, what is your view on this?"),
        crit("decisions", 2, evidence: [["quote": "we agreed to ship on Friday", "t": "00:20:00"]]),
        crit("tasks", 0, explanation: "No owner or date was given.", better: "Mike, can you send it by Friday?"),
        crit("open_questions", "na"),
        crit("recap", "not_observed", code: "no_evidence"),
    ], wentWell: ["goal", "decisions"], nextTime: ["tasks", "recap"])
    guard let stored = file([regularRun]).first else { expect(false, "PB-15 A8: a stored run decodes"); return }
    let reg = rules.preset("regular")
    let shown = S.shown(stored, rules: rules, lang: "en", methodNames: [:])
    expect(shown.presetNameKey == "preset.regular", "PB-15 A8: the standard's name is the preset key of 10.2")
    expect(shown.headline == S.Text("analysis.score", ["n": "50"]) && shown.score == 50, "PB-15 A8: a scored run shows its percent")
    expect(shown.source == S.Text("analysis.source.team"), "PB-15 A8: the source line of a team preset")
    expect(shown.rows.map(\.key) == ["goal", "agenda", "everyone_heard", "decisions", "tasks", "open_questions", "recap"],
           "PB-15 A8: one row per criterion in the stored order")
    expect(shown.rows.map(\.glyph) == [.met, .na, .partly, .met, .notMet, .na, .notObserved], "PB-15 A8: rows carry their glyphs")
    expect(shown.rows.first?.name == reg?.criteria.first?.name.en && !(shown.rows.first?.name ?? "").isEmpty,
           "PB-15 A8: a row's name comes from the rules file in the interface language")
    let ukShown = S.shown(stored, rules: rules, lang: "uk", methodNames: [:])
    expect(ukShown.rows.first?.name == reg?.criteria.first?.name.uk, "PB-15 A8: Ukrainian names in Ukrainian")
    let heard = shown.rows.dropFirst(2).first
    expect(heard?.evidence == [S.Quote(quote: "Emily, what do you think", t: "00:10:00")]
           && heard?.evidence.first?.label == S.Text("analysis.evidence", ["t": "00:10:00"]) && heard?.better == "Emily, what is your view on this?",
           "PB-15 A8: a row opens its quotes with their times and the better phrase")
    expect(shown.wentWell.map(\.key) == ["goal", "decisions"] && shown.nextTime.map(\.key) == ["tasks", "recap"],
           "PB-15 A8: what went well and what to say next time, from the criteria")
    expect(shown.flags.isEmpty, "PB-15 A8: no hard flag on Regular")

    // 3) the states of 4.1 without a score, and a score that is not to be trusted (fails closed)
    func head(_ state: String, _ score: Any?) -> (S.Text?, Int?) {
        guard let s = file([run("regular", "team", state: state, score: score, criteria: [])]).first else { return (nil, nil) }
        let v = S.shown(s, rules: rules, lang: "en", methodNames: [:])
        return (v.headline, v.score)
    }
    expect(head("too_short", nil) == (S.Text("analysis.too_short"), nil), "PB-15 A8: too_short text, no score")
    expect(head("thin_evidence", nil) == (S.Text("analysis.thin_evidence"), nil), "PB-15 A8: thin_evidence text, no score")
    expect(head("no_applicable", nil) == (S.Text("analysis.no_applicable"), nil), "PB-15 A8: no_applicable text, no score")
    expect(head("thin_evidence", 100).1 == nil, "PB-15 A8: a score next to a state without one is never shown")
    expect(head("scored", "93").1 == nil && head("scored", 93.5).1 == nil && head("scored", true).1 == nil && head("scored", 140).1 == nil
           && head("scored", nil).1 == nil, "PB-15 A8: a score that is not a whole percent is not shown")
    expect(head("scored", "93").0 == nil && head("graded", 80) == (nil, nil), "PB-15 A8: no headline for what cannot be read")
    expect(head("scored", 93) == (S.Text("analysis.score", ["n": "93"]), 93), "PB-15 A8: 93% (worked example 4)")
    expect(head("scored", 0) == (S.Text("analysis.score", ["n": "0"]), 0), "PB-15 A8: 0% is a score too")

    // 4) Sales: the method's criteria by their names from the method, unknown keys by a readable fallback
    let salesRun = run("sales", "personal", state: "scored", score: 67, criteria: [
        crit("method.bant.budget", 2, evidence: [["quote": "the budget is approved", "t": "00:03:00"]]),
        crit("method.bant.timing", 0),
        crit("pain_value", 1, evidence: [["quote": "it costs us hours", "t": "00:04:00"]]),
        crit("some_new_thing", 1, evidence: [["quote": "x", "t": "00:05:00"]]),
    ])
    if let s = file([salesRun]).first {
        let v = S.shown(s, rules: rules, lang: "en", methodNames: ["method.bant.budget": "Budget"])
        expect(v.rows.map(\.name) == ["Budget", "Timing", rules.preset("sales")?.criteria.first { $0.key == "pain_value" }?.name.en ?? "?", "Some new thing"],
               "PB-15 A8: method criteria named by the method, an unknown key readable (\(v.rows.map(\.name)))")
        expect(v.source == S.Text("analysis.source.personal") && v.presetNameKey == "preset.sales", "PB-15 A8: personal space, Sales")
    } else { expect(false, "PB-15 A8: the Sales run decodes") }

    // 5) hard flags (section 8): only when raised (level 0), as a note, never a scored row; a clean flag is not
    //    "Not observed" on the page
    func recruiting(_ flagLevel: Any) -> S.Shown? {
        file([run("recruiting", "team", state: "scored", score: 80, criteria: [
            crit("role_explained", 2, evidence: [["quote": "the role is a backend one", "t": "00:01:00"]]),
            crit("unlawful_questions", flagLevel, explanation: "A question about family plans.", evidence: [["quote": "do you plan kids", "t": "00:09:00"]]),
        ])]).first.map { S.shown($0, rules: rules, lang: "en", methodNames: [:]) }
    }
    let raised = recruiting(0), clean = recruiting("not_observed"), clean2 = recruiting(2)
    expect(raised?.rows.map(\.key) == ["role_explained"] && raised?.flags.map(\.key) == ["unlawful_questions"]
           && raised?.flags.first?.explanation == "A question about family plans.", "PB-15 A8: a raised flag is a note, not a row")
    expect(clean?.rows.map(\.key) == ["role_explained"] && clean?.flags.isEmpty == true
           && clean2?.rows.map(\.key) == ["role_explained"] && clean2?.flags.isEmpty == true, "PB-15 A8: a clean flag shows nothing")
    if let s = file([run("recruiting", "team", state: "scored", score: 80, criteria: [crit("unlawful_questions", 0)],
                         wentWell: ["unlawful_questions"], nextTime: ["unlawful_questions"])]).first {
        let v = S.shown(s, rules: rules, lang: "en", methodNames: [:])
        expect(v.wentWell.isEmpty && v.nextTime.isEmpty, "PB-15 A8: a flag is never a went well or next time line")
    }

    // 6) the source line for every source of 7.4 (team_choice and regular_fallback have none; person_choice is "For me only")
    let sources: [(CallAnalysisRuns.Source?, String?)] = [
        (.project, "analysis.source.project"), (.team, "analysis.source.team"), (.orgDefaultNoTeam, "analysis.source.no_team"),
        (.orgDefaultManyTeams, "analysis.source.many_teams"), (.personal, "analysis.source.personal"),
        (.teamChoice, nil), (.regularFallback, nil), (.personChoice, "analysis.for_me"), (nil, nil)]
    expect(sources.count == CallAnalysisRuns.Source.allCases.count + 1, "PB-15 A8: every source is covered")
    for (src, key) in sources { expect(S.sourceText(src)?.key == key, "PB-15 A8: source \(src?.rawValue ?? "unknown") -> \(key ?? "none")") }

    // 7) who sees it (7.3): release 1 has no policy on the Mac, so every run says "Only you see this analysis";
    //    with a policy (A13) a team-preset run of a call that is not private follows it, a "For me only" run never
    let teamRun = stored
    guard let mine = file([run("sales", "person_choice", state: "scored", score: 50, criteria: [])]).first else { expect(false, "PB-15 A8: mine"); return }
    let none = S.Text("analysis.sees_none"), scores = S.Text("analysis.sees_scores"), evidence = S.Text("analysis.sees_evidence")
    expect(S.sees(policy: nil, run: teamRun, privateCall: false, evidenceQualifies: true) == none, "PB-15 A8: release 1: only you")
    expect(S.sees(policy: .off, run: teamRun, privateCall: false, evidenceQualifies: true) == none, "PB-15 A8: off: only you")
    expect(S.sees(policy: .scores, run: teamRun, privateCall: false, evidenceQualifies: true) == scores, "PB-15 A8: scores")
    expect(S.sees(policy: .evidence, run: teamRun, privateCall: false, evidenceQualifies: true) == evidence, "PB-15 A8: evidence")
    expect(S.sees(policy: .evidence, run: teamRun, privateCall: false, evidenceQualifies: false) == scores,
           "PB-15 A8: evidence policy, a call that does not qualify: scores")
    expect(S.sees(policy: .evidence, run: teamRun, privateCall: true, evidenceQualifies: true) == none
           && S.sees(policy: .scores, run: mine, privateCall: false, evidenceQualifies: true) == none
           && S.sees(policy: .evidence, run: mine, privateCall: false, evidenceQualifies: true) == none,
           "PB-15 A8: a private call or a For me only run: only you")
    if let fallback = file([run("regular", "regular_fallback", state: "scored", score: 50, criteria: [])]).first {
        expect(S.sees(policy: .scores, run: fallback, privateCall: false, evidenceQualifies: true) == none, "PB-15 A8: a fallback run is not shared")
    }

    // 8) the job's state line: running first, then the last outcome of this session; nothing for what has no text
    expect(S.status(running: true, last: .failed(code: "route_failed", why: "x")) == S.Text("analysis.running"), "PB-15 A8: running wins")
    expect(S.status(running: false, last: .failed(code: "key_rejected", why: "invalid x-api-key")) == S.Text("analysis.failed", ["why": "invalid x-api-key"]),
           "PB-15 A8: failed with the AI's words")
    expect(S.status(running: false, last: .failed(code: "invalid_answer", why: "")) == S.Text("analysis.failed_plain")
           && S.status(running: false, last: .failed(code: "unreadable", why: "  ")) == S.Text("analysis.failed_plain"),
           "PB-15 A8: failed with no words never says \"Your AI said: .\"")
    expect(S.status(running: false, last: .failed(code: "write_failed", why: "writeFailed(\"could not write x\")")) == S.Text("analysis.failed_plain")
           && S.status(running: false, last: .failed(code: "no_preset", why: "regular")) == S.Text("analysis.failed_plain")
           && S.status(running: false, last: .failed(code: "no_transcript", why: "x")) == S.Text("analysis.failed_plain"),
           "PB-15 A8: only the AI's own words are quoted as the AI's (a local error is not)")
    expect(S.status(running: false, last: .failed(code: "no_credit", why: "Your credit balance is too low.")) == S.Text("analysis.failed", ["why": "Your credit balance is too low"])
           && S.status(running: false, last: .failed(code: "route_failed", why: "overloaded")) == S.Text("analysis.failed", ["why": "overloaded"]),
           "PB-15 A8: the AI's words without a trailing period (the text adds one)")
    expect(S.status(running: false, last: .state(.noAI)) == S.Text("analysis.no_ai"), "PB-15 A8: no AI")
    expect(S.status(running: false, last: .state(.localOnly)) == S.Text("analysis.local_only"), "PB-15 A8: local only")
    expect(S.status(running: false, last: .skipped("too_short")) == S.Text("analysis.too_short"), "PB-15 A8: too short")
    for c in ["auto_off", "has_run", "month_cap", "no_method_criteria"] {
        expect(S.status(running: false, last: .skipped(c)) == nil, "PB-15 A8: \(c) shows nothing")
    }
    expect(S.status(running: false, last: .written(stored)) == nil && S.status(running: false, last: nil) == nil, "PB-15 A8: nothing else")
    expect(S.visible(hasRuns: true, status: nil) && S.visible(hasRuns: false, status: S.Text("analysis.no_ai"))
           && !S.visible(hasRuns: false, status: nil), "PB-15 A8: the section shows only with a run or a state")

    // 9) i18n (10.1, 10.2 and the section's own): every key in en.json and uk.json, not empty, same placeholders, no em dash
    func texts(_ lang: String) -> [String: String] {
        let f = repo.appendingPathComponent("app/Resources/i18n/\(lang).json")
        let o = (try? JSONSerialization.jsonObject(with: (try? Data(contentsOf: f)) ?? Data())) as? [String: Any]
        return (o ?? [:]).compactMapValues { $0 as? String }
    }
    let en = texts("en"), uk = texts("uk")
    func holes(_ s: String) -> Set<String> {
        var r = Set<String>(), cur: String? = nil
        for ch in s { if ch == "{" { cur = "" } else if ch == "}" { if let c = cur { r.insert(c) }; cur = nil } else if cur != nil { cur!.append(ch) } }
        return r
    }
    let spec = ["analysis.title", "analysis.preset", "analysis.score", "analysis.too_short", "analysis.thin_evidence", "analysis.no_applicable",
                "analysis.not_observed", "analysis.na", "analysis.evidence", "analysis.better", "analysis.went_well", "analysis.next_time",
                "analysis.again", "analysis.for_me", "analysis.no_ai", "analysis.local_only", "analysis.sees_scores", "analysis.sees_evidence",
                "analysis.sees_none", "analysis.evidence_notice", "analysis.evidence_notice.ok", "analysis.source.project", "analysis.source.team",
                "analysis.source.no_team", "analysis.source.many_teams", "analysis.source.personal", "analysis.running", "analysis.failed",
                "analysis.auto", "analysis.first_run", "home.analysis_available",
                "preset.regular", "preset.sales", "preset.project", "preset.cs", "preset.recruiting", "preset.support"]
    expect(Set(S.keys).isSuperset(of: spec.filter { !["analysis.again", "analysis.evidence_notice", "analysis.evidence_notice.ok", "analysis.auto",
                                                       "analysis.first_run", "home.analysis_available", "analysis.sees_scores", "analysis.sees_evidence"].contains($0) }),
           "PB-15 A8: the section uses the keys of 10.1 it shows")
    for k in Set(spec + S.keys) {
        let e = en[k] ?? "", u = uk[k] ?? ""
        expect(!e.isEmpty && !u.isEmpty, "PB-15 A8: \(k) in en.json and uk.json")
        expect(holes(e) == holes(u), "PB-15 A8: \(k) has the same placeholders in en and uk")
        expect(!e.contains("\u{2014}") && !u.contains("\u{2014}"), "PB-15 A8: \(k) has no em dash")
    }
    expect(en["analysis.score"] == "{n}% of the standard" && uk["analysis.score"] == "{n}% від стандарту"
           && en["analysis.sees_none"] == "Only you see this analysis." && uk["analysis.sees_none"] == "Цей аналіз бачите лише ви.",
           "PB-15 A8: the texts of 10.1 as the spec has them")
    for p in rules.presets {
        expect(en["preset." + p.key] == p.name.en && uk["preset." + p.key] == p.name.uk, "PB-15 A8: preset.\(p.key) matches the rules file")
    }
}
