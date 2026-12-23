import Foundation

/// PB-170 (owner 04.12, PB-126 decision 6): the per-role token numbers of one call as the analytics event `call_usage`,
/// so the cost per call hour is measured before any public price. Sent by the sweep of `CallQualityEvents` once the
/// call's quality file is final (the after-call jobs are over), because the wrap-up requests do not exist yet when
/// `call_ended` goes. Only numbers and one model id per role leave the Mac: the rows are read through a whitelist of
/// numeric keys and the model, so the text fields of the engine's log (text_head, tail, text, q) can never be copied.
/// Sources: the call's `<stem>.prep-usage.json` (the preparation it used), the engine's `<stem>.llm.jsonl` (live roles)
/// and the local spend ledger rows tagged with the call (wrap-up).
public enum CallUsageEvents {
    /// The event's role prefixes, in the catalog's order.
    public static let roles = ["prep", "classify", "tips", "picture", "hedge", "wrapup"]

    // MARK: the preparation (fix round 1, B1)

    /// The numbers of the preparation a call used: written next to the brief or sheet when a preparation succeeds
    /// (Freshness.writeSnapshot), copied to the call's name with the brief when the call adopts it (the chosen, the late
    /// and the automatic pick). Numbers and a model id only, so a copy never carries a title or a file name.
    public static let prepSuffix = ".prep-usage.json"

    /// The sidecar of one successful preparation run: `runs` 1, its tokens (`meta["tokens"]`: input, output, cache_read,
    /// cache_write; a key a route does not report counts 0) and the model, lowercased as prepare_run sends it. A local
    /// model's name is the PM's own and is never kept (`keepModel` false). A refresh (`previous` = the base's sidecar)
    /// adds its numbers and one run to the preparation it refreshed; the model becomes the refresh's.
    public static func prepUsage(meta: [String: Any], keepModel: Bool, previous: [String: Any]?) -> [String: Any] {
        let t = meta["tokens"] as? [String: Any] ?? [:]
        let p = previous ?? [:]
        var o: [String: Any] = ["runs": min(nat(p["runs"]) + 1, 100_000)]
        for k in ["input", "output", "cache_read", "cache_write"] { o[k] = nat(p[k]) + nat(t[k]) }
        let model = keepModel ? (meta["model"] as? String)?.lowercased() : nil
        if let m = model, Analytics.valid("call_usage", "prep_model", "model", m, scr: nil) { o["model"] = m }
        else if keepModel, let m = p["model"] as? String { o["model"] = m }
        return o
    }

    struct Sum { var req = 0, input = 0, output = 0, cacheRead = 0, cacheWrite = 0; var models: [String: Int] = [:] }

    /// The role of an engine log row, or nil: a row of another kind (a typed question's `tip_prep`, deep lookups, the
    /// call agent, skipped rows) is not one of the live roles.
    static func liveRole(_ role: String?) -> String? {
        switch role {
        case "classify": return "classify"
        case "tip": return "tips"
        case "situation": return "picture"
        case "hedge_extra": return "hedge"
        default: return nil
        }
    }

    /// A wrap-up ledger row: tagged with this call and an after-call stage (`after_notes`, `after_notion`, ...). The
    /// quality judge (`judge`) has its own call_quality numbers and is not a wrap-up role.
    static func isWrapup(_ row: [String: Any], tag: String) -> Bool {
        guard (row["call"] as? String) == tag, let job = row["job"] as? String else { return false }
        return job.hasPrefix("after")
    }

    static func nat(_ v: Any?) -> Int {
        guard let v, !Analytics.isBool(v), let n = v as? NSNumber else { return 0 }
        return max(0, Int(n.doubleValue.rounded()))
    }

    static func add(_ s: inout Sum, input: Int, output: Int, cr: Int, cw: Int, model: Any?) {
        s.req += 1; s.input += input; s.output += output; s.cacheRead += cr; s.cacheWrite += cw
        if let m = model as? String, Analytics.valid("call_usage", "classify_model", "model", m, scr: nil) { s.models[m, default: 0] += 1 }
    }

    /// The `call_usage` parameters from the preparation's sidecar, the engine's log rows and the ledger rows (any other
    /// row or key is ignored). A role with no request is left out; a model is the one the role used most (ties: the
    /// first by name). Nothing but integers and model ids is ever put in. For `prep`, `req` is the number of preparation
    /// runs (a refresh adds one), not of model requests: not every route reports those.
    public static func params(prep: [String: Any]? = nil, llm: [[String: Any]], ledger: [[String: Any]], tag: String,
                              minutes: Int?) -> [String: Any] {
        var sums: [String: Sum] = [:]
        if let r = prep, nat(r["runs"]) > 0 {
            var s = Sum()
            add(&s, input: nat(r["input"]), output: nat(r["output"]), cr: nat(r["cache_read"]), cw: nat(r["cache_write"]), model: r["model"])
            s.req = nat(r["runs"])
            sums["prep"] = s
        }
        for r in llm {
            guard let role = liveRole(r["role"] as? String) else { continue }
            add(&sums[role, default: Sum()], input: nat(r["input"]), output: nat(r["output"]), cr: nat(r["cache_read"]),
                cw: nat(r["cache_write_5m"]) + nat(r["cache_write_1h"]), model: r["model"])
        }
        for r in ledger where isWrapup(r, tag: tag) {
            add(&sums["wrapup", default: Sum()], input: nat(r["input"]), output: nat(r["output"]), cr: nat(r["cache_read"]),
                cw: nat(r["cache_write"]), model: r["model"])
        }
        var p: [String: Any] = [:]
        if let m = minutes { p["minutes"] = min(max(m, 0), 1440) }
        for role in roles {
            guard let s = sums[role], s.req > 0 else { continue }
            p[role + "_req"] = min(s.req, 100_000)
            p[role + "_in"] = s.input; p[role + "_out"] = s.output; p[role + "_cr"] = s.cacheRead; p[role + "_cw"] = s.cacheWrite
            if let m = s.models.sorted(by: { $0.value != $1.value ? $0.value > $1.value : $0.key < $1.key }).first?.key { p[role + "_model"] = m }
        }
        return p
    }

    /// True when the parameters hold at least one role (a call with no model request at all sends nothing).
    public static func hasRoles(_ p: [String: Any]) -> Bool { roles.contains { p[$0 + "_req"] != nil } }

    /// The Help improve Pacenote gate: only the personal switch allows `call_usage` (an organization's analytics policy
    /// does not cover it), like the judge's scores. `mayGo` is the analytics rule for the call's organization.
    public static func allowed(personalOn: Bool, mayGo: Bool) -> Bool { personalOn && mayGo }

    // MARK: files

    public static func llmPath(quality: String) -> String {
        let dir = (quality as NSString).deletingLastPathComponent
        return (dir as NSString).appendingPathComponent(stem(quality: quality) + ".llm.jsonl")
    }

    /// The call's copy of the preparation numbers (`prepSuffix`), next to its quality file (both are service files).
    public static func prepPath(quality: String) -> String {
        let dir = (quality as NSString).deletingLastPathComponent
        return (dir as NSString).appendingPathComponent(stem(quality: quality) + prepSuffix)
    }

    /// One JSON object file, or nil.
    public static func object(_ path: String, fm: FileManager = .default) -> [String: Any]? {
        guard let d = fm.contents(atPath: path) else { return nil }
        return (try? JSONSerialization.jsonObject(with: d)) as? [String: Any]
    }

    public static func rows(_ path: String, fm: FileManager = .default) -> [[String: Any]] {
        // PB-341: the spend ledger rotates by month; a call over the month end has rows in last month's archive too
        if (path as NSString).lastPathComponent == AIUsageLedger.currentName {
            let since = AIUsageLedger.shift(AIUsageLedger.monthNow(), by: -1)
            return AIUsageLedger.files(of: path, since: since).flatMap { fileRows($0, fm: fm) }
        }
        return fileRows(path, fm: fm)
    }

    private static func fileRows(_ path: String, fm: FileManager) -> [[String: Any]] {
        guard let d = fm.contents(atPath: path), let t = String(data: d, encoding: .utf8) else { return [] }
        return t.split(separator: "\n").compactMap { (try? JSONSerialization.jsonObject(with: Data($0.utf8))) as? [String: Any] }
    }

    public static func alreadySent(_ q: [String: Any]) -> Bool { ((q["sent"] as? [String: Any])?["call_usage"]) != nil }

    /// How long after the call's end the numbers wait. The quality file can turn final seconds after the call (CQ2 marks a
    /// call that is not eligible at once), but the notes and Notion jobs run for minutes after it, so a send before
    /// they are over would count the wrap-up short for good. The judge itself starts after them.
    public static let settleSeconds: TimeInterval = 30 * 60

    /// True once the call ended long enough ago (`call.ended` of the quality file; a file with no time is not held).
    static func settled(_ q: [String: Any], now: Date) -> Bool {
        guard let t = (q["call"] as? [String: Any])?["ended"] as? String, let d = ISO8601DateFormatter().date(from: t) else { return true }
        return now.timeIntervalSince(d) >= settleSeconds
    }

    /// The stem the engine's sidecars and the call tag use: the quality file's name without `.quality.json`, and without
    /// `.named` (the tag of `CallTag.of` drops `.named.md` too).
    public static func stem(quality path: String) -> String {
        var s = String((path as NSString).lastPathComponent.dropLast(CallQualityEvents.suffix.count))
        if s.hasSuffix(".named") { s = String(s.dropLast(".named".count)) }
        return s
    }

    /// Sends `call_usage` of one final quality file at most once (`sent.call_usage`, written first and only while the file
    /// is still the bytes that were read, as `CallQualityEvents.sendOnce`). The file is closed even when the gate says
    /// no, so a call made with the switch off never goes after it is turned on. Returns true when `track` was called.
    @discardableResult
    public static func sendOnce(path: String, ledger: () -> [[String: Any]], personalOn: Bool, mayGo: Bool, now: Date,
                                fm: FileManager = .default, track: (String, [String: Any]) -> Void) -> Bool {
        guard let d = fm.contents(atPath: path),
              let q = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
              CallQualityEvents.int(q["format_version"]) == 1, CallQualityEvents.isFinal(q), !alreadySent(q), settled(q, now: now) else { return false }
        let go = allowed(personalOn: personalOn, mayGo: mayGo)
        var p: [String: Any] = [:]
        if go {
            let minutes = CallQualityEvents.int((q["call"] as? [String: Any])?["minutes"])
            p = params(prep: object(prepPath(quality: path), fm: fm), llm: rows(llmPath(quality: path), fm: fm), ledger: ledger(),
                       tag: CallTag.of(stem: stem(quality: path)), minutes: minutes)
        }
        var out = q
        var sent = q["sent"] as? [String: Any] ?? [:]
        sent["call_usage"] = ISO8601DateFormatter().string(from: now)
        out["sent"] = sent
        guard let data = try? JSONSerialization.data(withJSONObject: out, options: [.prettyPrinted, .sortedKeys]),
              fm.contents(atPath: path) == d, (try? data.write(to: URL(fileURLWithPath: path), options: .atomic)) != nil else { return false }
        guard go, hasRoles(p) else { return false }
        track("call_usage", p)
        return true
    }
}
