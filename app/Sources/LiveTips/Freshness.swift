import AppKit
import LiveTipsCore
import PacenoteCallsCore

/// Pacenote 0.8 (F5, idea 03, instead of overnight preparation): is the brief still fresh? rules/freshness.json:
/// the files of the project folder (and the folders added in the call form) changed after the preparation was made.
/// Nothing runs by itself: the PM presses Refresh, which updates only what changed.
struct BriefFreshness: Equatable {
    var preparedAt: Date
    var changes: [String]            // changed files, newest first
    var stale: Bool

    /// "2 days" / "5 h" / "40 min".
    var age: String {
        let s = ShotDemo.now.timeIntervalSince(preparedAt)
        if s >= 2 * 86400 { return L("fresh.days", ["n": "\(Int(s / 86400))"]) }
        if s >= 3600 { return L("fresh.hours", ["n": "\(Int(s / 3600))"]) }
        return L("fresh.minutes", ["n": "\(max(1, Int(s / 60)))"])
    }
    /// "Brief is 2 days old · 3 changes since" (REDESIGN-SPEC 4.2).
    var line: String { L(changes.isEmpty ? "fresh.lineOld" : "fresh.line", ["age": age, "n": "\(changes.count)"]) }
    var badge: String { L("fresh.badge", ["age": age]) }
}

/// Observable background-filled cache of brief freshness checks so views never walk project folders on the main thread.
@MainActor
final class FreshnessStore: ObservableObject {
    static let shared = FreshnessStore()
    @Published private(set) var version = 0

    private var cache: [String: (checkedAt: Date, value: BriefFreshness?)] = [:]
    private var inFlight = Set<String>()

    func check(key: String, brief: String?, chosenPrep: String?, root: String?, roots: [String], callDate: Date) -> BriefFreshness? {
        if let c = cache[key] {
            if Date().timeIntervalSince(c.checkedAt) < 60 { return c.value }
        }
        guard !inFlight.contains(key) else { return cache[key]?.value }
        inFlight.insert(key)
        let prev = cache[key]?.value
        let rules = Freshness.rules

        BackgroundIO.workQueue.async {
            let resolvedBrief: String?
            if let b = brief {
                resolvedBrief = FileManager.default.fileExists(atPath: b) ? b : nil
            } else if let c = chosenPrep, let r = root {
                resolvedBrief = CallLayout.prepPath(live: (r as NSString).appendingPathComponent("live"), name: c)
            } else {
                resolvedBrief = nil
            }
            let result = resolvedBrief.flatMap { Freshness.computeOffMain(brief: $0, roots: roots, callDate: callDate, rules: rules) }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.inFlight.remove(key)
                    let changed = self.cache[key] == nil || prev != result
                    self.cache[key] = (Date(), result)
                    if changed { self.version += 1 }
                }
            }
        }
        return prev
    }

    func forget(_ key: String) {
        cache[key] = nil
        version += 1
    }
}

@MainActor
enum Freshness {
    /// PB-145 stage 2: the rules and the stale rule live in the calls package (CallBriefFreshness), unchanged.
    nonisolated static let rules: CallBriefFreshness.Rules = {
        let p = Bundle.main.resourceURL?.appendingPathComponent("engine/rules/freshness.json")
        let o = p.flatMap { try? Data(contentsOf: $0) }.flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] } ?? [:]
        return CallBriefFreshness.Rules(json: o)
    }()

    /// prepared_at from <base>.prep.json, else the brief file's creation time (an edit does not make it fresh).
    nonisolated static func preparedAt(brief: String) -> Date? {
        let base = brief.hasSuffix(".brief.md") ? String(brief.dropLast(9)) : brief
        if let d = try? Data(contentsOf: URL(fileURLWithPath: CallLayout.sidecar(base, ".prep.json"))),
           let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let s = o["prepared_at"] as? String,
           let t = CommitmentRegister.iso(s) { return t }
        let a = try? FileManager.default.attributesOfItem(atPath: brief)
        return (a?[.creationDate] as? Date) ?? (a?[.modificationDate] as? Date)
    }

    /// Checked off the main thread at most once a minute per brief (returns cached value immediately).
    static func check(brief: String, roots: [String], callDate: Date) -> BriefFreshness? {
        FreshnessStore.shared.check(key: brief, brief: brief, chosenPrep: nil, root: nil, roots: roots, callDate: callDate)
    }

    static func forget(_ brief: String) { FreshnessStore.shared.forget(brief) }

    nonisolated static func computeOffMain(brief: String, roots: [String], callDate: Date, rules: CallBriefFreshness.Rules = rules) -> BriefFreshness? {
        guard let at = preparedAt(brief: brief) else { return nil }
        let changes = CallBriefFreshness.changes(since: at, roots: roots, rules: rules)
        return BriefFreshness(preparedAt: at, changes: changes,
                              stale: CallBriefFreshness.isStale(preparedAt: at, changes: changes, callDate: callDate, rules: rules, now: ShotDemo.now))
    }

    static func compute(brief: String, roots: [String], callDate: Date) -> BriefFreshness? {
        computeOffMain(brief: brief, roots: roots, callDate: callDate, rules: rules)
    }

    /// For a planned call: its brief and the folders it reads (zero main-thread file I/O).
    static func check(_ m: StartCallModel) -> BriefFreshness? {
        let roots = (m.useProjectFolder ? [m.root ?? ""] : []) + m.folders
        if let b = m.prepBase {
            let p = CallLayout.sidecar(b, ".brief.md")
            return FreshnessStore.shared.check(key: p, brief: p, chosenPrep: nil, root: nil, roots: roots, callDate: m.callDate)
        }
        if let c = m.chosenPrep, let r = m.root {
            let key = r + "|" + c
            return FreshnessStore.shared.check(key: key, brief: nil, chosenPrep: c, root: r, roots: roots, callDate: m.callDate)
        }
        return nil
    }

    /// <base>.prep.json after a preparation or a refresh (rules/freshness.json > snapshot).
    /// PB-170 (fix round 1): `usage` is the run's meta (tokens, model); when given, the numbers-only
    /// `<base>.prep-usage.json` (CallUsageEvents.prepUsage) is written too, a refresh adding to the run it refreshed.
    nonisolated static func writeSnapshot(base: String, refreshOf: Date?, extra: [String: Any] = [:], usage: [String: Any]? = nil,
                                          keepModel: Bool = true) {
        let f = ISO8601DateFormatter(); f.timeZone = .current
        var o: [String: Any] = ["prepared_at": f.string(from: Date()), "by": "app", "refresh_of": refreshOf.map { f.string(from: $0) } ?? ""]
        for (k, v) in extra { o[k] = v }      // 0.8.5: route, cost_usd, duration_s, turns, tokens (added keys only)
        if let d = try? JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted, .sortedKeys]) {
            try? d.write(to: URL(fileURLWithPath: CallLayout.sidecar(base, ".prep.json")), options: .atomic)
        }
        if let meta = usage {
            let path = CallLayout.sidecar(base, CallUsageEvents.prepSuffix)
            let before = refreshOf == nil ? nil : FileManager.default.contents(atPath: path)
            let u = CallUsageEvents.prepUsage(meta: meta, keepModel: keepModel,
                                              previous: before.flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] })
            if let d = try? JSONSerialization.data(withJSONObject: u, options: [.sortedKeys]) {
                try? d.write(to: URL(fileURLWithPath: path), options: .atomic)
            }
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
