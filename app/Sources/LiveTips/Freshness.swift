import AppKit
import LiveTipsCore
import PacenoteCallsCore

/// Pacenote 0.8 (F5, idea 03, instead of overnight preparation): is the brief still fresh? rules/freshness.json:
/// the files of the project folder (and the folders added in the call form) changed after the preparation was made.
/// Nothing runs by itself: the PM presses Refresh, which updates only what changed.
struct BriefFreshness {
    var preparedAt: Date
    var changes: [String]            // changed files, newest first
    var stale: Bool

    /// "2 days" / "5 h" / "40 min".
    var age: String {
        let s = Date().timeIntervalSince(preparedAt)
        if s >= 2 * 86400 { return L("fresh.days", ["n": "\(Int(s / 86400))"]) }
        if s >= 3600 { return L("fresh.hours", ["n": "\(Int(s / 3600))"]) }
        return L("fresh.minutes", ["n": "\(max(1, Int(s / 60)))"])
    }
    /// "Brief is 2 days old · 3 changes since" (REDESIGN-SPEC 4.2).
    var line: String { L(changes.isEmpty ? "fresh.lineOld" : "fresh.line", ["age": age, "n": "\(changes.count)"]) }
    var badge: String { L("fresh.badge", ["age": age]) }
}

@MainActor
enum Freshness {
    private static var cache: [String: (Date, BriefFreshness?)] = [:]

    /// PB-145 stage 2: the rules and the stale rule live in the calls package (CallBriefFreshness), unchanged.
    static let rules: CallBriefFreshness.Rules = {
        let p = Bundle.main.resourceURL?.appendingPathComponent("engine/rules/freshness.json")
        let o = p.flatMap { try? Data(contentsOf: $0) }.flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] } ?? [:]
        return CallBriefFreshness.Rules(json: o)
    }()

    /// prepared_at from <base>.prep.json, else the brief file's creation time (an edit does not make it fresh).
    static func preparedAt(brief: String) -> Date? {
        let base = brief.hasSuffix(".brief.md") ? String(brief.dropLast(9)) : brief
        if let d = try? Data(contentsOf: URL(fileURLWithPath: CallLayout.sidecar(base, ".prep.json"))),
           let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let s = o["prepared_at"] as? String,
           let t = CommitmentRegister.iso(s) { return t }
        let a = try? FileManager.default.attributesOfItem(atPath: brief)
        return (a?[.creationDate] as? Date) ?? (a?[.modificationDate] as? Date)
    }

    /// Checked at most once a minute per brief (Home redraws every 2 s).
    static func check(brief: String, roots: [String], callDate: Date) -> BriefFreshness? {
        if let c = cache[brief], Date().timeIntervalSince(c.0) < 60 { return c.1 }
        let r = compute(brief: brief, roots: roots, callDate: callDate)
        cache[brief] = (Date(), r)
        return r
    }

    static func forget(_ brief: String) { cache[brief] = nil }

    static func compute(brief: String, roots: [String], callDate: Date) -> BriefFreshness? {
        guard let at = preparedAt(brief: brief) else { return nil }
        let changes = CallBriefFreshness.changes(since: at, roots: roots, rules: rules)
        return BriefFreshness(preparedAt: at, changes: changes,
                              stale: CallBriefFreshness.isStale(preparedAt: at, changes: changes, callDate: callDate, rules: rules))
    }

    /// For a planned call: its brief and the folders it reads.
    static func check(_ m: StartCallModel) -> BriefFreshness? {
        guard let p = PrepDocWindow.path(for: m) else { return nil }
        let roots = (m.useProjectFolder ? [m.root ?? ""] : []) + m.folders
        return check(brief: p, roots: roots, callDate: m.callDate)
    }

    /// <base>.prep.json after a preparation or a refresh (rules/freshness.json > snapshot).
    nonisolated static func writeSnapshot(base: String, refreshOf: Date?, extra: [String: Any] = [:]) {
        let f = ISO8601DateFormatter(); f.timeZone = .current
        var o: [String: Any] = ["prepared_at": f.string(from: Date()), "by": "app", "refresh_of": refreshOf.map { f.string(from: $0) } ?? ""]
        for (k, v) in extra { o[k] = v }      // 0.8.5: route, cost_usd, duration_s, turns, tokens (added keys only)
        if let d = try? JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted, .sortedKeys]) {
            try? d.write(to: URL(fileURLWithPath: CallLayout.sidecar(base, ".prep.json")), options: .atomic)
        }
    }
}

extension UpNext {
    /// Refresh: an incremental update of the brief from the files changed since it was made (never by itself).
    func refresh(_ m: StartCallModel) -> String? {
        guard let p = PrepDocWindow.path(for: m), var r = m.prepRequest() else { return L("call.chooseProjectFirst") }
        if PrepRunner.shared.running { return L("prep.err.running") }
        r.refreshBase = String(p.dropLast(9))
        r.refreshOf = Freshness.preparedAt(brief: p)
        r.changed = Array((Freshness.compute(brief: p, roots: (m.useProjectFolder ? [m.root ?? ""] : []) + m.folders, callDate: m.callDate)?.changes ?? []).prefix(30))
        Freshness.forget(p)
        m.prepFailed = false
        return PrepRunner.shared.start(r)
    }
}
