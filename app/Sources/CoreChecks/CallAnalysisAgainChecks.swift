import Foundation
import LiveTipsCore

/// PB-15 A9 (spec docs/specs/PB-15-call-analysis-presets.md, 5.2, 7.3, 7.4, 5.4, Decision 2 (b), Decision 6 (a)): the
/// pure parts of "Analyse again with...", the run switcher, the first-run note and the local delete. The menu lists the
/// person's team presets first, marked `team_choice`, then the rest marked `person_choice` and labelled "For me only";
/// the call's current preset is marked with its source; the page and the job resolve the call the same way. The
/// switcher picks a run by its id (the latest when the id is gone) and labels "For me only" runs. The first-run note
/// shows once, only where analysis runs on its own. Delete removes the whole analysis of the call from this Mac (the
/// server copy is A15), never a file that does not read.
func callAnalysisAgainPB15() {
    typealias S = CallAnalysisSection
    typealias R = CallAnalysisRuns
    let fm = FileManager.default
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let text = try? String(contentsOf: repo.appendingPathComponent("rules/call-analysis.yaml"), encoding: .utf8) else {
        expect(false, "PB-15 A9: rules/call-analysis.yaml not found"); return
    }
    let rules = CallAnalysisPresets.parse(text)
    let keys = rules.presets.map(\.key)
    let specs = [CallAnalysis.Spec(key: "goal", weight: 2, naAllowed: false)]
    let lines = [CallAnalysis.Line(t: "00:00:05", text: "Our goal today is to agree on the budget, Emily.")]
    guard let answer = CallAnalysis.parseAnswer(#"{"criteria": [{"criterion": "goal", "level": 2, "evidence": [{"quote": "our goal today", "t": "9"}]}], "summary": "A short call."}"#),
          let result = CallAnalysis.validate(answer, criteria: specs, lines: lines, roles: [:], durationS: 1800, ownLines: 40) else {
        expect(false, "PB-15 A9: a validated run to store"); return
    }

    // 1) the menu (5.2, 7.4): team presets first with team_choice, the current preset marked with its source line,
    //    every other preset "For me only"
    let many = R.Resolved(preset: "regular", source: .orgDefaultManyTeams)
    let m = S.menu(resolved: many, teamPresets: ["support", "sales"], rules: rules)
    expect(m.map(\.preset) == ["support", "sales"] + keys.filter { !["support", "sales"].contains($0) },
           "PB-15 A9: team presets first, then the file's order (\(m.map(\.preset)))")
    expect(m.prefix(2).allSatisfy { $0.source == .teamChoice && $0.note == nil && !$0.current }, "PB-15 A9: team presets are team_choice, not For me only")
    expect(m.filter(\.current).map(\.preset) == ["regular"] && m.first { $0.current }?.source == .orgDefaultManyTeams
           && m.first { $0.current }?.note == S.Text("analysis.source.many_teams"), "PB-15 A9: the current preset is marked with its source")
    let others = m.filter { !$0.current && $0.source != .teamChoice }
    expect(!others.isEmpty && others.allSatisfy { $0.source == .personChoice && $0.note == S.Text("analysis.for_me") },
           "PB-15 A9: every other preset is labelled For me only")
    expect(m.allSatisfy { $0.nameKey == "preset." + $0.preset }, "PB-15 A9: each entry is named by 10.2")
    expect(m.count == keys.count && Set(m.map(\.preset)).count == keys.count, "PB-15 A9: each preset once")

    // a team preset is never For me only; a project's preset and the personal space have no team_choice
    let proj = S.menu(resolved: R.Resolved(preset: "sales", source: .project), teamPresets: [], rules: rules)
    expect(proj.first?.preset == "regular" && proj.first { $0.current }?.preset == "sales"
           && proj.first { $0.current }?.note == S.Text("analysis.source.project") && !proj.contains { $0.source == .teamChoice },
           "PB-15 A9: a project's preset: current marked, no team_choice, file order")
    let personal = S.menu(resolved: R.Resolved(preset: "regular", source: .personal), teamPresets: [], rules: rules)
    expect(personal.first { $0.current }?.note == S.Text("analysis.source.personal")
           && personal.filter { !$0.current }.allSatisfy { $0.note == S.Text("analysis.for_me") }, "PB-15 A9: personal space")
    let fallback = S.menu(resolved: R.Resolved(preset: "regular", source: .regularFallback), teamPresets: [], rules: rules)
    expect(fallback.first { $0.current }?.note == nil && fallback.first { $0.current }?.source == .regularFallback,
           "PB-15 A9: Regular fallback: marked current, no source line")
    // a team preset the server sends but the file does not have never shows
    expect(!S.menu(resolved: many, teamPresets: ["coaching", "support"], rules: rules).contains { $0.preset == "coaching" },
           "PB-15 A9: an unknown team preset is not offered")
    // the menu and the stored run never disagree: each entry's source is what the stored run gets
    for o in m {
        let s = R.Stored(preset: o.preset, resolved: many, teamPresets: ["support", "sales"], route: "claude", model: "m",
                         result: result, id: "x")
        expect(s.source == o.source && s.forMeOnly == (o.note == S.Text("analysis.for_me")), "PB-15 A9: \(o.preset) stored as the menu says")
    }
    // the title: "Analyse again with..." after a run, "Analyse with..." before the first
    expect(S.menuTitle(hasRuns: true) == S.Text("analysis.again") && S.menuTitle(hasRuns: false) == S.Text("analysis.run_with"),
           "PB-15 A9: the menu's title")

    // 2) the page and the job resolve a call the same way (one helper): signed out, an organization id on this Mac
    let one = CallAnalysisTeamType.forCall(project: nil, me: nil, stored: "acme", onServer: true, rules: rules)
    expect(one.resolved == R.Resolved(preset: "regular", source: .regularFallback) && one.teamPresets.isEmpty,
           "PB-15 A9: signed out with an organization id: Regular fallback, no team presets")
    let none = CallAnalysisTeamType.forCall(project: nil, me: nil, stored: "", onServer: false, rules: rules)
    expect(none.resolved.source == .personal, "PB-15 A9: no organization: the personal space")

    // 3) the run switcher: latest first, picked by id, a gone id shows the latest, "For me only" labelled
    let t0 = Date(timeIntervalSince1970: 1_796_000_000)
    let team = R.Resolved(preset: "support", source: .team)
    let a = R.Stored(preset: "support", resolved: team, teamPresets: ["support"], route: "claude", model: "m", result: result, id: "a", at: t0)
    let b = R.Stored(preset: "sales", resolved: team, teamPresets: ["support"], route: "claude", model: "m", result: result, id: "b", at: t0 + 60)
    let runs = [b, a]       // latest first, as the file keeps them
    let sw = S.switcher(runs)
    expect(sw.map(\.id) == ["b", "a"] && sw.first?.latest == true && sw.last?.latest == false, "PB-15 A9: the switcher lists runs latest first")
    expect(sw.map(\.forMeOnly) == [true, false] && sw.map(\.nameKey) == ["preset.sales", "preset.support"], "PB-15 A9: For me only and names")
    expect(sw.first?.label(name: "Sales", time: "10:31") == S.Text("analysis.run_label.for_me", ["preset": "Sales", "time": "10:31"])
           && sw.last?.label(name: "Support", time: "10:30") == S.Text("analysis.run_label", ["preset": "Support", "time": "10:30"]),
           "PB-15 A9: a switcher entry says the standard and the time, and For me only when so")
    expect(S.switcher([a]).isEmpty && S.switcher([]).isEmpty, "PB-15 A9: no switcher with one run")
    expect(S.selected(runs, id: nil)?.id == "b" && S.selected(runs, id: "a")?.id == "a" && S.selected(runs, id: "gone")?.id == "b"
           && S.selected([], id: "a") == nil, "PB-15 A9: the shown run by id, else the latest")

    // 4) the first-run note (5.4): once, only where analysis runs on its own and there is a run to show
    expect(S.firstRun(seen: false, autoOn: true, hasRuns: true) == S.Text("analysis.first_run"), "PB-15 A9: the first-run note")
    expect(S.firstRun(seen: true, autoOn: true, hasRuns: true) == nil, "PB-15 A9: shown once")
    expect(S.firstRun(seen: false, autoOn: false, hasRuns: true) == nil, "PB-15 A9: not where analysis is off (a personal space)")
    expect(S.firstRun(seen: false, autoOn: true, hasRuns: false) == nil, "PB-15 A9: not before the first run")
    var cfg = AppConfig()
    expect(cfg.analysisFirstRunSeen == false, "PB-15 A9: the note is not seen at first")
    cfg.analysisFirstRunSeen = true
    let round = (try? JSONEncoder().encode(cfg)).flatMap { try? JSONDecoder().decode(AppConfig.self, from: $0) }
    expect(round?.analysisFirstRunSeen == true, "PB-15 A9: the seen flag is saved with the settings")

    // a rerun that made no run says so; the automatic run's skips stay quiet (A8)
    for c in ["month_cap", "no_method_criteria"] {
        expect(S.status(running: false, last: .skipped(c), rerun: true) == S.Text("analysis.failed_plain"), "PB-15 A9: a rerun skipped for \(c) is not silent")
        expect(S.status(running: false, last: .skipped(c)) == nil, "PB-15 A9: an automatic \(c) skip stays quiet")
    }
    expect(S.status(running: false, last: .skipped("too_short"), rerun: true) == S.Text("analysis.too_short")
           && S.status(running: true, last: .skipped("month_cap"), rerun: true) == S.Text("analysis.running"), "PB-15 A9: other states as before")

    // 5) the tab: with a run, a state line, or a call that can be analyzed (so "Analyse with..." is reachable)
    expect(S.visible(hasRuns: false, status: nil, canAnalyse: true) && !S.visible(hasRuns: false, status: nil, canAnalyse: false)
           && S.visible(hasRuns: true, status: nil, canAnalyse: false), "PB-15 A9: the tab shows where the menu is useful")

    // 6) local delete: the whole analysis of the call goes from this Mac; a missing file is nothing to do; a file that
    //    does not read is never removed
    let root = NSTemporaryDirectory() + "pb15-a9-\(getpid())"
    try? fm.removeItem(atPath: root)
    let live = root + "/live/2026-12-05-weekly-sync"
    try? fm.createDirectory(atPath: live, withIntermediateDirectories: true)
    let call = live + "/2026-12-05-1000-weekly-sync.app.md"
    fm.createFile(atPath: call, contents: Data("[10:00:00] Me (en): hello".utf8))
    _ = try? R.add(a, transcript: call)
    _ = try? R.add(b, transcript: call)
    expect(R.load(path: R.path(transcript: call)) == .runs([b, a]), "PB-15 A9: two runs stored")
    expect((try? R.delete(transcript: call)) == true && !fm.fileExists(atPath: R.path(transcript: call)), "PB-15 A9: delete removes the analysis")
    expect(fm.fileExists(atPath: call), "PB-15 A9: the call itself stays")
    expect((try? R.delete(transcript: call)) == false, "PB-15 A9: nothing to delete is no error")
    let p = R.path(transcript: call)
    fm.createFile(atPath: p, contents: Data(#"{"version": 99, "runs": []}"#.utf8))
    var threw = false
    do { _ = try R.delete(transcript: call) } catch R.WriteError.unreadable { threw = true } catch {}
    expect(threw && fm.fileExists(atPath: p), "PB-15 A9: a file that does not read is never deleted")
    try? fm.removeItem(atPath: root)

    // 7) i18n: the keys A9 shows, in en.json and uk.json, same placeholders, no em dash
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
    expect(Set(S.keys).isSuperset(of: S.againKeys), "PB-15 A9: the section lists the keys A9 shows")
    for k in S.againKeys {
        let e = en[k] ?? "", u = uk[k] ?? ""
        expect(!e.isEmpty && !u.isEmpty, "PB-15 A9: \(k) in en.json and uk.json")
        expect(holes(e) == holes(u), "PB-15 A9: \(k) has the same placeholders in en and uk")
        expect(!e.contains("\u{2014}") && !u.contains("\u{2014}"), "PB-15 A9: \(k) has no em dash")
    }
    expect(en["analysis.again"] == "Analyse again with..." && uk["analysis.again"] == "Проаналізувати ще раз за..."
           && en["analysis.for_me"] == "For me only" && uk["analysis.for_me"] == "Лише для мене",
           "PB-15 A9: the texts of 10.1 as the spec has them")
    expect(en["analysis.first_run"]?.hasPrefix("Pacenote now analyzes your calls") == true, "PB-15 A9: the first-run note of 10.1")
}
