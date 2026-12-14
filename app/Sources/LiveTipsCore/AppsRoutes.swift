import CoreFoundation
import Foundation

/// PB-162 T12 (docs/specs/PB-162-ai-routes-v1.md 6.1, 9, 11.2): limits as data, Swift side of livetips_m0.apps_routes.
/// The routes object of GET /v1/ai/routes (also `limits` of an ask result, 5.5), built from state/ai-routes.json, state/
/// ai-accounts.json and the spend book figures, and signed with the executor's Ed25519 key. Both sides read
/// Fixtures/pb162_routes_fixtures.json and compare parsed objects. Built by allow-list: only named numbers and words are
/// read, so a key, an account's email, an error text or a ledger line never reaches the answer.
public enum AppsRoutes {
    public static let label = "pacenote/v1/ai/routes"
    public static let planRoutes = ["code", "codex"]              // 11.2: no gemini plan route
    public static let keyRoutes = ["api", "openai", "gemini"]
    public static let freeRoutes: Set<String> = ["code", "codex", "local"]   // 6.3
    public static let outWords: Set<String> = ["auth", "limit", "credit", "quota", "no_key", "missing"]
    public static let planPlatform = "macos"                      // 11.2 and section 9: the person's own Mac only
    public static let usableStates: Set<String> = ["ok", "alert"]

    // MARK: - small helpers

    /// A JSON number, never a bool (JSONSerialization gives both as NSNumber).
    static func num(_ v: Any?) -> Double? {
        guard let n = v as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return nil }
        let d = n.doubleValue
        return d.isFinite ? d : nil
    }

    /// A JSON `true` only (a 1 is not a switch that is on).
    static func isTrue(_ v: Any?) -> Bool {
        guard let n = v as? NSNumber, CFGetTypeID(n) == CFBooleanGetTypeID() else { return false }
        return n.boolValue
    }

    static func r6(_ x: Double) -> Double { (x * 1e6).rounded() / 1e6 }

    /// UTC, whole seconds, Z (the seconds are cut, never rounded up).
    public static func iso(_ t: Double) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX"); f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss'Z'"
        return f.string(from: Date(timeIntervalSince1970: t.rounded(.down)))
    }

    /// 6.1 cap.resets_at: the first instant of the next local calendar month in the executor's time zone (an IANA name;
    /// nil or an unknown name is this computer's zone), as epoch seconds.
    public static func monthEnd(_ now: Double, tz: String?) -> Double {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = tz.flatMap { TimeZone(identifier: $0) } ?? .current
        guard let m = cal.dateInterval(of: .month, for: Date(timeIntervalSince1970: now)) else { return now }
        return m.end.timeIntervalSince1970
    }

    static func known(_ routes: [String]) -> [String] {
        var out: [String] = []
        for r in routes where AIChain.defaultOrder.contains(r) && !out.contains(r) { out.append(r) }
        return out
    }

    /// The person's chain first, then every other route in the default order: all six are always listed.
    static func order(_ chain: [String]) -> [String] { known(chain + AIChain.defaultOrder) }

    // MARK: - apps_plan_accounts (11.2)

    /// 11.2, as apps_rules.plan_account_offered: the release value AND the person's switch (a JSON true), on the Mac only.
    public static func planAccountOffered(route: String, release: [String: Bool], switches: [String: Any], platform: String?) -> Bool {
        planRoutes.contains(route) && platform == planPlatform && release[route] == true && isTrue(switches[route])
    }

    /// The release values of `apps_plan_accounts` from the text of rules/apps.yaml. Fail closed: a route whose line is
    /// missing or not exactly `<route>: {release: true|false, person_default: false}` is off.
    public static func releaseValues(yaml: String) -> [String: Bool] {
        var out: [String: Bool] = ["code": false, "codex": false]
        var inBlock = false
        for raw in yaml.components(separatedBy: "\n") {
            let line = raw.components(separatedBy: "#").first ?? ""
            if line.trimmingCharacters(in: .whitespaces).isEmpty { continue }
            if !line.hasPrefix(" ") { inBlock = line.trimmingCharacters(in: .whitespaces) == "apps_plan_accounts:"; continue }
            guard inBlock else { continue }
            let compact = line.replacingOccurrences(of: " ", with: "")
            for r in planRoutes {
                if compact == "\(r):{release:true,person_default:false}" { out[r] = true }
            }
        }
        return out
    }

    // MARK: - the routes object

    /// AIAccountUsage.current, for one account entry of ai-accounts.json.
    static func account(_ v: Any?, now: Double) -> AIAccountUsage.Usage? {
        guard let d = v as? [String: Any], var u = AIAccountUsage.parseFile(["x": d])["x"] else { return nil }
        u.windows = u.windows.filter { windowNameOK($0.name) }
        return AIAccountUsage.current(u, now: now)
    }

    /// Only the window names the engine writes pass (five_hour, seven_day, <n>m): no other text of the state file leaves.
    static func windowNameOK(_ n: String) -> Bool {
        if n == "five_hour" || n == "seven_day" { return true }
        guard n.hasSuffix("m"), (2...7).contains(n.count) else { return false }
        return n.dropLast().allSatisfy { $0.isASCII && $0.isNumber }
    }

    /// The token's app_ceiling on a key route. None (no ceiling given) is a ceiling of 0, as the spend book and the call
    /// gate read it (8.2: no paid use), so a key route is never usable where the book refuses.
    static func ceiling(_ v: Any?) -> [String: Any] {
        let c = v as? [String: Any] ?? [:]
        let m = num(c["monthly_usd"]) ?? 0, s = num(c["spent_usd"]) ?? 0, r = num(c["reserved_usd"]) ?? 0
        return ["monthly_usd": m, "spent_usd": r6(s), "reserved_usd": r6(r), "left_usd": r6(max(0, m - s - r))]
    }

    static func blank(_ route: String) -> [String: Any] {
        let kind = planRoutes.contains(route) ? "plan_account" : route == "local" ? "local_model" : "api_key"
        return ["route": route, "kind": kind, "connected": true, "usable": true, "state": "ok", "reason": NSNull(),
                "retry_at": NSNull(), "windows": [Any](), "cap": NSNull(), "app_ceiling": NSNull(), "model": NSNull(),
                "rejected_status": NSNull()]
    }

    /// The routes object of 6.1 from the input of the fixtures file (see livetips_m0.apps_routes.build for the fields).
    /// State of a route, first match: not_connected (unsupported_platform: a plan route off the Mac that is not connected),
    /// not_offered (provider_terms, also every connected plan route off the Mac, as the call gate says), not_connected
    /// (no_key or missing), key_rejected (401 or 403 on a key route), out (RouteState, until a named reset has passed),
    /// out (an account at its limit), capped, alert (the cap's alert share, or an account at 95%), ok. `usable`: ok or
    /// alert, and for a key route also room left under the token's app_ceiling (none given is a ceiling of 0).
    public static func build(_ inp: [String: Any]) -> [String: Any] {
        let now = num(inp["now"]) ?? 0
        let tz = inp["tz"] as? String
        let ex = inp["executor"] as? [String: Any] ?? [:]
        let platform = ex["platform"] as? String
        let connected = Set(inp["connected"] as? [String] ?? [])
        let rstate = inp["route_state"] as? [String: Any] ?? [:]
        let accounts = inp["accounts"] as? [String: Any] ?? [:]
        let caps = inp["caps"] as? [String: Any] ?? [:]
        let spend = inp["spend"] as? [String: Any] ?? [:]
        var release: [String: Bool] = [:]
        for r in planRoutes { release[r] = isTrue((inp["release"] as? [String: Any])?[r]) }
        let switches = inp["switches"] as? [String: Any] ?? [:]
        let ceil = ceiling(inp["app_ceiling"])
        let chain = inp["chain"] as? [String] ?? []
        let asOf = iso(now)
        var resets: String?
        var routes: [[String: Any]] = []
        for name in order(chain) {
            var o = blank(name)
            defer {
                // usable for this token: a key route whose app_ceiling is used up is not, whatever its state (8.2, 6.4)
                let spentOut = ((o["app_ceiling"] as? [String: Any])?["left_usd"] as? Double).map { $0 <= 0 } ?? false
                o["usable"] = usableStates.contains(o["state"] as? String ?? "") && !spentOut
                routes.append(o)
            }
            if name == "local" { o["model"] = (inp["local_model"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? NSNull() }
            if keyRoutes.contains(name) { o["app_ceiling"] = ceil }
            if planRoutes.contains(name) && platform != planPlatform && !connected.contains(name) {
                o["connected"] = false; o["state"] = "not_connected"; o["reason"] = "unsupported_platform"; continue
            }
            if planRoutes.contains(name) && !planAccountOffered(route: name, release: release, switches: switches, platform: platform) {
                o["connected"] = connected.contains(name); o["state"] = "not_offered"; o["reason"] = "provider_terms"; continue
            }
            if !connected.contains(name) {
                o["connected"] = false; o["state"] = "not_connected"; o["reason"] = keyRoutes.contains(name) ? "no_key" : "missing"
                continue
            }
            let acc = planRoutes.contains(name) ? account(accounts[name], now: now) : nil
            if let a = acc {
                o["windows"] = a.windows.map { w -> [String: Any] in
                    ["name": w.name, "used_percent": w.usedPercent, "resets_at": w.resetsAt.map { iso($0) as Any } ?? NSNull()]
                }
            }
            var cap: [String: Any]?
            let given = AIStatus.provider(name).flatMap { caps[$0] }
            // the engine's provider_caps form {"claude": 50} is a limit too, with no alert share
            let c: [String: Any] = num(given) != nil ? ["monthly_usd": given!, "alert_percent": NSNull()] : (given as? [String: Any] ?? [:])
            if let p = AIStatus.provider(name), let monthly = num(c["monthly_usd"]), monthly > 0 {
                let s = spend[p] as? [String: Any] ?? [:]
                let spent = num(s["spent_usd"]) ?? 0, reserved = num(s["reserved_usd"]) ?? 0
                let alert: Any = num(c["alert_percent"]) != nil ? c["alert_percent"]! : NSNull()
                if resets == nil { resets = iso(monthEnd(now, tz: tz)) }
                cap = ["scope": "executor", "monthly_usd": monthly, "spent_usd": r6(spent), "reserved_usd": r6(reserved),
                       "left_usd": r6(max(0, monthly - spent - reserved)),
                       "alert_percent": alert,
                       "resets_at": resets!]
                o["cap"] = cap
            }
            let st = rstate[name] as? [String: Any] ?? [:]
            let until = num(st["until"])
            if isTrue(st["down"]) && !(until != nil && now >= until!) {
                let base = until ?? num(st["checked"]) ?? num(st["since"])
                let retry = until ?? base.map { $0 + AIOut.recheckS }
                o["retry_at"] = retry.map { iso($0) as Any } ?? NSNull()
                if keyRoutes.contains(name), let rej = num(st["rejected"]), rej == 401 || rej == 403 {
                    o["state"] = "key_rejected"; o["reason"] = "rejected"; o["rejected_status"] = Int(rej)
                } else {
                    let reason = st["reason"] as? String ?? ""
                    let word: Any = outWords.contains(reason) ? reason : NSNull()
                    o["state"] = "out"; o["reason"] = word
                }
            } else if let a = acc, a.limited || a.maxUsed >= 100 {
                let t = a.until ?? (a.maxUsed >= 100 ? a.resetOfMax : nil)
                o["state"] = "out"; o["reason"] = "limit"; o["retry_at"] = t.map { iso($0) as Any } ?? NSNull()
            } else if let c = cap, (c["left_usd"] as? Double ?? 0) <= 0 {
                o["state"] = "capped"; o["retry_at"] = c["resets_at"]!
            } else if let c = cap, let share = num(c["alert_percent"]),
                      (c["spent_usd"] as! Double) + (c["reserved_usd"] as! Double) >= (c["monthly_usd"] as! Double) * share / 100 {
                o["state"] = "alert"
            } else if let a = acc, a.maxUsed >= AIStatus.nearAccountPercent {
                o["state"] = "alert"
            }
        }
        return ["as_of": asOf,
                "executor": ["id": ex["id"] ?? NSNull(), "platform": platform.map { $0 as Any } ?? NSNull(), "online": true,
                             "busy": ex["busy"] ?? NSNull(), "last_seen_at": asOf] as [String: Any],
                "chain": known(chain), "chosen": ["ask": (inp["chosen_ask"] as? String).flatMap { AIChain.defaultOrder.contains($0) ? $0 : nil } ?? NSNull()] as [String: Any], "routes": routes]
    }

    // MARK: - the signature (6.1, 8.1)

    /// label || lp(token_id) || lp(executor_id) || lp(body): bound to the token (app_ceiling is per token) and the
    /// executor, and never valid for another purpose of the same key.
    public static func signingMessage(tokenID: String, executorID: String, body: Data) -> Data {
        Data(label.utf8) + AppsCrypto.lp(Data(tokenID.utf8)) + AppsCrypto.lp(Data(executorID.utf8)) + AppsCrypto.lp(body)
    }

    public static func bodyData(_ obj: [String: Any]) throws -> Data {
        try JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys, .withoutEscapingSlashes])
    }

    /// The signed answer: {"token_id", "executor_id", "body", "signature"}; the body travels as these exact bytes (a JSON
    /// string), so no side ever re-serializes it.
    public static func sign(_ obj: [String: Any], seed: Data, tokenID: String) throws -> [String: String] {
        guard let executorID = (obj["executor"] as? [String: Any])?["id"] as? String, !executorID.isEmpty else {
            throw AppsCrypto.OpenFailed()
        }
        let body = try bodyData(obj)
        let sig = try AppsCrypto.sign(signingMessage(tokenID: tokenID, executorID: executorID, body: body), seed: seed)
        return ["token_id": tokenID, "executor_id": executorID, "body": String(decoding: body, as: UTF8.self),
                "signature": sig.base64EncodedString()]
    }

    /// The routes object when the signature checks out for this token and executor and the body names that executor;
    /// else nil. The bytes are verified before they are parsed.
    public static func verify(_ wire: [String: Any], publicKey: Data, tokenID: String, executorID: String) -> [String: Any]? {
        guard wire["token_id"] as? String == tokenID, wire["executor_id"] as? String == executorID,
              let body = wire["body"] as? String, let s = wire["signature"] as? String, let sig = Data(base64Encoded: s) else { return nil }
        let bytes = Data(body.utf8)
        guard AppsCrypto.verify(sig, of: signingMessage(tokenID: tokenID, executorID: executorID, body: bytes), publicKey: publicKey),
              let obj = (try? JSONSerialization.jsonObject(with: bytes)) as? [String: Any],
              (obj["executor"] as? [String: Any])?["id"] as? String == executorID else { return nil }
        return obj
    }

    /// 6.2 paid_fallback_not_allowed: `retry_at` of the free routes, the earliest one, from the routes object.
    public static func freeRetryAt(_ limits: [String: Any]) -> String? {
        let routes = limits["routes"] as? [[String: Any]] ?? []
        return routes.compactMap { r -> String? in
            guard let name = r["route"] as? String, freeRoutes.contains(name) else { return nil }
            return r["retry_at"] as? String
        }.min()
    }
}
