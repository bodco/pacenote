import Foundation
import LiveTipsCore

/// PB-162 T16 (docs/specs/PB-162-ai-routes-v1.md 8.2, 11.2, row T16): Settings > Account > Apps as logic. Default off for
/// the switch and for each plan route switch, no Gemini switch, the explanation shown once, a key route needs a ceiling,
/// the pipe answers of the link, the 24 h list, the plan route release values, and the i18n keys in both files.
func appsSettingsPB162() {
    typealias S = AppsSettings
    let off = S.State()

    // MARK: default off
    expect(!off.enabled, "PB-162 T16: 'Let apps use my AI routes' is off by default")
    expect(!off.appsMayUseKeys, "PB-162 T16: 'Apps may use my API keys' is off by default")
    for r in ["code", "codex"] {
        expect(!off.planOn(r), "PB-162 T16: the \(r) plan route switch is off by default")
    }
    expect(S.planSwitchesAnswer(off) == ["code": false, "codex": false], "PB-162 T16: the link is told both plan routes are off, and nothing about gemini")
    expect(off.tokens.isEmpty, "PB-162 T16: no token has a setting by default")
    expect(!AppsLink.shouldRun(S.linkConditions(off, signedIn: true, awake: true, executorReady: true)),
           "PB-162 T16: signed in, awake and ready, but the switch is off: no link")
    var on = off
    on.enabled = true
    expect(AppsLink.shouldRun(S.linkConditions(on, signedIn: true, awake: true, executorReady: true)), "PB-162 T16: the switch on starts the link's conditions")

    // MARK: a missing or damaged file is everything off
    expect(S.decode(nil) == off, "PB-162 T16: no file reads as everything off")
    expect(S.decode(Data("not json".utf8)) == off, "PB-162 T16: a damaged file reads as everything off")
    expect(S.decode(Data("{}".utf8)) == off, "PB-162 T16: an empty object reads as everything off")
    expect(S.decode(Data(#"{"enabled": "yes", "planRoutes": {"code": 1}}"#.utf8)) == off, "PB-162 T16: a wrong type reads as off")
    let sneaky = S.decode(Data(#"{"enabled": true, "explanationSeen": true, "appsMayUseKeys": false, "tokens": {}, "planRoutes": {"gemini": true, "code": true, "api": true}}"#.utf8))
    expect(Set(sneaky.planRoutes.keys) == ["code", "codex"] && sneaky.planOn("code") && !sneaky.planOn("codex") && !sneaky.planOn("gemini"),
           "PB-162 T16: a file that names gemini or another route as a plan route is read without it")

    // MARK: no switch for Gemini (11.2)
    var s = off
    expect(!s.setPlanRoute("gemini", on: true) && s == off, "PB-162 T16: there is no Gemini plan route switch")
    expect(!s.setPlanRoute("api", on: true) && s == off, "PB-162 T16: a key route is not a plan route")
    expect(s.setPlanRoute("code", on: true) && s.planOn("code") && !s.planOn("codex"), "PB-162 T16: one plan route switch on does not turn on the other")
    expect(S.planSwitchesAnswer(s) == ["code": true, "codex": false], "PB-162 T16: the link sees the switch")
    expect(S.decode(S.encode(s)) == s, "PB-162 T16: the settings survive a save and a read")

    // MARK: what the screen shows for a plan route (the release value is the second layer)
    expect(S.planRouteState(s, route: "code", release: ["code": true, "codex": true]) == .on, "PB-162 T16: on")
    expect(S.planRouteState(s, route: "codex", release: ["code": true, "codex": true]) == .off, "PB-162 T16: off")
    expect(S.planRouteState(s, route: "code", release: ["code": false, "codex": true]) == .notInThisVersion, "PB-162 T16: the release value off wins over the person's switch")
    expect(S.planRouteState(s, route: "code", release: [:]) == .notInThisVersion, "PB-162 T16: no release value reads as off")
    expect(S.planRouteState(s, route: "gemini", release: ["gemini": true]) == .notInThisVersion, "PB-162 T16: gemini is never offered")
    let yaml = (try? String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("rules/apps.yaml"), encoding: .utf8)) ?? ""
    let rel = AppsRoutes.releaseValues(yaml: yaml)
    expect(!yaml.isEmpty && rel["code"] == true && rel["codex"] == true && rel["gemini"] == nil, "PB-162 T16: the release values of rules/apps.yaml reach the screen: code and codex, no gemini")

    // MARK: the explanation is shown once
    var e = off
    expect(e.shouldExplain, "PB-162 T16: the explanation comes up the first time")
    e.markExplained()
    expect(!e.shouldExplain && !S.decode(S.encode(e)).shouldExplain, "PB-162 T16: and not again, also after a restart")
    expect(!e.enabled, "PB-162 T16: reading the explanation does not turn the switch on")

    // MARK: a token's routes and ceiling (8.2)
    var t = off
    t.addToken("tok_1")
    expect(t.tokens["tok_1"] == S.TokenSetting(routes: ["local"], appCeiling: 0), "PB-162 T16: a new token may use the model on this Mac and spends no money")
    t.setToken("tok_1", routes: ["api", "local", "code", "bogus", "local"], appCeiling: 0)
    expect(t.tokens["tok_1"]?.routes == ["code", "local"], "PB-162 T16: a key route without a ceiling is dropped, unknown routes too, each route once")
    t.setToken("tok_1", routes: ["local", "api", "openai"], appCeiling: 12.346)
    expect(t.tokens["tok_1"]?.routes == ["api", "openai", "local"] && t.tokens["tok_1"]?.appCeiling == 12.35, "PB-162 T16: a key route with a ceiling stays, in the default order")
    t.setToken("tok_1", routes: ["api"], appCeiling: -5)
    expect(t.tokens["tok_1"] == S.TokenSetting(routes: [], appCeiling: 0), "PB-162 T16: a negative ceiling is 0")
    t.setToken("tok_1", routes: ["api"], appCeiling: .nan)
    expect(t.tokens["tok_1"]?.appCeiling == 0, "PB-162 T16: a ceiling that is not a number is 0")
    t.setToken("tok_1", routes: ["api", "local"], appCeiling: 5)
    t.appsMayUseKeys = true
    let ans = S.tokenAnswer(t, tokenID: "tok_1")
    expect((ans?["routes"] as? [String]) == ["api", "local"] && (ans?["app_ceiling"] as? Double) == 5 && (ans?["apps_may_use_keys"] as? Bool) == true
           && Set(ans?.keys.map { $0 } ?? []) == ["routes", "app_ceiling", "apps_may_use_keys"], "PB-162 T16: the link gets the token's routes, ceiling and the keys switch")
    expect(S.tokenAnswer(t, tokenID: "tok_gone") == nil, "PB-162 T16: a token with no setting gets no answer, so it may use no route")
    expect((S.tokenAnswer(off, tokenID: "x")) == nil, "PB-162 T16: nothing in the default state")
    t.removeToken("tok_1")
    expect(t.tokens.isEmpty && S.tokenAnswer(t, tokenID: "tok_1") == nil, "PB-162 T16: a revoked token's setting is gone")
    t.addToken("a"); t.addToken("b"); t.prune(keeping: ["b"])
    expect(Set(t.tokens.keys) == ["b"], "PB-162 T16: a setting of a token the server no longer lists is dropped")
    let tokenText = String(decoding: S.encode(t), as: UTF8.self)
    expect(!tokenText.contains("pnat1.") && !tokenText.contains("secret"), "PB-162 T16: the file holds no token string and no secret")

    // MARK: the last 24 hours of asks (from state/ai-asks.jsonl, never the text)
    let now = 1_800_000_000.0
    let lines = [
        #"{"event": "started", "ask_id": "ask_old", "token": "tok_1", "crid": "r0", "hash": "h0", "at": \#(now - 90_000)}"#,
        #"{"event": "finished", "ask_id": "ask_old", "at": \#(now - 89_990), "status": "answered", "route": "local", "attempts": [], "usage": {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0, "billed": false}, "billed": false}"#,
        #"{"event": "started", "ask_id": "ask_a", "token": "tok_1", "crid": "r1", "hash": "h1", "at": \#(now - 7200)}"#,
        #"{"event": "call", "ask_id": "ask_a", "route": "api", "kind": "key", "paid": true, "at": \#(now - 7199)}"#,
        #"{"event": "finished", "ask_id": "ask_a", "at": \#(now - 7190), "status": "answered", "route": "api", "attempts": [{"route": "code", "result": "out"}, {"route": "api", "result": "answered"}], "usage": {"input_tokens": 120, "output_tokens": 40, "cost_usd": 0.0123, "billed": true}, "billed": true}"#,
        #"{"event": "started", "ask_id": "ask_b", "token": "tok_2", "crid": "r2", "hash": "h2", "at": \#(now - 60)}"#,
        #"{"event": "call", "ask_id": "ask_b", "route": "code", "kind": "plan", "paid": false, "at": \#(now - 59)}"#,
        #"{"event": "started", "ask_id": "ask_c", "token": "tok_2", "crid": "r3", "hash": "h3", "at": \#(now - 600)}"#,
        #"{"event": "finished", "ask_id": "ask_c", "at": \#(now - 590), "status": "monthly_cap_reached", "route": null, "attempts": [], "usage": null, "billed": false}"#,
        #"{"event": "started", "ask_id": "ask_half", "token": "tok_2", "cri"#,
    ]
    let rows = S.askRows(jsonl: lines.joined(separator: "\n"), now: now)
    expect(rows.map { $0.askID } == ["ask_b", "ask_c", "ask_a"], "PB-162 T16: the asks of the last 24 hours, newest first, the old one and the half line left out: \(rows.map { $0.askID })")
    if rows.count == 3 {
        expect(rows[2].tokenID == "tok_1" && rows[2].route == "api" && rows[2].status == "answered" && rows[2].inputTokens == 120
               && rows[2].outputTokens == 40 && rows[2].costUSD == 0.0123 && rows[2].billed && rows[2].switched, "PB-162 T16: an answered paid ask shows token, route, tokens, cost")
        expect(rows[0].status == "unfinished" && rows[0].route == "code" && rows[0].costUSD == nil && !rows[0].billed && !rows[0].switched, "PB-162 T16: an ask with no result line shows its last route")
        expect(rows[1].status == "monthly_cap_reached" && rows[1].route == nil && rows[1].inputTokens == nil, "PB-162 T16: a problem shows its type, no route")
    }
    expect(S.askRows(jsonl: "", now: now).isEmpty && S.askRows(jsonl: "garbage\n{\"x\":1}", now: now).isEmpty, "PB-162 T16: an empty or unreadable record is an empty list")
    let mirror = Mirror(reflecting: rows[0])
    expect(Set(mirror.children.compactMap { $0.label }) == ["askID", "tokenID", "at", "route", "status", "inputTokens", "outputTokens", "costUSD", "billed", "switched"],
           "PB-162 T16: a row has no client request id, no hash and no text")

    // MARK: opening the screen never makes the executor's keys
    final class Item: AppsItemIO {
        var data: Data?
        var writes = 0
        func read() -> Data? { data }
        func write(_ d: Data) -> Bool { data = d; writes += 1; return true }
    }
    let item = Item()
    let vault = AppsKeyVault(io: item, makeID: { "ex_emily" })
    expect(vault.existingExecutorID() == nil && item.writes == 0 && item.data == nil, "PB-162 T16: looking for the executor writes nothing and makes nothing")
    expect(vault.identity()?.executorID == "ex_emily" && vault.existingExecutorID() == "ex_emily", "PB-162 T16: once a token made the executor, the screen finds its id")

    // MARK: i18n: every apps.* key the screen can show is in en and uk
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func catalog(_ lang: String) -> [String: String] {
        let d = (try? Data(contentsOf: app.appendingPathComponent("Resources/i18n/\(lang).json"))) ?? Data()
        return ((try? JSONSerialization.jsonObject(with: d)) as? [String: String]) ?? [:]
    }
    let en = catalog("en"), uk = catalog("uk")
    expect(!en.isEmpty && !uk.isEmpty, "PB-162 T16: the en and uk catalogs load")
    let enKeys = Set(en.keys.filter { $0.hasPrefix("apps.") }), ukKeys = Set(uk.keys.filter { $0.hasPrefix("apps.") })
    expect(enKeys == ukKeys, "PB-162 T16: en and uk have the same apps.* keys: \(enKeys.symmetricDifference(ukKeys).sorted())")
    for k in enKeys.union(ukKeys).sorted() {
        let a = en[k] ?? "", b = uk[k] ?? ""
        expect(!a.isEmpty && !b.isEmpty, "PB-162 T16: \(k) has a text in en and uk")
        expect(!a.contains("\u{2014}") && !b.contains("\u{2014}"), "PB-162 T16: \(k) has no long dash")
        let ph = try! NSRegularExpression(pattern: "\\{[a-zA-Z]+\\}")
        func holes(_ t: String) -> Set<String> { Set(ph.matches(in: t, range: NSRange(t.startIndex..., in: t)).compactMap { Range($0.range, in: t).map { String(t[$0]) } }) }
        expect(holes(a) == holes(b), "PB-162 T16: \(k) has the same {placeholders} in en and uk")
    }
    // the keys the screen builds from a prefix
    var built = S.allRoutes.map { "apps.route.\($0)" }
    built += ["answered", "out", "error", "refused", "unfinished", "other"].map { "apps.asks.status.\($0)" }
    built += S.planRoutes.map { "apps.plan.\($0)" } + ["apps.cap.scope.executor"]
    for k in built { expect(en[k] != nil && uk[k] != nil, "PB-162 T16: \(k) is in en and uk") }
    // the 11.2 text and the one-time explanation are there and say the rule
    expect((en["apps.plan.text"] ?? "").contains("never reads that sign-in") && (en["apps.explain.body"] ?? "").contains("never reads or forwards"),
           "PB-162 T16: the plan route text and the explanation say Pacenote never reads the sign-in")
    expect(en["apps.plan.gemini"] != nil && en["apps.plan.gemini"] != uk["apps.plan.gemini"], "PB-162 T16: the Gemini line is translated")

    // every literal apps.* key in the app's sources resolves
    let keyRx = try! NSRegularExpression(pattern: "\"(apps\\.[A-Za-z0-9_.]*[A-Za-z0-9_])\"")
    var used = Set<String>()
    if let walk = FileManager.default.enumerator(at: app.appendingPathComponent("Sources"), includingPropertiesForKeys: nil) {
        for case let url as URL in walk where url.pathExtension == "swift" && !url.path.contains("CoreChecks") {
            let text = (try? String(contentsOf: url, encoding: .utf8)) ?? ""
            for m in keyRx.matches(in: text, range: NSRange(text.startIndex..., in: text)) {
                if let r = Range(m.range(at: 1), in: text) { used.insert(String(text[r])) }
            }
        }
    }
    for k in used.sorted() { expect(en[k] != nil && uk[k] != nil, "PB-162 T16: the key \(k) used in the sources is in en and uk") }
    expect(used.contains("apps.explain.body") && used.contains("apps.plan.text") && used.contains("apps.switch"), "PB-162 T16: the screen uses the explanation, the plan route text and the switch")
}
