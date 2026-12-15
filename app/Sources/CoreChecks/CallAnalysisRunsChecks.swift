import Foundation
import LiveTipsCore

/// PB-15 A4 (spec docs/specs/PB-15-call-analysis-presets.md, 3 item 4, 5.2, 6.2, 7.3, 7.4, 9): the runs file
/// <stem>.analysis.json and the re-analysis rules. A rerun adds a run (never overwrites), keeps up to 5 latest first
/// (the latest shareable run is never the one dropped),
/// records `preset_source`; the shareable run is the latest team-preset run; a run with a preset that is not a team
/// preset of the call is "For me only" and never shareable; a team-preset run cannot be made "For me only".
func callAnalysisRerunPB15() {
    typealias R = CallAnalysisRuns
    let fm = FileManager.default
    let t0 = Date(timeIntervalSince1970: 1_796_000_000)

    // a validated run of A3 to store
    let specs = [CallAnalysis.Spec(key: "goal", weight: 2, naAllowed: false), CallAnalysis.Spec(key: "recap", weight: 2, naAllowed: false)]
    let lines = [CallAnalysis.Line(t: "00:00:05", text: "Our goal today is to agree on the budget, Emily."),
                 CallAnalysis.Line(t: "00:12:40", text: "So to recap, Mike sends the plan on Friday.")]
    let answer = CallAnalysis.parseAnswer(#"{"criteria": [{"criterion": "goal", "level": 2, "evidence": [{"quote": "our goal today", "t": "9"}]}, {"criterion": "recap", "level": 1, "evidence": [{"quote": "so to recap", "t": "1"}], "better": "Let us recap who does what."}], "summary": "A short budget call."}"#)
    guard let a = answer, let run = CallAnalysis.validate(a, criteria: specs, lines: lines, roles: [:], durationS: 1800, ownLines: 40) else {
        expect(false, "PB-15 A4: a validated run to store"); return
    }

    // the file: next to the call, in its .work/, and a file of the call by key (moves and goes with it)
    let call = "/p/live/2026-12-05-weekly-sync/2026-12-05-1000-weekly-sync.app.md"
    expect(R.path(transcript: call) == "/p/live/2026-12-05-weekly-sync/.work/2026-12-05-1000-weekly-sync.app.analysis.json",
           "PB-15 A4: the runs file is in the call folder's .work/ (\(R.path(transcript: call)))")
    expect(R.path(transcript: "/p/live/2026-12-05-1000-x.app.md") == "/p/live/2026-12-05-1000-x.app.analysis.json", "PB-15 A4: legacy flat call")
    expect(CallReassign.belongs((R.path(transcript: call) as NSString).lastPathComponent, key: CallReassign.key(call)),
           "PB-15 A4: the runs file belongs to the call by key, so it moves and is deleted with the call")
    expect(CallLayout.parse("2026-12-05-1000-weekly-sync.app.analysis.json")?.visible == false, "PB-15 A4: a service file, not shown on top")
    expect(R.maxRuns == 5, "PB-15 A4: up to 5 runs")

    // preset_source by rule (5.2, 7.4); "For me only" follows from it, there is no flag
    let team = R.Resolved(preset: "support", source: .team)
    expect(R.source(preset: "support", resolved: team, teamPresets: ["support"]) == .team, "PB-15 A4: the call's own preset keeps its source")
    expect(R.source(preset: "sales", resolved: team, teamPresets: ["support"]) == .personChoice, "PB-15 A4: another preset is person_choice")
    let many = R.Resolved(preset: "regular", source: .orgDefaultManyTeams)
    expect(R.source(preset: "support", resolved: many, teamPresets: ["support", "sales"]) == .teamChoice
           && R.source(preset: "sales", resolved: many, teamPresets: ["support", "sales"]) == .teamChoice
           && R.source(preset: "recruiting", resolved: many, teamPresets: ["support", "sales"]) == .personChoice
           && R.source(preset: "regular", resolved: many, teamPresets: ["support", "sales"]) == .orgDefaultManyTeams,
           "PB-15 A4: a preset of the person's teams is team_choice (7.4 cases 3 and 4)")
    let fallback = R.Resolved(preset: "regular", source: .regularFallback)
    expect(R.source(preset: "regular", resolved: fallback, teamPresets: []) == .regularFallback
           && R.source(preset: "sales", resolved: fallback, teamPresets: []) == .personChoice, "PB-15 A4: rule 6, any other preset is person_choice")
    let personal = R.Resolved(preset: "project", source: .personal)
    expect(R.source(preset: "project", resolved: personal, teamPresets: []) == .personal
           && R.source(preset: "regular", resolved: personal, teamPresets: []) == .personChoice, "PB-15 A4: personal space")
    // a team preset is never person_choice, whatever the caller asks for
    for src in R.Source.allCases where src != .personChoice && src != .teamChoice {
        let res = R.Resolved(preset: "support", source: src)
        expect(R.source(preset: "support", resolved: res, teamPresets: ["support"]) != .personChoice, "PB-15 A4: \(src.rawValue) run of the call's preset is not For me only")
    }
    let shareableSources: Set<R.Source> = [.project, .team, .orgDefaultNoTeam, .orgDefaultManyTeams, .teamChoice]
    func entry(_ id: String, _ src: String) -> [String: Any] {
        ["id": id, "at": "2026-12-05T10:00:00Z", "preset": "regular", "preset_source": src, "route": "openai", "model": "gpt", "result": run.json]
    }
    let table = R.decode(try! JSONSerialization.data(withJSONObject: ["version": 1, "runs": R.Source.allCases.map { entry($0.rawValue, $0.rawValue) }])) ?? []
    expect(table.count == R.Source.allCases.count, "PB-15 A4: one stored run per source")
    for s in table {
        guard let src = s.source else { expect(false, "PB-15 A4: \(s.presetSource) reads back"); continue }
        expect(s.shareable == shareableSources.contains(src), "PB-15 A4: \(src.rawValue) shareable is \(s.shareable)")
        expect(s.forMeOnly == (src == .personChoice), "PB-15 A4: \(src.rawValue) For me only is \(s.forMeOnly)")
        expect(!(s.shareable && s.forMeOnly), "PB-15 A4: never both")
    }
    // a file cannot make a team-preset run "For me only", and an unknown source is neither shareable nor labelled
    let forged: [String: Any] = ["id": "f", "at": "2026-12-05T10:00:00Z", "preset": "support", "preset_source": "team", "for_me_only": true,
                                 "route": "openai", "model": "gpt", "result": run.json]
    let unknown: [String: Any] = ["id": "u", "at": "2026-12-05T10:00:00Z", "preset": "support", "preset_source": "boss_said",
                                  "route": "openai", "model": "gpt", "result": run.json]
    let readBack = R.decode(try! JSONSerialization.data(withJSONObject: ["version": 1, "runs": [forged, unknown]]))
    expect(readBack?.count == 2 && readBack?[0].shareable == true && readBack?[0].forMeOnly == false, "PB-15 A4: a stored flag cannot hide a team-preset run")
    expect(readBack?[1].shareable == false && readBack?[1].forMeOnly == false && readBack?[1].source == nil, "PB-15 A4: an unknown source fails closed")

    let now = R.Stored(preset: "regular", resolved: R.Resolved(preset: "regular", source: .team), teamPresets: [], route: "openai", model: "gpt", result: run)
    expect(R.decode((try? R.encode([now])) ?? Data()) == [now] && !now.id.isEmpty, "PB-15 A4: a run made now reads back equal (time in whole seconds)")
    // encode throws rather than writing an empty file; its guard rejects a non-finite number before the encoder sees it
    expect(!JSONSerialization.isValidJSONObject(["x": Double.nan]) && !JSONSerialization.isValidJSONObject(["x": Double.infinity]),
           "PB-15 A4: a non-finite number is caught by the validity check, not encoded")
    // the constructor sets the source by rule: the caller cannot store a team preset as For me only, nor share another
    let teamRun = R.Stored(preset: "support", resolved: team, teamPresets: ["support"], route: "a", model: "m", result: run)
    let otherRun = R.Stored(preset: "sales", resolved: team, teamPresets: ["support"], route: "a", model: "m", result: run)
    expect(teamRun.source == .team && teamRun.shareable && !teamRun.forMeOnly, "PB-15 A4: the team-preset run is shareable")
    expect(otherRun.source == .personChoice && otherRun.forMeOnly && !otherRun.shareable, "PB-15 A4: another preset is For me only")

    // the file on disk: add, cap, order, no overwrite
    let root = NSTemporaryDirectory() + "pb15-a4-\(getpid())"
    try? fm.removeItem(atPath: root)
    let live = root + "/live/2026-12-05-weekly-sync"
    try? fm.createDirectory(atPath: live, withIntermediateDirectories: true)
    let transcript = live + "/2026-12-05-1000-weekly-sync.app.md"
    fm.createFile(atPath: transcript, contents: Data("# call\n".utf8))
    let path = R.path(transcript: transcript)
    expect(R.load(path: path) == .missing, "PB-15 A4: no file before the first run")
    func add(_ id: String, _ preset: String, _ m: Double) -> [R.Stored]? {
        try? R.add(R.Stored(preset: preset, resolved: team, teamPresets: ["support"], route: "anthropic", model: "claude", result: run,
                            id: id, at: t0.addingTimeInterval(m * 60)), transcript: transcript)
    }
    _ = add("r1", "support", 0)
    let after2 = add("r2", "support", 1)
    expect(after2?.map(\.id) == ["r2", "r1"], "PB-15 A4: a rerun with the same preset adds a run, the older one stays")
    _ = add("r3", "sales", 2)
    if case .runs(let rs) = R.load(path: path) {
        expect(rs.map(\.id) == ["r3", "r2", "r1"] && rs.map { $0.source?.rawValue ?? "" } == ["person_choice", "team", "team"],
               "PB-15 A4: latest first, preset_source recorded")
        expect(R.shareable(rs)?.id == "r2", "PB-15 A4: the latest team-preset run is shareable, not the For me only one above it")
        let back = rs[2]
        expect(back.preset == "support" && back.route == "anthropic" && back.model == "claude" && back.at == t0
               && (back.result as NSDictionary).isEqual(to: run.json), "PB-15 A4: a run reads back as written")
    } else { expect(false, "PB-15 A4: the file reads back") }
    for (i, id) in ["r4", "r5", "r6", "r7"].enumerated() { _ = add(id, "recruiting", Double(3 + i)) }
    if case .runs(let rs) = R.load(path: path) {
        // r1 goes at r6 and r3 at r7; r2, the latest team-preset run, is never dropped by For me only reruns (7.3,
        // Decision 2 (b): the lead's copy goes only when the call turns private or the analysis is deleted)
        expect(rs.map(\.id) == ["r7", "r6", "r5", "r4", "r2"], "PB-15 A4: up to 5 kept, the oldest other than the shareable run dropped (\(rs.map(\.id)))")
        expect(R.shareable(rs)?.id == "r2", "PB-15 A4: For me only reruns do not push the shareable run out")
    } else { expect(false, "PB-15 A4: the file reads back after the cap") }
    expect(R.shareable([]) == nil, "PB-15 A4: no run, nothing shareable")

    // the cap without a disk: the latest shareable run is kept, every other run drops oldest first
    func mk(_ id: String, _ preset: String) -> R.Stored {
        R.Stored(preset: preset, resolved: team, teamPresets: ["support"], route: "a", model: "m", result: run, id: id, at: t0)
    }
    func fold(_ list: [R.Stored]) -> [R.Stored] { list.reduce([]) { R.adding($1, to: $0) } }
    let oneTeamFiveOther = fold([mk("t", "support")] + (1...5).map { mk("o\($0)", "sales") })
    expect(oneTeamFiveOther.map(\.id) == ["o5", "o4", "o3", "o2", "t"] && R.shareable(oneTeamFiveOther)?.id == "t",
           "PB-15 A4: one team run and five For me only reruns keep the team run (\(oneTeamFiveOther.map(\.id)))")
    let sixTeam = fold((1...6).map { mk("t\($0)", "support") })
    expect(sixTeam.map(\.id) == ["t6", "t5", "t4", "t3", "t2"] && R.shareable(sixTeam)?.id == "t6", "PB-15 A4: six team runs, a plain cap")
    let newTeam = fold([mk("t1", "support")] + (1...5).map { mk("o\($0)", "sales") } + [mk("t2", "support")])
    expect(newTeam.map(\.id) == ["t2", "o5", "o4", "o3", "o2"] && R.shareable(newTeam)?.id == "t2",
           "PB-15 A4: a newer team run frees the older one to drop (\(newTeam.map(\.id)))")
    // a file that already holds more than 5 runs (hand edited): several drop at once and the shareable run still stays
    let long = (1...6).reversed().map { mk("o\($0)", "sales") } + [mk("t", "support")]
    let trimmed = R.adding(mk("n", "sales"), to: long)
    expect(trimmed.map(\.id) == ["n", "o6", "o5", "o4", "t"] && R.shareable(trimmed)?.id == "t",
           "PB-15 A4: dropping several runs at once keeps the shareable run (\(trimmed.map(\.id)))")
    let noTeam = fold((1...6).map { mk("o\($0)", "sales") })
    expect(noTeam.map(\.id) == ["o6", "o5", "o4", "o3", "o2"] && R.shareable(noTeam) == nil, "PB-15 A4: no shareable run, the oldest drops")
    // readable by the person only (6.2)
    let perms = (try? fm.attributesOfItem(atPath: path))?[.posixPermissions] as? Int
    expect(perms == 0o600, "PB-15 A4: the runs file is 0600 (\(String(describing: perms)))")

    // a file that is not ours or from a newer app is never replaced
    let bad = live + "/2026-12-05-1100-other.app.md"
    let badPath = R.path(transcript: bad)
    try? fm.createDirectory(atPath: (badPath as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
    // one good and one broken run: the file as a whole does not read, so the good run is never rewritten away
    let goodAndBroken = String(data: try! JSONSerialization.data(withJSONObject: ["version": 1, "runs": [entry("g", "team"), ["id": "b", "preset": "sales"]]]),
                               encoding: .utf8)!
    for content in ["not json", #"{"version": 2, "runs": []}"#, #"{"runs": "x"}"#, goodAndBroken] {
        fm.createFile(atPath: badPath, contents: Data(content.utf8))
        expect(R.load(path: badPath) == .unreadable, "PB-15 A4: \(content) is unreadable")
        let r = try? R.add(R.Stored(preset: "regular", resolved: team, teamPresets: [], route: "a", model: "m", result: run, id: "n", at: t0), transcript: bad)
        expect(r == nil && fm.contents(atPath: badPath) == Data(content.utf8), "PB-15 A4: \(content) is left as it was, not overwritten")
    }
    try? fm.removeItem(atPath: root)
}
