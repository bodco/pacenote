import Foundation
import LiveTipsCore

/// PB-162 T12: limits as data. The routes object of GET /v1/ai/routes built from the shared fixtures
/// (Fixtures/pb162_routes_fixtures.json, the same file spikes/m0/tests/test_apps_routes_pb162.py reads), its signature
/// over the exact body bytes, and the fail-closed reader of the apps_plan_accounts release values in rules/apps.yaml.
func appsRoutesPB162() {
    typealias AR = AppsRoutes
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let raw = try? Data(contentsOf: repo.appendingPathComponent("Fixtures/pb162_routes_fixtures.json")),
          let fix = (try? JSONSerialization.jsonObject(with: raw)) as? [String: Any] else {
        expect(false, "PB-162 T12: the routes fixtures read"); return
    }
    let cases = fix["cases"] as? [[String: Any]] ?? []
    expect(cases.count >= 9, "PB-162 T12: the routes fixture cases")
    let canaries = fix["canaries"] as? [String] ?? []
    var byName: [String: [String: Any]] = [:]
    for c in cases {
        let name = c["name"] as? String ?? "?"
        byName[name] = c
        let out = AR.build(c["input"] as? [String: Any] ?? [:])
        expect(NSDictionary(dictionary: out).isEqual(to: c["expected"] as? [String: Any] ?? ["": 0]),
               "PB-162 T12: routes object matches the fixture (\(name))")
        let text = (try? AR.bodyData(out)).map { String(decoding: $0, as: UTF8.self) } ?? ""
        expect(!text.isEmpty && canaries.allSatisfy { !text.contains($0) }, "PB-162 T12: no key, email or error text leaves (\(name))")
        for r in out["routes"] as? [[String: Any]] ?? [] {
            let ceilingSpent = ((r["app_ceiling"] as? [String: Any])?["left_usd"] as? Double).map { $0 <= 0 } ?? false
            expect((r["usable"] as? Bool) == (["ok", "alert"].contains(r["state"] as? String ?? "") && !ceilingSpent),
                   "PB-162 T12: usable when ok or alert with room under the token's ceiling (\(name))")
        }
    }
    // the engine's provider_caps form {"claude": 50} is a limit, never shown as no limit
    if var inp = byName["month_end_local_month_is_ahead_of_utc"]?["input"] as? [String: Any] {
        inp["caps"] = ["claude": 20]
        inp["spend"] = ["claude": ["spent_usd": 20.0, "reserved_usd": 0.0]]
        let api = (AR.build(inp)["routes"] as? [[String: Any]])?.first ?? [:]
        expect(api["state"] as? String == "capped" && (api["cap"] as? [String: Any])?["alert_percent"] is NSNull,
               "PB-162 T12: a bare number cap is a limit")
    } else { expect(false, "PB-162 T12: the month end case reads") }
    // no app_ceiling given is a ceiling of 0 (8.2): a key route is never usable where the spend book refuses
    if var inp = byName["month_end_local_month_is_ahead_of_utc"]?["input"] as? [String: Any] {
        inp["app_ceiling"] = NSNull()
        let routes = AR.build(inp)["routes"] as? [[String: Any]] ?? []
        let api = routes.first { $0["route"] as? String == "api" } ?? [:]
        let zero: [String: Any] = ["monthly_usd": 0.0, "spent_usd": 0.0, "reserved_usd": 0.0, "left_usd": 0.0]
        expect(api["state"] as? String == "ok" && api["usable"] as? Bool == false
               && NSDictionary(dictionary: api["app_ceiling"] as? [String: Any] ?? [:]).isEqual(to: zero),
               "PB-162 T12: no app_ceiling is 0, the key route is not usable")
        inp["app_ceiling"] = ["monthly_usd": 5.0, "spent_usd": 1.0, "reserved_usd": 0.0]
        let api2 = (AR.build(inp)["routes"] as? [[String: Any]] ?? []).first { $0["route"] as? String == "api" } ?? [:]
        expect(api2["usable"] as? Bool == true, "PB-162 T12: room under the app_ceiling keeps the key route usable")
        inp["chosen_ask"] = "canary-sk-ant-never"
        expect((AR.build(inp)["chosen"] as? [String: Any])?["ask"] is NSNull, "PB-162 T12: chosen_ask is a route name or null")
    } else { expect(false, "PB-162 T12: the month end case reads for app_ceiling") }
    // the month end in the executor's zone, the offset of the month end (not of now)
    expect(AR.iso(AR.monthEnd(1796292930, tz: "Europe/Kyiv")) == "2026-12-31T22:00:00Z", "PB-162 T12: month end Kyiv")
    expect(AR.iso(AR.monthEnd(1804680000, tz: "America/New_York")) == "2027-04-01T04:00:00Z", "PB-162 T12: month end after DST")
    expect(AR.iso(AR.monthEnd(1798756200, tz: "Europe/Kyiv")) == "2027-01-31T22:00:00Z", "PB-162 T12: local January already")

    // the signature: Python's (fixture) verifies here; a changed byte, another token or executor, or another key fails
    if let s = fix["signing"] as? [String: Any], let body = s["body"] as? String, let sig = s["signature"] as? String,
       let tok = s["token_id"] as? String, let exe = s["executor_id"] as? String,
       let seed = Data(hexString: s["seed_hex"] as? String ?? ""), let pub = Data(hexString: s["public_hex"] as? String ?? "") {
        let wire: [String: Any] = ["token_id": tok, "executor_id": exe, "body": body, "signature": sig]
        expect((try? AppsCrypto.signingPublicKey(seed: seed)) == pub, "PB-162 T12: the fixture key pair")
        let parsed = AR.verify(wire, publicKey: pub, tokenID: tok, executorID: exe)
        expect(parsed.map { NSDictionary(dictionary: $0).isEqual(to: (try? JSONSerialization.jsonObject(with: Data(body.utf8))) as? [String: Any] ?? [:]) } == true,
               "PB-162 T12: the Python-made signature verifies in Swift")
        var changed = wire; changed["body"] = body.replacingOccurrences(of: "8.4", with: "9.4")
        expect(AR.verify(changed, publicKey: pub, tokenID: tok, executorID: exe) == nil, "PB-162 T12: a changed body fails")
        var other = wire; other["token_id"] = "tok_02"
        expect(AR.verify(other, publicKey: pub, tokenID: "tok_02", executorID: exe) == nil, "PB-162 T12: another token fails")
        other = wire; other["executor_id"] = "ex_02"
        expect(AR.verify(other, publicKey: pub, tokenID: tok, executorID: "ex_02") == nil, "PB-162 T12: another executor fails")
        let otherKey = (try? AppsCrypto.signingPublicKey(seed: Data(count: 32))) ?? Data()
        expect(AR.verify(wire, publicKey: otherKey, tokenID: tok, executorID: exe) == nil, "PB-162 T12: another key fails")
        // Swift signs a built object; it verifies (Python checks the same message rule on the fixture above)
        if let c = byName["outs_retry_at_rejected_and_past_until"], let mine = try? AR.sign(AR.build(c["input"] as? [String: Any] ?? [:]), seed: seed, tokenID: tok) {
            expect(AR.verify(mine, publicKey: pub, tokenID: tok, executorID: "ex_01") != nil, "PB-162 T12: a Swift signature verifies")
        } else { expect(false, "PB-162 T12: Swift signs a routes object") }
    } else { expect(false, "PB-162 T12: the signing vector reads") }

    // 6.2: retry_at of the free routes for paid_fallback_not_allowed
    let outs = (byName["outs_retry_at_rejected_and_past_until"]?["expected"] as? [String: Any]) ?? [:]
    expect(AR.freeRetryAt(outs) == "2026-12-03T10:20:00Z" && AR.freeRetryAt([:]) == nil, "PB-162 T12: free routes retry_at")

    // 11.2: the release values from rules/apps.yaml, fail closed; the person's switch must be a JSON true
    let yaml = (try? String(contentsOf: repo.appendingPathComponent("rules/apps.yaml"), encoding: .utf8)) ?? ""
    expect(AR.releaseValues(yaml: yaml) == ["code": true, "codex": true], "PB-162 T12: release values read from rules/apps.yaml")
    let off = yaml.replacingOccurrences(of: "code: {release: true", with: "code: {release: false")
    expect(AR.releaseValues(yaml: off) == ["code": false, "codex": true], "PB-162 T12: a release set off reads off")
    expect(AR.releaseValues(yaml: "apps_plan_accounts:\n  code: {release: yes}\n") == ["code": false, "codex": false],
           "PB-162 T12: an unreadable value is off")
    expect(!AR.planAccountOffered(route: "code", release: ["code": true], switches: ["code": NSNumber(value: 1)], platform: "macos")
           && AR.planAccountOffered(route: "code", release: ["code": true], switches: ["code": true], platform: "macos")
           && !AR.planAccountOffered(route: "code", release: ["code": true], switches: ["code": true], platform: "windows")
           && !AR.planAccountOffered(route: "gemini", release: ["gemini": true], switches: ["gemini": true], platform: "macos"),
           "PB-162 T12: plan route offered only with both layers on, on the Mac, never for gemini")
}

private extension Data {
    init?(hexString: String) {
        guard hexString.count % 2 == 0 else { return nil }
        var d = Data(capacity: hexString.count / 2)
        var i = hexString.startIndex
        while i < hexString.endIndex {
            let j = hexString.index(i, offsetBy: 2)
            guard let b = UInt8(hexString[i..<j], radix: 16) else { return nil }
            d.append(b); i = j
        }
        self = d
    }
}
