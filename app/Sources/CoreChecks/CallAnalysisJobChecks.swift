import Foundation
import LiveTipsCore

/// PB-15 A7 (spec docs/specs/PB-15-call-analysis-presets.md, 5.1, 5.4, Decision 6 (a), 9): the call analysis job with a
/// stub route and a fixture transcript. The job writes a validated run to <stem>.analysis.json; it keeps the transcript
/// part of the prompt within the character cap; it asks no metered route past the monthly cap; a rejected key or no
/// credit ends the run at once (no retry, no other route); a malformed answer is asked again once in all; every exit
/// before a request makes none (auto off, a run already there, too short, Sales without its method, no AI). The default
/// of `analysis.auto` (Decision 6 (a), release-1 rule of 5.4): on for a member of an organization, off in a personal
/// space.
func callAnalysisJobPB15() {
    typealias J = CallAnalysisJob
    let fm = FileManager.default
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let text = try? String(contentsOf: repo.appendingPathComponent("rules/call-analysis.yaml"), encoding: .utf8) else {
        expect(false, "PB-15 A7: rules/call-analysis.yaml not found"); return
    }
    let rules = CallAnalysisPresets.parse(text)
    guard let regular = rules.preset("regular"), let sales = rules.preset("sales"), let recruiting = rules.preset("recruiting") else {
        expect(false, "PB-15 A7: the presets"); return
    }

    // --- Decision 6 (a), the release-1 rule: member of an organization on, personal space off, the person's choice wins
    let personalOrg = PacenoteServer.Org(id: "p1", name: "Me", kind: "personal", role: "owner", plan: "solo")
    let teamOrg = PacenoteServer.Org(id: "o1", name: "Acme", kind: "team", role: "member", plan: "team")
    let solo = PacenoteServer.Me(email: "mike@example.com", name: "Mike", orgs: [personalOrg])
    let member = PacenoteServer.Me(email: "emily@example.com", name: "Emily", orgs: [personalOrg, teamOrg])
    expect(!J.memberOfOrganization(nil) && !J.memberOfOrganization(solo) && J.memberOfOrganization(member),
           "PB-15 A7: member of an organization means a team organization in /v1/me")
    expect(J.autoOn(setting: nil, memberOfOrganization: true) && !J.autoOn(setting: nil, memberOfOrganization: false),
           "PB-15 A7: analysis.auto defaults on for an organization member, off in a personal space (Decision 6 (a))")
    expect(!J.autoOn(setting: false, memberOfOrganization: true) && J.autoOn(setting: true, memberOfOrganization: false),
           "PB-15 A7: the person's own analysis.auto wins over the default")
    expect(J.apiAllowed(call: false, project: nil) == false && J.apiAllowed(call: nil, project: false) == false
           && J.apiAllowed(call: true, project: false) == false && J.apiAllowed(call: false, project: true) == false
           && J.apiAllowed(call: true, project: nil) == true && J.apiAllowed(call: nil, project: nil) == nil,
           "PB-15 A7: the call's own AI permission and the registry's, false from either wins")
    var cfg = AppConfig()
    expect(cfg.analysisAuto == nil, "PB-15 A7: analysis.auto is unset by default (the rule decides)")
    cfg.analysisAuto = false
    let round = (try? JSONEncoder().encode(cfg)).flatMap { try? JSONDecoder().decode(AppConfig.self, from: $0) }
    expect(round?.analysisAuto == false, "PB-15 A7: analysis.auto is saved with the settings")
    let older = try? JSONDecoder().decode(AppConfig.self, from: Data("{}".utf8))
    expect(older != nil && older?.analysisAuto == nil, "PB-15 A7: a config without the key keeps it unset")

    // --- the fixture transcript: a 20-minute call, 12 lines of the person's own speech
    var md = "# Live transcript: weekly-sync\n\n- Project: demo\n\n"
    var mine = 0
    for k in 0..<24 {
        let t = String(format: "10:%02d:%02d", k * 50 / 60, k * 50 % 60)
        if k % 2 == 0 {
            mine += 1
            let said = k == 0 ? "Hi Mike, the goal today is to agree on the launch date." :
                k == 10 ? "Okay, so the decision is: we launch on March 3rd." :
                k == 22 ? "To recap, Emily sends the release notes by Friday." : "Line \(k) of mine about the plan."
            md += "[\(t)] Me (en): \(said)\n"
        } else {
            md += "[\(t)] Other [S1] (en): Answer \(k) from the other side.\n"
        }
    }
    md += "[10:20:00] Other [S1] (en): Thanks, bye.\n"
    let tr = J.Transcript.parse(md: md, me: "Me")
    expect(tr.lines.count == 25 && tr.ownLines == mine && mine == 12 && tr.durationS == 1200 && tr.lang == "en" && !tr.tooShort,
           "PB-15 A7: the transcript lines, own lines, duration and language (\(tr.lines.count), \(tr.ownLines), \(tr.durationS), \(tr.lang))")
    expect(J.Transcript(lines: [.init(t: "23:59:00", text: "a", me: true), .init(t: "00:01:00", text: "b", me: false)]).durationS == 120,
           "PB-15 A7: a call past midnight wraps")

    // --- prompt build: criteria with their tests and na conditions, the transcript with line times, the language
    guard let regItems = J.items(regular, method: [], lang: "en") else { expect(false, "PB-15 A7: Regular items"); return }
    expect(regItems.map(\.key) == regular.criteria.map(\.key), "PB-15 A7: Regular criteria in file order")
    let pr = J.prompt(preset: regular, items: regItems, transcript: tr)
    expect(pr.user.contains("[10:00:00] Me: Hi Mike, the goal today") && pr.user.contains("[10:00:50] Them: Answer 1"),
           "PB-15 A7: transcript lines with their times and speakers")
    expect(regular.criteria.allSatisfy { pr.user.contains("- key: \($0.key) (weight \($0.weight))") && pr.user.contains($0.test.en) },
           "PB-15 A7: every criterion with its weight and its test")
    let agenda = regular.criteria.first { $0.key == "agenda" }
    expect(agenda?.naAllowed == true && pr.user.contains("may be \"na\" when: " + (agenda?.naWhen.en ?? "-")) && pr.user.contains("never \"na\""),
           "PB-15 A7: the na condition where allowed, never na elsewhere")
    expect(pr.system.contains("language with code \"en\"") && pr.system.contains("\"criteria\"") && pr.sent == tr.lines.count,
           "PB-15 A7: the call's language and the answer schema; a short call goes whole")
    let ukTr = J.Transcript(lines: (0..<12).map { J.Transcript.Line(t: String(format: "10:%02d:00", $0 * 2), text: "Привіт \($0)", me: $0 % 2 == 0, lang: "uk") })
    let ukPr = J.prompt(preset: regular, items: J.items(regular, method: [], lang: ukTr.lang) ?? [], transcript: ukTr)
    expect(ukTr.lang == "uk" && ukPr.system.contains("code \"uk\"") && ukPr.user.contains(regular.name.uk)
           && ukPr.user.contains(regular.criteria[0].name.uk), "PB-15 A7: a Ukrainian call gets the Ukrainian criteria")
    // a hard flag is in the prompt and never scored
    let rec = J.items(recruiting, method: [], lang: "en") ?? []
    expect(rec.first { $0.key == "unlawful_questions" }.map { $0.flag && $0.weight == 0 } == true,
           "PB-15 A7: a hard flag goes with weight 0 (never scored)")
    // Sales: the method's criteria first, keys that cannot collide; without them no run (fails closed)
    let spiced = [J.MethodCriterion(key: "pain", name: "Pain", explain: "What hurts the client now."),
                  J.MethodCriterion(key: "impact", name: "Impact", explain: "What it costs them.")]
    let si = J.items(sales, methodKey: "spiced", method: spiced, lang: "en")
    expect(si?.prefix(2).map(\.key) == ["method.spiced.pain", "method.spiced.impact"] && si?.prefix(2).allSatisfy { $0.weight == sales.methodWeight && !$0.naAllowed } == true
           && si?.count == 2 + sales.criteria.count, "PB-15 A7: Sales gets its method criteria with the method weight: \(si?.map(\.key) ?? [])")
    expect(J.items(sales, methodKey: "spiced", method: [], lang: "en") == nil && J.items(sales, method: spiced, lang: "en") == nil,
           "PB-15 A7: Sales without its method or its criteria has no items")

    // --- the character cap: a long call keeps the start, the end and the anchors, whole lines, within the cap
    var longLines: [J.Transcript.Line] = []
    for i in 0..<2000 {
        let t = String(format: "%02d:%02d:%02d", 9 + i / 3600, (i / 60) % 60, i % 60)
        let words = String(repeating: "words ", count: 10)
        longLines.append(J.Transcript.Line(t: t, text: "Line number \(i) " + words, me: i % 3 == 0, lang: "en"))
    }
    let long = J.Transcript(lines: longLines)
    let all = long.lines.map { J.render($0).count + 1 }.reduce(0, +)
    let cut = J.window(long.lines, maxChars: J.maxChars, anchors: ["09:16:40"])
    let cutChars = cut.map { J.render($0).count + 1 }.reduce(0, +)
    expect(all > J.maxChars && cutChars <= J.maxChars && cutChars > J.maxChars - 200, "PB-15 A7: the cut fits the cap (\(cutChars) of \(all))")
    expect(cut.first == long.lines.first && cut.last == long.lines.last, "PB-15 A7: the cut keeps the start and the end")
    expect(cut.contains(long.lines[1000]) && cut.contains(long.lines[997]) && cut.contains(long.lines[1003]),
           "PB-15 A7: the cut keeps the lines around an anchor time")
    expect(zip(cut, cut.dropFirst()).allSatisfy { (J.seconds($0.t) ?? 0) < (J.seconds($1.t) ?? 0) }, "PB-15 A7: the cut stays in call order")
    expect(J.maxChars == 24_000, "PB-15 A7: the cap is about 24,000 characters, like the tip judge")
    let longPr = J.prompt(preset: regular, items: regItems, transcript: long)
    let tpart = longPr.user.components(separatedBy: "a long call:\n").last ?? ""
    expect(longPr.sent == cut.count && tpart.count + 1 <= J.maxChars, "PB-15 A7: the prompt's transcript part is within the cap (\(tpart.count))")

    // --- the job with a stub route, on disk
    let root = NSTemporaryDirectory() + "pb15-a7-\(getpid())"
    try? fm.removeItem(atPath: root)
    let live = root + "/live/2026-12-05-weekly-sync"
    try? fm.createDirectory(atPath: live, withIntermediateDirectories: true)
    var n = 0
    func newCall() -> String {
        n += 1
        let p = live + "/2026-12-05-10\(String(format: "%02d", n))-weekly-sync.app.md"
        fm.createFile(atPath: p, contents: Data(md.utf8))
        return p
    }
    let good = #"{"criteria": [{"criterion": "goal", "level": 2, "explanation": "Said at once.", "evidence": [{"quote": "the goal today is to agree on the launch date", "t": "1"}]}, {"criterion": "decisions", "level": 2, "evidence": [{"quote": "the decision is: we launch on March 3rd", "t": "x"}]}, {"criterion": "recap", "level": 1, "evidence": [{"quote": "to recap, Emily sends the release notes", "t": "x"}], "better": "To recap, Emily sends the notes on Friday and we meet Monday."}, {"criterion": "tasks", "level": 2, "evidence": [{"quote": "an invented quote nobody said", "t": "1"}]}], "summary": "A short planning call.", "went_well": ["goal"], "next_time": ["recap"]}"#
    final class Stub {
        var asked: [String] = []
        var prompts: [J.Prompt] = []
        var answers: [String: [J.Answer]] = [:]
        func ask(_ r: String, _ p: J.Prompt) -> J.Answer {
            asked.append(r); prompts.append(p)
            guard var q = answers[r], !q.isEmpty else { return .failed("no answer") }
            let a = q.removeFirst(); answers[r] = q
            return a
        }
    }
    let resolved = CallAnalysisRuns.Resolved(preset: "regular", source: .regularFallback)
    let now = Date(timeIntervalSince1970: 1_796_000_000)
    let month = J.Spend.month(now)
    func input(_ file: String, trigger: CallAnalysisRoute.Trigger = .auto, auto: Bool = true, preset: CallAnalysisPresets.Preset? = nil,
               plan: CallAnalysisRoute.Plan = .routes(["api", "code"]), spend: J.Spend = J.Spend(), tr t: J.Transcript? = nil,
               method: [J.MethodCriterion] = [], wholeCall: Bool = false) -> J.Input {
        J.Input(trigger: trigger, autoOn: auto, transcriptPath: file, transcript: t ?? tr, preset: preset ?? regular, resolved: resolved,
                teamPresets: [], methodKey: method.isEmpty ? "" : "spiced", method: method, wholeCall: wholeCall, plan: plan, spend: spend, now: now)
    }

    // writes a validated run: quotes found and anchored, the invented one dropped, the state and score from the app
    let f1 = newCall()
    let s1 = Stub(); s1.answers["api"] = [.text(good, model: "claude-sonnet-5-5", usd: 0.05)]
    var saved: [J.Spend] = []
    let r1 = J.run(input(f1), ask: s1.ask) { saved.append($0) }
    guard case .written(let st) = r1, case .runs(let onDisk) = CallAnalysisRuns.load(path: CallAnalysisRuns.path(transcript: f1)) else {
        expect(false, "PB-15 A7: the job writes a run: \(r1)"); return
    }
    expect(s1.asked == ["api"] && onDisk.count == 1 && onDisk[0] == st, "PB-15 A7: one request, one run on disk")
    let crit = (st.result["criteria"] as? [[String: Any]]) ?? []
    func lvl(_ k: String) -> String { crit.first { ($0["criterion"] as? String) == k }.map { "\($0["level"] ?? "")" } ?? "?" }
    let goalEv = (crit.first { ($0["criterion"] as? String) == "goal" }?["evidence"] as? [[String: Any]])?.first
    expect(lvl("goal") == "2" && (goalEv?["t"] as? String) == "10:00:00", "PB-15 A7: a found quote anchors to its line's time")
    expect(lvl("tasks") == "not_observed" && lvl("agenda") == "not_observed", "PB-15 A7: an invented quote and a missing criterion are not_observed")
    expect(st.preset == "regular" && st.presetSource == "regular_fallback" && st.route == "api" && st.model == "claude-sonnet-5-5"
           && (st.result["state"] as? String) == "scored" && (st.result["score"] as? Int) == 43,
           "PB-15 A7: the run records preset, source, route, model and the app's state and score (goal 2x2, decisions 2x3, recap 1x2 of 2x14): \(st.result["state"] ?? "") \(st.result["score"] ?? "")")
    expect(saved == [J.Spend(month: month, usd: 0.05)], "PB-15 A7: the paid answer is added to the month's spend")

    // an automatic run never makes a second run for a call that has one; a re-analysis adds one
    let s1b = Stub(); s1b.answers["api"] = [.text(good, model: "m", usd: nil)]
    expect(J.run(input(f1), ask: s1b.ask) == .skipped("has_run") && s1b.asked.isEmpty, "PB-15 A7: auto with a run there, no request")
    let r1c = J.run(input(f1, trigger: .rerun), ask: s1b.ask)
    if case .written = r1c, case .runs(let r) = CallAnalysisRuns.load(path: CallAnalysisRuns.path(transcript: f1)) {
        expect(r.count == 2 && s1b.asked == ["api"], "PB-15 A7: a re-analysis adds a run")
    } else { expect(false, "PB-15 A7: a re-analysis adds a run: \(r1c)") }
    // the whole of a continued call (PB-130) is analyzed again after its rebuild, also with a first-part run there
    let s1d = Stub(); s1d.answers["api"] = [.text(good, model: "m", usd: nil)]
    let r1d = J.run(input(f1, wholeCall: true), ask: s1d.ask)
    if case .written = r1d, case .runs(let r) = CallAnalysisRuns.load(path: CallAnalysisRuns.path(transcript: f1)) {
        expect(r.count == 3 && s1d.asked == ["api"], "PB-15 A7: the whole continued call adds a run")
    } else { expect(false, "PB-15 A7: the whole continued call adds a run: \(r1d)") }
    expect(J.run(input(f1, auto: false, wholeCall: true), ask: s1d.ask) == .skipped("auto_off") && s1d.asked.count == 1,
           "PB-15 A7: the whole continued call still obeys analysis.auto")

    // zero-request exits
    let f2 = newCall()
    let s2 = Stub(); s2.answers["api"] = [.text(good, model: "m", usd: 0.01)]
    expect(J.run(input(f2, auto: false), ask: s2.ask) == .skipped("auto_off"), "PB-15 A7: analysis.auto off, no automatic run")
    let short = J.Transcript.parse(md: md.components(separatedBy: "\n").prefix(12).joined(separator: "\n"), me: "Me")
    expect(short.tooShort && J.run(input(f2, tr: short), ask: s2.ask) == .skipped("too_short"), "PB-15 A7: too short, no request")
    // PB-336: by hand only the duration stops a run; the own-lines limit does not (thin_evidence still applies)
    expect(short.shortReason(manual: false) == .ownLines(short.ownLines) && short.shortReason(manual: true) == nil,
           "PB-336: a call of minutes with few own lines misses the own-lines limit only")
    let s2r = Stub(); s2r.answers["api"] = [.text(good, model: "m", usd: nil)]
    let r2r = J.run(input(newCall(), trigger: .rerun, tr: short), ask: s2r.ask)      // its own call: f2 stays without a run
    if case .written(let st) = r2r {
        expect(s2r.asked == ["api"] && (st.result["state"] as? String) != "too_short", "PB-336: a re-analysis of a call with few own lines runs and is not too_short: \(st.result["state"] ?? "")")
    } else { expect(false, "PB-336: a re-analysis of a call with few own lines runs: \(r2r)") }
    let brief = J.Transcript(lines: (0..<12).map { .init(t: String(format: "10:00:%02d", $0 * 8), text: "Line \($0).", me: true) })
    expect(brief.shortReason(manual: true) == .duration(seconds: 88) && J.run(input(f2, trigger: .rerun, tr: brief), ask: s2.ask) == .skipped("too_short"),
           "PB-336: under 3 minutes stops even a re-analysis, no request")

    // PB-336: the two shapes of the tester's calls: 8.7 min with 69 lines (7 of them the person's), 6.7 min with 71 (12)
    let shapeA = J.Transcript.parse(md: shapeMD(lines: 69, seconds: 522, mineEvery: 10), me: "Me")
    let shapeB = J.Transcript.parse(md: shapeMD(lines: 71, seconds: 402, mineEvery: 6), me: "Me")
    expect(shapeA.lines.count == 69 && shapeA.durationS == 522 && shapeA.ownLines == 7 && shapeA.shortReason(manual: false) == .ownLines(7)
           && shapeA.shortReason(manual: true) == nil && shapeA.logFacts == "minutes=8.7 own_lines=7 limits=3.0min,10",
           "PB-336: 8.7 min, 69 lines, 7 own: the own-lines limit is missed, not the duration (\(shapeA.logFacts))")
    expect(shapeB.lines.count == 71 && shapeB.durationS == 402 && shapeB.ownLines == 12 && shapeB.shortReason(manual: false) == nil
           && shapeB.logFacts == "minutes=6.7 own_lines=12 limits=3.0min,10",
           "PB-336: 6.7 min, 71 lines, 12 own: passes (\(shapeB.logFacts))")
    let sA = Stub(); sA.answers["api"] = [.text(good, model: "m", usd: nil)]
    expect(J.run(input(newCall(), tr: shapeA), ask: sA.ask) == .skipped("too_short") && sA.asked.isEmpty, "PB-336: 8.7 min with 7 own lines: no automatic request")
    let sB = Stub(); sB.answers["api"] = [.text(good, model: "m", usd: nil)]
    if case .written = J.run(input(newCall(), tr: shapeB), ask: sB.ask) { expect(sB.asked == ["api"], "PB-336: 6.7 min with 12 own lines is analyzed") }
    else { expect(false, "PB-336: 6.7 min with 12 own lines is analyzed") }
    let sA2 = Stub(); sA2.answers["api"] = [.text(good, model: "m", usd: nil)]
    if case .written(let st) = J.run(input(newCall(), trigger: .rerun, tr: shapeA), ask: sA2.ask) {
        expect((st.result["state"] as? String) != "too_short", "PB-336: by hand the 8.7 min call is analyzed")
    } else { expect(false, "PB-336: by hand the 8.7 min call is analyzed") }
    // what the page says: the limit missed and the measured value, with the button only for the own-lines limit
    let sec = CallAnalysisSection.self
    expect(sec.limitNote(shapeA.shortReason(manual: false)) == CallAnalysisSection.Text("analysis.too_short.own", ["n": "7", "limit": "10"])
           && sec.limitNote(brief.shortReason(manual: false)) == CallAnalysisSection.Text("analysis.too_short.duration", ["min": "1.4", "limit": "3"])
           && sec.limitNote(shapeB.shortReason(manual: false)) == nil,
           "PB-336: the page names the limit and the measured value")
    expect(sec.status(running: false, last: .skipped("too_short"), short: shapeA.shortReason(manual: false)) == sec.limitNote(.ownLines(7))
           && sec.status(running: false, last: nil, short: .ownLines(7), hasRuns: false) == sec.limitNote(.ownLines(7))
           && sec.status(running: false, last: nil, short: .ownLines(7), hasRuns: true) == nil
           && sec.status(running: false, last: .skipped("too_short")) == CallAnalysisSection.Text("analysis.too_short"),
           "PB-336: the state line quotes the limit also in a later session, and no note once a run exists")
    expect(sec.canRunAnyway(.ownLines(7), hasRuns: false) && !sec.canRunAnyway(.ownLines(7), hasRuns: true)
           && !sec.canRunAnyway(.duration(seconds: 90), hasRuns: false) && !sec.canRunAnyway(nil, hasRuns: false),
           "PB-336: Analyze anyway only for the own-lines limit and only without a run")

    // own lines are the microphone label's lines: a rename, a merge or an unrecognized voice changes no count
    let tagged = shapeMD(lines: 69, seconds: 522, mineEvery: 10).replacingOccurrences(of: "Other [S1]", with: "Other [S3]")
    let renamed: [String: Any] = ["clusters": ["S2": ["name": "Mike", "seconds": 90.0], "S3": ["name": "Emily", "seconds": 300.0]],
                                  "merged": ["S3": "S2"], "overrides": [String: String](), "edited_at": 1.0]
    expect(J.Transcript.parse(md: tagged, me: "Me", speakers: renamed).ownLines == 7 && J.Transcript.parse(md: tagged, me: "Me").ownLines == 7,
           "PB-336: own lines survive renamed and merged speakers and an unrecognized voice")
    expect(J.Transcript.parse(md: shapeMD(lines: 69, seconds: 522, mineEvery: 10, me: "Я"), me: "Me").ownLines == 7
           && J.Transcript.parse(md: shapeMD(lines: 69, seconds: 522, mineEvery: 10, me: "Me"), me: "Я").ownLines == 7,
           "PB-336: a call recorded under the other interface language still counts its own lines")
    // lines the person moved to another speaker are not theirs, as on the call page
    let moved: [String: Any] = ["clusters": ["S2": ["name": "Mike", "seconds": 90.0]], "merged": [String: String](),
                                "overrides": ["00:00:00": "S2", "00:01:16": "S2"], "edited_at": 1.0]
    expect(J.Transcript.parse(md: shapeMD(lines: 69, seconds: 522, mineEvery: 10), me: "Me", speakers: moved).ownLines == 5,
           "PB-336: a line moved to another speaker is not counted as the person's")
    // the job reads the call's speakers.json itself (the app parses the file without it): 12 own lines, 3 moved, 9 left
    let fMoved = live + "/2026-12-05-1130-weekly-sync.app.md"
    let mdB = shapeMD(lines: 71, seconds: 402, mineEvery: 6)
    fm.createFile(atPath: fMoved, contents: Data(mdB.utf8))
    let spPath = CallLayout.sidecar(of: fMoved, ".speakers.json")
    try? fm.createDirectory(atPath: (spPath as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
    var movedB: [String: String] = [:]
    for l in shapeB.lines.filter(\.me).prefix(3) { movedB[l.t] = "S1" }
    let movedSnap: [String: Any] = ["clusters": [String: Any](), "merged": [String: String](), "overrides": movedB, "edited_at": 1.0]
    fm.createFile(atPath: spPath, contents: try? JSONSerialization.data(withJSONObject: movedSnap))
    let sMoved = Stub(); sMoved.answers["api"] = [.text(good, model: "m", usd: nil)]
    expect(J.run(input(fMoved, tr: shapeB), ask: sMoved.ask) == .skipped("too_short") && sMoved.asked.isEmpty,
           "PB-336: the job counts the moves in speakers.json, 12 own lines with 3 moved miss the limit")
    expect(J.Transcript.load(path: fMoved, me: "Me")?.ownLines == 9 && J.Transcript.load(path: fMoved, me: "Me")?.shortReason(manual: false) == .ownLines(9)
           && J.Transcript.load(path: live + "/none.app.md", me: "Me") == nil,
           "PB-336: the call page reads the same count as the job")
    // the section upgrades the page's plain state line with the measured value; 179 s never reads as 3.0 of 3
    expect(sec.withLimit(CallAnalysisSection.Text("analysis.too_short"), short: .ownLines(7), hasRuns: false) == sec.limitNote(.ownLines(7))
           && sec.withLimit(nil, short: .ownLines(7), hasRuns: false) == sec.limitNote(.ownLines(7))
           && sec.withLimit(nil, short: .ownLines(7), hasRuns: true) == nil
           && sec.withLimit(CallAnalysisSection.Text("analysis.running"), short: .ownLines(7), hasRuns: false) == CallAnalysisSection.Text("analysis.running")
           && sec.withLimit(CallAnalysisSection.Text("analysis.too_short"), short: nil, hasRuns: false) == CallAnalysisSection.Text("analysis.too_short"),
           "PB-336: the page's state line names the limit")
    expect(sec.limitNote(.duration(seconds: 179)) == CallAnalysisSection.Text("analysis.too_short.duration", ["min": "2.9", "limit": "3"]),
           "PB-336: the shown minutes are floored")
    expect(J.run(input(f2, preset: sales), ask: s2.ask) == .skipped("no_method_criteria"), "PB-15 A7: Sales without its method, no request")
    expect(J.run(input(f2, plan: .noAI), ask: s2.ask) == .state(.noAI) && J.run(input(f2, plan: .localOnly), ask: s2.ask) == .state(.localOnly),
           "PB-15 A7: no AI allowed, the A6 state and no request")
    expect(s2.asked.isEmpty && CallAnalysisRuns.load(path: CallAnalysisRuns.path(transcript: f2)) == .missing,
           "PB-15 A7: none of these asked or wrote anything")
    // Sales with its method: the method criteria are asked for
    let s2s = Stub(); s2s.answers["api"] = [.text(#"{"criteria": [{"criterion": "method.spiced.pain", "level": 0}]}"#, model: "m", usd: nil)]
    let rs = J.run(input(f2, preset: sales, method: spiced), ask: s2s.ask)
    expect(rs.code == "ok" && (s2s.prompts.first?.user.contains("- key: method.spiced.pain (weight \(sales.methodWeight))") ?? false),
           "PB-15 A7: a Sales run asks for its method criteria: \(rs)")

    // the monthly cap: a metered route past the cap is not asked; an account route still is
    let f3 = newCall()
    let full = J.Spend(month: month, usd: J.monthCapUSD)
    let s3 = Stub(); s3.answers["code"] = [.text(good, model: "sonnet", usd: 0.3)]
    var saved3: [J.Spend] = []
    let r3 = J.run(input(f3, spend: full), ask: s3.ask) { saved3.append($0) }
    expect(r3.code == "ok" && s3.asked == ["code"], "PB-15 A7: over the monthly cap the API is skipped, the account answers: \(s3.asked)")
    expect(saved3.isEmpty, "PB-15 A7: an account route adds nothing to the job's spend")
    let f4 = newCall()
    let s4 = Stub()
    expect(J.run(input(f4, plan: .routes(["api", "openai"]), spend: full), ask: s4.ask) == .skipped("month_cap") && s4.asked.isEmpty,
           "PB-15 A7: only metered routes and the cap reached, no request")
    // last month's spend does not count
    let s4b = Stub(); s4b.answers["api"] = [.text(good, model: "m", usd: 0.02)]
    expect(J.run(input(f4, spend: J.Spend(month: "2020-01", usd: 99)), ask: s4b.ask).code == "ok" && s4b.asked == ["api"],
           "PB-15 A7: another month's spend is not this month's")
    // the cap is checked before the retry too
    let f4c = newCall()
    let s4c = Stub(); s4c.answers["api"] = [.text("not json", model: "m", usd: J.monthCapUSD), .text(good, model: "m", usd: 0.01)]
    expect(J.run(input(f4c, plan: .routes(["api"])), ask: s4c.ask) == .skipped("month_cap") && s4c.asked == ["api"],
           "PB-15 A7: a malformed paid answer that reaches the cap is not asked again on a metered route")
    let sp = J.Spend(month: month, usd: 1).adding(0.5, now: now).adding(.nan, now: now).adding(-3, now: now)
    expect(sp == J.Spend(month: month, usd: 1.5) && J.Spend(json: sp.json) == sp && J.Spend(json: Data("x".utf8)) == J.Spend(),
           "PB-15 A7: the spend file reads back, bad numbers add nothing")

    // a rejected key or no credit ends the run at once: no retry, no other route, nothing written
    let f5 = newCall()
    for (a, code) in [(J.Answer.rejected("HTTP 401 invalid x-api-key"), "key_rejected"), (.noCredit("credit balance is too low"), "no_credit")] {
        let s = Stub(); s.answers["api"] = [a]; s.answers["code"] = [.text(good, model: "m", usd: nil)]
        let r = J.run(input(f5), ask: s.ask)
        expect(r.code == code && s.asked == ["api"] && CallAnalysisRuns.load(path: CallAnalysisRuns.path(transcript: f5)) == .missing,
               "PB-15 A7: \(code) ends the run at once: \(r), asked \(s.asked)")
    }
    expect(J.Answer.classify(route: "api", ok: false, text: "", model: "", usd: nil, error: "HTTP 401: invalid x-api-key") == .rejected("HTTP 401: invalid x-api-key")
           && J.Answer.classify(route: "openai", ok: false, text: "", model: "", usd: nil, error: "insufficient_quota") == .noCredit("insufficient_quota")
           && J.Answer.classify(route: "api", ok: false, text: "", model: "", usd: nil, error: "billing_error: credit balance is too low") == .noCredit("billing_error: credit balance is too low")
           && J.Answer.classify(route: "api", ok: false, text: "", model: "", usd: nil, error: "timed out") == .failed("timed out")
           && J.Answer.classify(route: "api", ok: true, text: "{}", model: "m", usd: 0.1, error: "") == .text("{}", model: "m", usd: 0.1),
           "PB-15 A7: the AI's error is classified: rejected, no credit or a failure to switch on")

    // a failing route goes to the next one of the plan
    let s6 = Stub(); s6.answers["api"] = [.failed("HTTP 529 overloaded")]; s6.answers["code"] = [.text(good, model: "sonnet", usd: nil)]
    let r6 = J.run(input(newCall()), ask: s6.ask)
    expect(r6.code == "ok" && s6.asked == ["api", "code"], "PB-15 A7: a route failure tries the next route: \(s6.asked)")
    let s6b = Stub()
    let r6b = J.run(input(newCall()), ask: s6b.ask)
    expect(r6b == .failed(code: "route_failed", why: "no answer") && s6b.asked == ["api", "code"], "PB-15 A7: every route failed: \(r6b)")

    // a malformed answer is asked again once in all, then invalid_answer and no file
    let f7 = newCall()
    let s7 = Stub(); s7.answers["api"] = [.text("Sure! Here is the JSON", model: "m", usd: nil), .text(good, model: "m", usd: nil)]
    expect(J.run(input(f7), ask: s7.ask).code == "ok" && s7.asked == ["api", "api"], "PB-15 A7: a malformed answer is asked again once")
    let f8 = newCall()
    let s8 = Stub(); s8.answers["api"] = [.text("{}", model: "m", usd: nil), .failed("x")]
    s8.answers["code"] = [.text("{\"criteria\": [{\"criterion\": \"goal\", \"level\": \"2\"}]}", model: "m", usd: nil), .text(good, model: "m", usd: nil)]
    let r8 = J.run(input(f8), ask: s8.ask)
    expect(r8 == .failed(code: CallAnalysis.invalidAnswer, why: "") && s8.asked == ["api", "api", "code"]
           && CallAnalysisRuns.load(path: CallAnalysisRuns.path(transcript: f8)) == .missing,
           "PB-15 A7: two malformed answers in all end the run, nothing partial written: \(r8) \(s8.asked)")

    // a runs file that does not read is never replaced
    let f9 = newCall()
    let p9 = CallAnalysisRuns.path(transcript: f9)
    try? fm.createDirectory(atPath: (p9 as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
    fm.createFile(atPath: p9, contents: Data("{\"version\": 99}".utf8))
    let s9 = Stub(); s9.answers["api"] = [.text(good, model: "m", usd: nil)]
    expect(J.run(input(f9), ask: s9.ask).code == "unreadable" && s9.asked.isEmpty, "PB-15 A7: auto with an unreadable file, no request")
    expect(J.run(input(f9, trigger: .rerun), ask: s9.ask).code == "unreadable" && s9.asked.isEmpty
           && fm.contents(atPath: p9) == Data("{\"version\": 99}".utf8),
           "PB-15 A7: a re-analysis never replaces an unreadable file and pays for no request")
    try? fm.removeItem(atPath: root)
}

/// PB-336: a call of `lines` lines over `seconds`, the person's own (label `me`) at every `mineEvery`th line, the rest "Other [S1]".
private func shapeMD(lines: Int, seconds: Int, mineEvery: Int, me: String = "Me") -> String {
    var md = "# Live transcript: weekly-sync\n\n"
    for i in 0..<lines {
        let s = i * seconds / (lines - 1)
        let t = String(format: "%02d:%02d:%02d", s / 3600, s % 3600 / 60, s % 60)
        md += i % mineEvery == 0 ? "[\(t)] \(me) (en): My line \(i) about the plan.\n" : "[\(t)] Other [S1] (en): Answer \(i) from the other side.\n"
    }
    return md
}
