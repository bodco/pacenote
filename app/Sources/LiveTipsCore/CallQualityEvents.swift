import Foundation

/// PB-93 (CQ4, spec docs/specs/PB-90-cq1-call-quality.md 5 and 8): the analytics events of a call's quality file
/// (`<stem>.quality.json`, written by CQ2 and the judge of CQ3). One `call_quality` per live call once its state is
/// final, and one `tip_scored` per judged tip (20 at most). Only numbers and fixed codes leave the Mac: never the
/// judge's reason text, a tip's text, its uid or its time. The `sent` section marks what went, so a call is sent once.
public enum CallQualityEvents {
    public static let suffix = ".quality.json"
    public static let maxTips = 20
    static let judgedStates: Set<String> = ["done", "partial"]
    static let finalStates: Set<String> = ["done", "partial", "failed", "expired", "not_eligible"]

    /// The quality file of a call, next to its other sidecars (the same stem as `<stem>.brief.md`).
    public static func path(transcript: String) -> String { CallLayout.sidecar(of: transcript, suffix) }

    /// What to send, in order. Empty while the state is not final (queued or running), when it was sent already, or
    /// when the file is not a quality file. `personalOn` is Help improve Pacenote and `qualityOn` Rate tips on some
    /// calls: without both, `call_quality` carries only the local numbers and no `tip_scored` goes (an organization's
    /// analytics policy covers usage events, not the judge; spec 8.3).
    public static func events(_ q: [String: Any], personalOn: Bool, qualityOn: Bool) -> [(e: String, p: [String: Any])] {
        guard int(q["format_version"]) == 1, isFinal(q), !alreadySent(q) else { return [] }
        let withJudge = personalOn && qualityOn
        var out: [(e: String, p: [String: Any])] = [("call_quality", callQuality(q, personalOn: personalOn, qualityOn: qualityOn))]
        if withJudge && judged(q) { out += tipScored(q).map { ("tip_scored", $0) } }
        return out
    }

    /// A queued event (as the queue keeps it: `e`, `p`) that only Help improve Pacenote allows: a `tip_scored`, or a
    /// `call_quality` with the judge's numbers (`judged`). An organization's analytics policy does not cover the judge
    /// (spec 8.3), so these go when the personal switch is turned off, even for an organization that keeps analytics on.
    public static func needsPersonal(_ ev: [String: Any]) -> Bool {
        switch ev["e"] as? String {
        case "tip_scored", "call_usage": return true      // PB-170: the per-role token numbers need the personal switch too
        case "call_quality": return bool((ev["p"] as? [String: Any])?["judged"]) == true
        default: return false
        }
    }

    /// The switch went off while an organization keeps analytics on (D45): a sealed event stays only when it is signed
    /// in, belongs to an organization in `on` (its own, else the default organization) and is not a judge event.
    public static func keptWhenSwitchedOff(route: String, _ ev: [String: Any], on: Set<String>, defaultOrg: String?) -> Bool {
        guard route == "events", !needsPersonal(ev) else { return false }
        let o = (ev["o"] as? String)?.lowercased() ?? defaultOrg?.lowercased()
        return o.map { on.contains($0) } ?? false
    }

    /// Final: not eligible (the decision of CQ2), or the judge ended (done, partial, failed, expired).
    public static func isFinal(_ q: [String: Any]) -> Bool {
        if let j = q["judge"] as? [String: Any], let s = j["state"] as? String { return finalStates.contains(s) }
        if let e = q["eligibility"] as? [String: Any], let ok = bool(e["eligible"]) { return !ok }
        return false
    }

    public static func alreadySent(_ q: [String: Any]) -> Bool { ((q["sent"] as? [String: Any])?["call_quality"]) != nil }

    /// The switch codes of spec 6 rules 1 and 2.
    static let switchWhys: Set<String> = ["off", "analytics_off"]

    /// The judge ran (done or partial) and no switch stopped it (spec 8.1). CQ3 marks a run a Privacy switch stopped
    /// (or one another route answered) with `judge.send` false, and a run stopped by the mark with `why` off or
    /// analytics_off (review round 8, B2): such scores never go, even when the switches are back on at send time.
    static func judged(_ q: [String: Any]) -> Bool {
        guard let j = q["judge"] as? [String: Any], let s = j["state"] as? String, judgedStates.contains(s) else { return false }
        if bool(j["send"]) == false { return false }
        return !((j["why"] as? String).map(switchWhys.contains) ?? false)
    }

    /// The `why` code. Judged: judged or partial by the state. Otherwise the judge's own `why` when it wrote one (a
    /// switch turned off while the call waited is not_eligible with why off, over CQ2's eligible `judged`), else failed,
    /// partial or expired by its state, else CQ2's skip reason. Never `judged` for a call that is not judged.
    static func why(_ q: [String: Any]) -> String? {
        let j = q["judge"] as? [String: Any]
        let s = j?["state"] as? String
        if judged(q) { return s == "partial" ? "partial" : "judged" }
        if let jw = j?["why"] as? String, !jw.isEmpty, jw != "judged" { return jw }
        if let s, ["partial", "failed", "expired"].contains(s) { return s }
        let ew = (q["eligibility"] as? [String: Any])?["why"] as? String
        return ew == "judged" ? nil : ew
    }

    /// SX3 5.6: where the project's material lived when the call ended (`local` M1, `server` M2, `server_copy` M3).
    /// The server rejects a quality event without it. A quality file from before the field (no `storage_mode`) is an M1
    /// call, the only mode that existed; a value outside the catalog is not relabelled: it is left out and the event is
    /// refused visibly, so the M1 and M2 or M3 comparison never gets a wrong `local`.
    public static let defaultStorageMode = "local"

    public static func storageMode(_ v: Any?) -> String? {
        guard let s = v as? String else { return v == nil ? defaultStorageMode : nil }
        return Analytics.valid("call_quality", "storage_mode", "storage_mode", s, scr: nil) ? s : nil
    }

    static func callQuality(_ q: [String: Any], personalOn: Bool, qualityOn: Bool) -> [String: Any] {
        let call = q["call"] as? [String: Any] ?? [:], local = q["local"] as? [String: Any] ?? [:]
        let isJudged = personalOn && qualityOn && judged(q)
        var p: [String: Any] = ["judged": isJudged]
        if let m = storageMode(call["storage_mode"]) { p["storage_mode"] = m }
        let w = why(q)
        // a call the judge scored, sent while a switch is off: no judge data, the switch that is off now as the why;
        // a stop CQ3 marked keeps its own code
        let state = (q["judge"] as? [String: Any])?["state"] as? String
        if state.map(judgedStates.contains) == true && !(personalOn && qualityOn) && !(w.map(switchWhys.contains) ?? false) {
            p["why"] = personalOn ? "off" : "analytics_off"
        } else if let w { p["why"] = w }
        if let t = call["type"] as? String { p["type"] = Analytics.callType(t) }
        if let b = call["brief"] as? String { p["brief"] = b }
        put(&p, "minutes", call["minutes"], max: 1440)
        for (k, src) in [("tips", "tips_shown"), ("late", "late"), ("retracted", "retracted"), ("rated", "rated"),
                         ("used", "used"), ("not_useful", "not_useful"), ("asks", "asks"), ("asks_open", "asks_open")] {
            put(&p, k, local[src], max: 100_000)
        }
        put(&p, "lag_p50", local["lag_p50_s"], max: 86_400)
        put(&p, "lag_p90", local["lag_p90_s"], max: 86_400)
        guard isJudged, let j = q["judge"] as? [String: Any] else { return p }
        let tips = (j["tips"] as? [[String: Any]] ?? []).filter(isScoredTip)
        put(&p, "scored", j["tips_judged"] ?? tips.count, max: 100_000)
        let s = j["summary"] as? [String: Any] ?? [:]
        if let u = num(s["useful_avg"]) { p["useful_avg"] = clamp(Int((u * 20).rounded()), 100) }
        for k in ["timely_pct", "correct_pct", "concrete_pct"] { put(&p, k, s[k], max: 100) }
        p["provider"] = Analytics.provider(route: j["route"] as? String)
        // codex names no model id the catalog takes (codex/default); a model outside the `model` type is not sent
        if let m = j["model"] as? String, Analytics.valid("call_quality", "model", "model", m, scr: nil) { p["model"] = m }
        put(&p, "judge_s", j["seconds"], max: 86_400)
        return p
    }

    static func isScoredTip(_ t: [String: Any]) -> Bool {
        ((t["kind"] as? String).map { (Analytics.catalog.enums["quality_tip_kind"] ?? []).contains($0) } ?? false) && int(t["useful"]) != nil
    }

    static func tipScored(_ q: [String: Any]) -> [[String: Any]] {
        guard let j = q["judge"] as? [String: Any] else { return [] }
        let call = q["call"] as? [String: Any] ?? [:]
        let provider = Analytics.provider(route: j["route"] as? String)
        return (j["tips"] as? [[String: Any]] ?? []).filter(isScoredTip).prefix(maxTips).map { t in
            var p: [String: Any] = ["kind": t["kind"] as? String ?? "", "provider": provider,
                                    "rated": (t["rated"] as? String) ?? "none"]
            if let ty = call["type"] as? String { p["type"] = Analytics.callType(ty) }
            if let b = call["brief"] as? String { p["brief"] = b }
            if let m = storageMode(call["storage_mode"]) { p["storage_mode"] = m }
            put(&p, "useful", t["useful"], max: 5)
            for k in ["timely", "concrete", "redundant"] { if let b = bool(t[k]) { p[k] = b } }
            if let c = t["correct"] as? String { p["correct"] = c }
            if let r = t["reason_code"] as? String { p["reason"] = r }   // the code only; `reason` (text) stays here
            put(&p, "lag", t["lag_s"], max: 86_400)
            return p
        }
    }

    // MARK: the sweep (review round 7, B1)

    /// How far back the sweep looks: calls of the last 14 days (a judge finishes or expires long before that).
    public static let sweepDays = 14

    /// The quality files of a live folder's recent calls, both layouts: `live/<date>-<slug>/.work/` and its top, and a
    /// legacy flat call in live/ itself. Only folders and files whose date is within `days` are read, so the hourly sweep
    /// stays a few directory listings. Called at launch and every hour: a quality file becomes final some time after
    /// the call ended (CQ2 writes it after the tips engine stops; the judge of CQ3 much later), so the end of the call
    /// is never the moment to send it.
    public static func recentFiles(live: String, now: Date, days: Int = sweepDays, fm: FileManager = .default) -> [String] {
        let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX"); f.dateFormat = "yyyy-MM-dd"
        let cutoff = f.string(from: now.addingTimeInterval(-Double(days) * 86_400))
        func recent(_ n: String) -> Bool {
            n.range(of: #"^\d{4}-\d{2}-\d{2}-"#, options: .regularExpression) != nil && String(n.prefix(10)) >= cutoff
        }
        var out: [String] = []
        for n in ((try? fm.contentsOfDirectory(atPath: live)) ?? []).sorted() where recent(n) {
            let p = (live as NSString).appendingPathComponent(n)
            if n.hasSuffix(suffix) { out.append(p); continue }
            var isDir: ObjCBool = false
            guard !n.contains("."), fm.fileExists(atPath: p, isDirectory: &isDir), isDir.boolValue else { continue }
            for d in [p, (p as NSString).appendingPathComponent(CallLayout.workDir)] {
                for c in ((try? fm.contentsOfDirectory(atPath: d)) ?? []).sorted() where c.hasSuffix(suffix) && recent(c) {
                    out.append((d as NSString).appendingPathComponent(c))
                }
            }
        }
        return out
    }

    /// Sends one quality file at most once. `sent` is written first, and only when the file is still the bytes that
    /// were read (CQ2 or the judge may be rewriting it): a file that changed meanwhile is left for the next sweep, and
    /// a failed write sends nothing. `mayGo` is the analytics rule for the call's organization; when it says no, the file
    /// is still closed (with no tip_scored counted), so a call made with the switch off never goes after it is turned on.
    /// Returns the events passed to `track`.
    @discardableResult
    public static func sendOnce(path: String, personalOn: Bool, qualityOn: Bool, mayGo: Bool, now: Date,
                                fm: FileManager = .default, beforeWrite: () -> Void = {},
                                track: (String, [String: Any]) -> Void) -> Int {
        guard let d = fm.contents(atPath: path),
              let q = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return 0 }
        let evs = events(q, personalOn: personalOn, qualityOn: qualityOn)
        guard !evs.isEmpty else { return 0 }
        let out = markSent(q, tipScored: mayGo ? evs.count - 1 : 0, now: now)
        guard let data = try? JSONSerialization.data(withJSONObject: out, options: [.prettyPrinted, .sortedKeys]) else { return 0 }
        beforeWrite()   // tests: a writer that gets in between
        guard fm.contents(atPath: path) == d,
              (try? data.write(to: URL(fileURLWithPath: path), options: .atomic)) != nil else { return 0 }
        guard mayGo else { return 0 }
        for x in evs { track(x.e, x.p) }
        return evs.count
    }

    /// The file with `sent` filled in (the other sections as they were).
    public static func markSent(_ q: [String: Any], tipScored: Int, now: Date) -> [String: Any] {
        var out = q
        var sent = q["sent"] as? [String: Any] ?? [:]          // PB-170: keeps sent.call_usage when it was written first
        sent["call_quality"] = ISO8601DateFormatter().string(from: now); sent["tip_scored"] = tipScored
        out["sent"] = sent
        return out
    }

    // MARK: values from JSON

    static func bool(_ v: Any?) -> Bool? { v.flatMap { Analytics.isBool($0) ? ($0 as? Bool) : nil } }
    static func num(_ v: Any?) -> Double? {
        guard let v, !Analytics.isBool(v), let n = v as? NSNumber else { return nil }
        return n.doubleValue
    }
    static func int(_ v: Any?) -> Int? { num(v).map { Int($0.rounded()) } }
    static func clamp(_ i: Int, _ hi: Int) -> Int { min(max(i, 0), hi) }
    static func put(_ p: inout [String: Any], _ k: String, _ v: Any?, max hi: Int) {
        if let i = int(v) { p[k] = clamp(i, hi) }
    }
}

/// PB-177: the one definition of "asks" of a call. Questions put to the PM from the situation rows of the tips file
/// (an "update" is a turn, not a question), distinct by their lowercased, whitespace-collapsed text. The quality file
/// (quality.py `asks`) counts them the same way over the whole tips file, and `call_ended` takes its `asks` from
/// `count(tipsFile:)` at the end of the call (not from the tips window, which may be closed), so the two events agree.
/// Before, `call_ended.asks` counted the questions the PM typed in the tips window (that count is `ask_typed`).
public struct CallAsks {
    /// The asks of a whole tips file (report.py `jl`: a line that is not a JSON object, such as a half-written last
    /// line, is skipped; no file is 0). The engine may still be writing: a tail cut inside a character spoils only that
    /// line, not the file. Reads the file: call it off the main thread.
    public static func count(tipsFile: String) -> Int {
        guard let data = FileManager.default.contents(atPath: tipsFile) else { return 0 }
        let text = String(decoding: data, as: UTF8.self)
        var c = CallAsks()
        for line in text.split(whereSeparator: \.isNewline) {
            if let d = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any] { c.add(row: d) }
        }
        return c.count
    }

    public private(set) var seen = Set<String>()
    public init() {}
    public var count: Int { seen.count }
    public mutating func add(row: [String: Any]) {
        guard row["kind"] as? String == "situation", let asks = row["asks"] as? [Any] else { return }
        for case let a as [String: Any] in asks where a["type"] as? String != "update" {
            let k = ((a["what"] as? String) ?? "").lowercased().split(whereSeparator: \.isWhitespace).joined(separator: " ")
            if !k.isEmpty { seen.insert(k) }
        }
    }
}
