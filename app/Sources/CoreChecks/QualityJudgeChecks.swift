import Foundation
import LiveTipsCore

/// PB-92 (CQ3): the switch and its default, the app's rules in their order, the judge environment pinned to the saved
/// route, the queue (one requeue after a call start) and expiry. The call's rules, the caps, the budget and the stops
/// are checked by spikes/m0/tests/test_quality_judge_pb92.py.
func qualityJudgePB92() {
    // The Privacy switch: on by default, kept when saved off, the developer switch gone
    expect(AppConfig().shareQuality == true, "PB-92: Rate tips on some calls is on by default")
    let off = try? JSONDecoder().decode(AppConfig.self, from: Data(#"{"shareQuality": false, "judgeAfterCall": true}"#.utf8))
    expect(off?.shareQuality == false, "PB-92: a saved off stays off (an old developer switch is ignored)")
    let enc = (try? JSONEncoder().encode(AppConfig())).flatMap { String(data: $0, encoding: .utf8) } ?? ""
    expect(enc.contains("\"shareQuality\"") && !enc.contains("judgeAfterCall"), "PB-92: the config saves shareQuality, no judgeAfterCall")
    // The switch works only under Help improve Pacenote (the row is disabled otherwise)
    expect(QualityJudge.analyticsOn(shareUsage: true, usageLog: true), "PB-92: analytics on")
    expect(!QualityJudge.analyticsOn(shareUsage: true, usageLog: false) && !QualityJudge.analyticsOn(shareUsage: false, usageLog: true),
           "PB-92: Help improve Pacenote off (or the usage log off) disables the switch")

    // The app's rules in the spec's order (1, 2, 12 to 15)
    typealias R = QualityJudge.Route
    let ok = R(route: "api", available: true, due: true, rejected: false, nearLimit: false)
    func why(_ q: Bool = true, _ a: Bool = true, r: R = ok, economy: Bool = false) -> String {
        QualityJudge.appWhy(shareQuality: q, analytics: a, route: r, economy: economy)
    }
    expect(why() == "", "PB-92: every app rule passes")
    expect(why(false, false) == "off" && why(true, false) == "analytics_off", "PB-92: off, then analytics_off")
    expect(why(r: R(route: "local", available: true, due: true, rejected: false, nearLimit: false)) == "local_route", "PB-92: the model on this Mac is never the judge")
    expect(why(r: R(route: "api", available: false, due: true, rejected: false, nearLimit: false)) == "no_route", "PB-92: no key, no route")
    expect(why(r: R(route: "code", available: true, due: false, rejected: false, nearLimit: false)) == "no_route", "PB-92: an AI that is out, no route")
    expect(why(r: R(route: "openai", available: true, due: true, rejected: true, nearLimit: false)) == "no_route", "PB-92: a rejected key (PB-97), no route")
    expect(why(r: R(route: "", available: true, due: true, rejected: false, nearLimit: false)) == "no_route", "PB-92: nothing saved, no route")
    expect(why(economy: true) == "economy", "PB-92: economy mode")
    expect(why(r: R(route: "gemini", available: true, due: true, rejected: false, nearLimit: true)) == "near_limit", "PB-92: a metered provider near its limit")
    expect(why(r: R(route: "code", available: true, due: true, rejected: false, nearLimit: true)) == "", "PB-92: plan routes have no limit rule")
    expect(why(false, true, r: R(route: "local", available: false, due: false, rejected: true, nearLimit: true), economy: true) == "off",
           "PB-92: the first failing rule is the reason")

    // The judge environment: pinned to the saved route even when the base has auto, a chain and fallbacks on
    let base = ["LT_AI_ROUTE": "code", "LT_AI_AUTO": "1", "LT_AI_CHAIN": "[\"code\",\"api\",\"local\"]", "LT_LOCAL_FALLBACK": "1",
                "LT_GEMINI_FALLBACK": "1", "LT_OPENAI_MODEL": "gpt-6-luna", "CLAUDE_API": "k", "LT_AI_STATE": "/s/ai-routes.json"]
    let env = QualityJudge.pinEnv(base, route: "openai", openaiModel: "gpt-6.1-sol", geminiModel: "gemini-3.8-flash")
    expect(env["LT_AI_ROUTE"] == "openai" && env["LT_AI_AUTO"] == "0" && env["LT_AI_CHAIN"] == "[\"openai\"]",
           "PB-92: one route, no automatic switch, a chain of that route only")
    expect(env["LT_LOCAL_FALLBACK"] == "0" && env["LT_GEMINI_FALLBACK"] == "0", "PB-92: no model on this Mac, no Gemini plan B")
    expect(env["LT_AI_STAGE"] == "judge" && env["LT_AI_JOB"] == "after", "PB-92: the ledger counts it as judge, the after job")
    expect(env["LT_OPENAI_MODEL"] == "gpt-6.1-sol" && env["CLAUDE_API"] == "k" && env["LT_AI_STATE"] == "/s/ai-routes.json",
           "PB-92: the saved model of After the call; keys and state kept for the child")

    // The queue: a call start sends it back once, a second stop or a normal end does not; expiry after 24 h
    let t0 = Date(timeIntervalSince1970: 1_790_000_000)
    let job = QualityJudge.Pending(file: "/c/a.app.md", ended: t0, facts: ["--minutes", "42", "--brief", "chosen"])
    let again = QualityJudge.requeue(job, status: QualityJudge.requeueExit)
    expect(again?.stops == 1, "PB-92: a call start puts the run back once")
    expect(again.flatMap { QualityJudge.requeue($0, status: QualityJudge.requeueExit) } == nil, "PB-92: never twice")
    expect(QualityJudge.requeue(job, status: 0) == nil && QualityJudge.requeue(job, status: 1) == nil, "PB-92: a finished or failed run is not requeued")
    // A project with the AI off: only the skip (no_route), but a Privacy switch turned off still wins (review round 5)
    let noAI = QualityJudge.Pending(file: "/c/b.app.md", ended: t0, facts: [], why: "no_route")
    expect(QualityJudge.jobWhy("", noAI) == "no_route" && QualityJudge.jobWhy("economy", noAI) == "no_route",
           "PB-92: a project with the AI off is skipped as no_route")
    expect(QualityJudge.jobWhy("off", noAI) == "off" && QualityJudge.jobWhy("analytics_off", noAI) == "analytics_off",
           "PB-92: the Privacy switches come first")
    expect(QualityJudge.jobWhy("", job) == "" && QualityJudge.jobWhy("economy", job) == "economy", "PB-92: other calls keep the app's reason")
    // Calls a quit app left waiting: queued again at launch with their real end (the judge expires them after 24 h)
    let left = QualityJudge.leftovers(Data(#"[{"md": "/l/a.app.md", "ended": "2026-11-25T10:40:00Z"}, {"md": "/l/b.app.md", "ended": "x"}, {"ended": "2026-11-25T10:40:00Z"}]"#.utf8))
    expect(left.count == 1 && left.first?.file == "/l/a.app.md" && left.first?.ended == ISO8601DateFormatter().date(from: "2026-11-25T10:40:00Z"),
           "PB-92: leftovers keep rows with a file and a readable end")
    expect(left.first?.facts == [] && left.first?.why == "", "PB-92: a leftover with no CQ2 facts and an AI project")
    let rows = #"[{"md": "/p/off/live/2026-11-25-x/2026-11-25-1000-x.app.md", "ended": "2026-11-25T10:40:00Z", "minutes": 42, "type": "sales", "brief": "chosen"}, {"md": "/p/offline/live/a.app.md", "ended": "2026-11-25T10:40:00Z", "minutes": true}]"#
    let two = QualityJudge.leftovers(Data(rows.utf8), aiOffRoots: ["/p/off", ""])
    expect(two.count == 2 && two[0].why == "no_route" && two[1].why == "", "PB-92: a leftover of a project with the AI off gets only the skip (prefix /p/off/live/, not /p/offline)")
    expect(two[0].facts == ["--minutes", "42", "--brief", "chosen", "--type", "sales"] && two[1].facts == [],
           "PB-92: CQ2's call facts go back to the judge; a bool is not minutes")
    expect(QualityJudge.leftovers(Data("not json".utf8)).isEmpty && QualityJudge.leftovers(Data("{}".utf8)).isEmpty,
           "PB-92: an unreadable leftover list queues nothing")
    let off2 = ISO8601DateFormatter().date(from: "2026-11-25T12:40:00+02:00")
    expect(QualityJudge.leftovers(Data(#"[{"md": "/l/c.app.md", "ended": "2026-11-25T12:40:00+02:00"}]"#.utf8)).first?.ended == off2,
           "PB-92: the judge's own time with an offset is read too")
    let args = QualityJudge.args(job, appWhy: "economy", meLabel: "Me", stateDir: "/s")
    expect(args.starts(with: ["-m", "livetips_m0.quality_judge", "--md", "/c/a.app.md"]) && args.contains("--ended")
           && Array(args.suffix(4)) == ["--minutes", "42", "--brief", "chosen"], "PB-92: the judge gets the call, its end and its facts")
    if let i = args.firstIndex(of: "--app-why") { expect(args[i + 1] == "economy", "PB-92: the app's reason goes to the judge") }
    else { expect(false, "PB-92: --app-why is passed") }
    // PB-257: the owner's Mac passes --owner (before the call facts); other Macs do not
    let own = QualityJudge.args(job, appWhy: "", meLabel: "Me", stateDir: "/s", owner: true)
    expect(own.contains("--owner") && !args.contains("--owner") && Array(own.suffix(4)) == ["--minutes", "42", "--brief", "chosen"],
           "PB-257: --owner only on the owner's Mac, the facts stay last")
    // PB-257: the night pass reads the queue at 01:05 local time, the next one after now
    var cal = Calendar(identifier: .gregorian)
    cal.timeZone = TimeZone(identifier: "Europe/Kyiv")!
    let at = { (s: String) in ISO8601DateFormatter().date(from: s)! }
    expect(QualityJudge.nextNight(after: at("2026-12-08T15:00:00+02:00"), calendar: cal) == at("2026-12-09T01:05:00+02:00"),
           "PB-257: an afternoon call waits for 01:05 the next night")
    expect(QualityJudge.nextNight(after: at("2026-12-09T00:30:00+02:00"), calendar: cal) == at("2026-12-09T01:05:00+02:00"),
           "PB-257: after midnight it is the same night")
    expect(QualityJudge.nextNight(after: at("2026-12-09T01:05:00+02:00"), calendar: cal) == at("2026-12-10T01:05:00+02:00"),
           "PB-257: at 01:05 the next pass is the next night")
    // The i18n texts exist in both languages (the Settings row)
    for lang in ["en", "uk"] {
        let path = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Resources/i18n/\(lang).json")
        let d = (try? JSONSerialization.jsonObject(with: Data(contentsOf: path))) as? [String: Any] ?? [:]
        expect((d["quality.toggle"] as? String)?.isEmpty == false && (d["quality.toggle.sub"] as? String)?.isEmpty == false,
               "PB-92: quality.toggle texts in \(lang)")
        expect(d["set.rateTipsAfterEach"] == nil, "PB-92: the developer switch text is gone (\(lang))")
    }
}
