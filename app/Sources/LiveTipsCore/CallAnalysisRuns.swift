import Foundation

/// PB-15 A4 (spec docs/specs/PB-15-call-analysis-presets.md, 3 item 4, 5.2, 6.2, 7.3, 7.4): the runs file
/// `<stem>.analysis.json` next to the call (in its .work/), up to 5 runs, latest first. A run (automatic or a
/// re-analysis) is always added in front, never written over an older one; past the cap the oldest is dropped, except
/// the latest shareable run, which only a newer shareable run can replace.
/// Checked by CoreChecks callAnalysisRerunPB15.
///
/// "For me only" and "shareable" are not stored: both follow from `preset_source` alone (Decision 2 (b)). A run with a
/// preset that is not a team preset of the call is `person_choice`, so "For me only" and never shareable; a team-preset
/// run is always shareable and has no way to be hidden (a flag in the file is ignored). A missing or unknown source is
/// neither (fails closed).
///
/// The file lives with the call: it is a file of the call by key (`CallReassign.belongs`), so it moves with the call and
/// goes with its folder; it is written readable by the person only (0600).
///
/// File: {"version": 1, "runs": [{id, at, preset, preset_source, route, model, result}]}, where `result` is the A3
/// `CallAnalysis.Run.json` as validated (criteria, summary, went_well, next_time, state, score).
public enum CallAnalysisRuns {
    public static let suffix = ".analysis.json"
    public static let maxRuns = 5
    public static let version = 1

    public static func path(transcript: String) -> String { CallLayout.sidecar(of: transcript, suffix) }

    /// `preset_source` (7.4): the six resolution sources plus the two of a re-analysis.
    public enum Source: String, CaseIterable, Sendable {
        case project, team
        case orgDefaultNoTeam = "org_default_no_team", orgDefaultManyTeams = "org_default_many_teams"
        case personal
        case regularFallback = "regular_fallback"
        case teamChoice = "team_choice", personChoice = "person_choice"

        /// The run's preset is a team preset of the call, so it is the one the lead may see (5.2, 7.4). `personal`
        /// (no organization) and `regular_fallback` (no answer from the server yet) are not: fails closed.
        public var isTeamPreset: Bool {
            switch self {
            case .project, .team, .orgDefaultNoTeam, .orgDefaultManyTeams, .teamChoice: return true
            case .personal, .regularFallback, .personChoice: return false
            }
        }
    }

    /// The call's resolved preset and its source (A5: rules 1, 5 and 6 on the Mac, the server's answer for 2 to 4).
    public struct Resolved: Equatable, Sendable {
        public var preset: String, source: Source
        public init(preset: String, source: Source) { self.preset = preset; self.source = source }
    }

    /// The source of a run with `preset`: the call's own preset keeps the resolved source; a preset of one of the
    /// person's teams (`teamPresets`, from the `/v1/me` block) is `team_choice`; any other is `person_choice`. A team
    /// preset is never `person_choice`, so a team-preset run cannot be made "For me only".
    public static func source(preset: String, resolved: Resolved, teamPresets: [String]) -> Source {
        if preset == resolved.preset && resolved.source != .personChoice { return resolved.source }
        if teamPresets.contains(preset) { return .teamChoice }
        return .personChoice
    }

    /// One stored run.
    /// Read only: the source is set once, by rule, and a stored run cannot be relabelled.
    public struct Stored: Equatable, @unchecked Sendable {
        public let id: String
        public let at: Date
        public let preset: String
        /// As in the file; `source` is nil when it is not one of the known values.
        public let presetSource: String
        public let route: String, model: String
        /// The validated A3 result (`CallAnalysis.Run.json`).
        public let result: [String: Any]

        public var source: Source? { Source(rawValue: presetSource) }
        /// The lead may get this run (A14 still applies the policy, privacy and the qualifying-call checks).
        public var shareable: Bool { source?.isTeamPreset ?? false }
        /// Labelled "For me only" on the call page and never synced.
        public var forMeOnly: Bool { source == .personChoice }

        /// A new run of `preset` for a call whose preset resolved to `resolved`, with the person's team presets
        /// `teamPresets`. The source comes from `CallAnalysisRuns.source`, never from the caller, so a team-preset run
        /// cannot be stored as "For me only" and another preset cannot be stored as shareable.
        public init(preset: String, resolved: Resolved, teamPresets: [String], route: String, model: String, result: CallAnalysis.Run,
                    id: String = UUID().uuidString.lowercased(), at: Date = Date()) {
            // whole seconds, as the file keeps them, so a run reads back equal to the one written
            self.id = id; self.at = Date(timeIntervalSince1970: at.timeIntervalSince1970.rounded(.down))
            self.preset = preset
            self.presetSource = CallAnalysisRuns.source(preset: preset, resolved: resolved, teamPresets: teamPresets).rawValue
            self.route = route; self.model = model; self.result = result.json
        }

        init?(json o: [String: Any]) {
            guard let id = o["id"] as? String, !id.isEmpty, let ts = o["at"] as? String, let at = CallAnalysisRuns.date(ts),
                  let preset = o["preset"] as? String, let result = o["result"] as? [String: Any] else { return nil }
            self.id = id; self.at = at; self.preset = preset
            self.presetSource = (o["preset_source"] as? String) ?? ""
            self.route = (o["route"] as? String) ?? ""; self.model = (o["model"] as? String) ?? ""
            self.result = result
        }

        public var json: [String: Any] {
            ["id": id, "at": CallAnalysisRuns.stamp(at), "preset": preset, "preset_source": presetSource,
             "route": route, "model": model, "result": result]
        }

        public static func == (a: Stored, b: Stored) -> Bool { (a.json as NSDictionary).isEqual(to: b.json) }
    }

    /// The run the lead may get: the latest team-preset run, else nil.
    public static func shareable(_ runs: [Stored]) -> Stored? { runs.first { $0.shareable } }

    /// `run` in front; past the cap the oldest run other than the latest shareable one is dropped. The lead's copy goes
    /// only when the call turns private or the analysis is deleted (7.3, Decision 2 (b)), so "For me only" reruns never
    /// push the shareable run out. A newer shareable run frees the older one to drop as usual.
    public static func adding(_ run: Stored, to runs: [Stored]) -> [Stored] {
        let all = [run] + runs
        // the latest shareable run, when it would fall past the cap, takes the last place instead of the run before it
        guard all.count > maxRuns, let p = all.firstIndex(where: { $0.shareable }), p >= maxRuns else { return Array(all.prefix(maxRuns)) }
        return Array(all.prefix(maxRuns - 1)) + [all[p]]
    }

    // MARK: file

    public enum Load: Equatable {
        case missing
        /// Not this format or from a newer app: never replaced.
        case unreadable
        case runs([Stored])
    }

    public enum WriteError: Error, Equatable { case unreadable, writeFailed(String) }

    /// The runs of a file's content, or nil when it is not this format (or a newer version). All or nothing: one run
    /// entry that does not read makes the whole file unreadable, so `add` never rewrites it without that run.
    public static func decode(_ data: Data) -> [Stored]? {
        guard let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let v = CallAnalysis.wholeNumber(o["version"]), v == version, let list = o["runs"] as? [Any] else { return nil }
        var runs: [Stored] = []
        for e in list {
            guard let s = (e as? [String: Any]).flatMap(Stored.init(json:)) else { return nil }
            runs.append(s)
        }
        return runs
    }

    /// The file's content. Throws instead of returning empty data, so `add` never replaces a good file with nothing
    /// (a non-finite number in a result is not valid JSON; checked first because the encoder raises on it).
    public static func encode(_ runs: [Stored]) throws -> Data {
        let o: [String: Any] = ["version": version, "runs": runs.map(\.json)]
        guard JSONSerialization.isValidJSONObject(o) else { throw WriteError.writeFailed("runs are not valid JSON") }
        do { return try JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted, .sortedKeys]) }
        catch { throw WriteError.writeFailed(error.localizedDescription) }
    }

    public static func load(path: String, fm: FileManager = .default) -> Load {
        guard fm.fileExists(atPath: path) else { return .missing }
        guard let d = fm.contents(atPath: path), let runs = decode(d) else { return .unreadable }
        return .runs(runs)
    }

    /// Adds `run` to the call's file (created with its .work/ when missing), latest first, at most 5 (`adding`), written atomically
    /// and 0600. A file that does not read is left untouched and the run is not written (`unreadable`). Returns the runs
    /// as written.
    @discardableResult
    public static func add(_ run: Stored, transcript: String, fm: FileManager = .default) throws -> [Stored] {
        let p = path(transcript: transcript)
        let old: [Stored]
        switch load(path: p, fm: fm) {
        case .missing: old = []
        case .unreadable: throw WriteError.unreadable
        case .runs(let r): old = r
        }
        let runs = adding(run, to: old)
        let data = try encode(runs)
        do { try fm.createDirectory(atPath: (p as NSString).deletingLastPathComponent, withIntermediateDirectories: true) }
        catch { throw WriteError.writeFailed(error.localizedDescription) }
        // a temporary file made 0600 from the start, then renamed over the old one: never a moment with the quotes
        // readable by others, never a half-written file
        let tmp = p + ".tmp-" + UUID().uuidString.lowercased()
        guard fm.createFile(atPath: tmp, contents: data, attributes: [.posixPermissions: 0o600]) else {
            throw WriteError.writeFailed("could not write " + (tmp as NSString).lastPathComponent)
        }
        guard rename(tmp, p) == 0 else {
            let e = String(cString: strerror(errno))
            try? fm.removeItem(atPath: tmp)
            throw WriteError.writeFailed(e)
        }
        return runs
    }

    /// A9 (7.3): the person deletes the analysis of the call on this Mac, all its runs (so no older team-preset run
    /// becomes the shareable one in its place). The server copy is A15's DELETE. Returns false when there was nothing
    /// to delete; a file that does not read (another format, a newer app) is never removed (`unreadable`).
    @discardableResult
    public static func delete(transcript: String, fm: FileManager = .default) throws -> Bool {
        let p = path(transcript: transcript)
        switch load(path: p, fm: fm) {
        case .missing: return false
        case .unreadable: throw WriteError.unreadable
        case .runs: break
        }
        do { try fm.removeItem(atPath: p) } catch { throw WriteError.writeFailed(error.localizedDescription) }
        return true
    }

    // MARK: time

    static func stamp(_ d: Date) -> String {
        let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime]
        return f.string(from: d)
    }

    static func date(_ s: String) -> Date? {
        let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime]
        if let d = f.date(from: s) { return d }
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f.date(from: s)
    }
}
