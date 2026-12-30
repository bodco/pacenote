import Foundation

/// State of the local Notion mirror (<workRoot>/_notion/MIRROR_STATUS.md written by the mirror tool).
public struct MirrorStatus: Equatable {
    public var result: String
    public var lastRunUTC: Date?
    public var pages: Int?
    public var mode: String
    /// PB-167: the "- error:" lines, in order.
    public var errors: [String]

    public init(result: String = "", lastRunUTC: Date? = nil, pages: Int? = nil, mode: String = "", errors: [String] = []) {
        self.result = result
        self.lastRunUTC = lastRunUTC
        self.pages = pages
        self.mode = mode
        self.errors = errors
    }

    /// "ok", "stale" (older than 24 h), "failed", "missing".
    public func health(now: Date = ShotDemo.now) -> String {
        if result.uppercased() != "OK" { return result.isEmpty ? "missing" : "failed" }
        guard let t = lastRunUTC else { return "failed" }
        return now.timeIntervalSince(t) > 24 * 3600 ? "stale" : "ok"
    }

    public static func parse(_ text: String) -> MirrorStatus {
        var kv: [String: String] = [:]
        var errors: [String] = []
        for raw in text.components(separatedBy: "\n") {
            let line = raw.trimmingCharacters(in: .whitespaces)
            guard line.hasPrefix("- "), let c = line.firstIndex(of: ":") else { continue }
            let k = line[line.index(line.startIndex, offsetBy: 2)..<c].trimmingCharacters(in: .whitespaces)
            kv[k] = line[line.index(after: c)...].trimmingCharacters(in: .whitespaces)
            if k == "error", let v = kv[k] { errors.append(v) }
        }
        let iso = ISO8601DateFormatter()
        iso.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let iso2 = ISO8601DateFormatter()
        let t = kv["last_run_utc"].flatMap { iso.date(from: $0) ?? iso2.date(from: $0) }
        return MirrorStatus(result: kv["result"] ?? "", lastRunUTC: t, pages: kv["pages_in_mirror"].flatMap { Int($0) },
                            mode: kv["mode"] ?? "", errors: errors)
    }

    public static func load(workRoot: String) -> MirrorStatus {
        let p = ((workRoot as NSString).expandingTildeInPath as NSString).appendingPathComponent("_notion/MIRROR_STATUS.md")
        guard let t = try? String(contentsOfFile: p, encoding: .utf8) else { return MirrorStatus(result: "", lastRunUTC: nil, pages: nil, mode: "") }
        return parse(t)
    }
}

/// Spending ledger shared by the app and the spike: {"YYYY-MM": usd}.
public enum SpendLedger {
    public static var defaultPath: String { (NSHomeDirectory() as NSString).appendingPathComponent(".livetips/spend.json") }

    public static func monthSpent(path: String = defaultPath, now: Date = ShotDemo.now) -> Double {
        guard let d = FileManager.default.contents(atPath: path),
              let obj = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { return 0 }
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM"
        return (obj[f.string(from: now)] as? Double) ?? (obj[f.string(from: now)] as? NSNumber)?.doubleValue ?? 0
    }
}

/// The recorder status the menu shows (app_root/state/status.json; the same fields as live-transcriber).
public struct EngineStatus {
    public init() {}
    public var state = "idle"
    public var startedAt: String?
    public var lines = 0
    public var tips = 0
    public var callSpentUSD = 0.0
    public var project: String?
    public var slug: String?
    public var file: String?
    public var tipsFile: String?
    public var inboxFile: String?
    /// Recorder errors (audio helper exits) and the audio state, to warn when nothing is recorded.
    public var errors: [String] = []
    public var mic: String?
    public var systemAudio: String?
    public var transcriptPaused = false
    /// PB-104: "Your mic is muted in Pacenote" warnings the recorder raised in this call (status `mic_muted_warn`).
    public var micMutedWarn = 0
    /// PB-130 (Continue call): the recorder continued an ended call: when this part began and the continue count it
    /// accepted (nil on a normal start and on a refused resume).
    public var resumedAt: String?
    public var resumedN: Int?
    /// PB-262: the call is saved (state stopped) and the recorder transcribes its tail in the background; the call
    /// slot is free, the notes after the call wait for the recorder to exit.
    public var finishing = false
    /// PB-269: seconds the system channel (the other side, a webinar) has been silent (status call_silent_s); nil = unknown.
    public var callSilentS: Int?
    /// PB-268: seconds the PM spoke while the call waits in standby (status `standby_me_s`); at 30 s the strip asks.
    public var standbyMeS = 0.0
    /// PB-271: this call's real-time factor so far (status asr_rtf) and its longest queue of waiting segments (queue_peak)
    public var asrRtf: Double?
    public var queuePeak: Int?
    /// PB-354: the median lag of the last lines (status asr_lag_s); nil when unknown or the file is over 10 s old
    public var asrLagS: Double?
    /// PB-462: this call's load mode as the recorder decided it (status load_mode, "light" or "full"); nil from a
    /// recorder before PB-354 or before the recorder wrote it.
    public var loadMode: String?
    /// PB-465: why the recorder chose that load mode (status load_reason; nil = none) and the call's speech model
    /// (status asr_model, a repo id). Read for call_ended, which sends only fixed words for them.
    public var loadReason: String?
    public var asrModel: String?
    public var pmSpeakingInStandby: Bool { state == "standby" && standbyMeS >= 30 }
    /// PB-130: the live timers count from here: the current part's start, so the gap between the parts never counts.
    public var liveSince: Date? { (resumedAt ?? startedAt).flatMap { ISO8601DateFormatter().date(from: $0) } }

    public static func load(path: String) -> EngineStatus {
        var s = EngineStatus()
        guard let d = FileManager.default.contents(atPath: path),
              let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { return s }
        s.state = o["state"] as? String ?? "idle"
        s.transcriptPaused = (o["tips_paused"] as? String) == "on"
        s.startedAt = o["started_at"] as? String
        s.lines = (o["lines"] as? Int) ?? 0
        s.tips = (o["tips"] as? Int) ?? 0
        s.callSpentUSD = (o["spent_usd"] as? Double) ?? 0
        s.project = (o["project"] as? String) ?? (o["slug"] as? String) ?? (o["title"] as? String)
        s.slug = o["slug"] as? String
        s.file = o["file"] as? String
        s.tipsFile = o["tips_file"] as? String
        s.inboxFile = o["inbox_file"] as? String
        s.errors = (o["errors"] as? [String]) ?? []
        s.mic = o["mic"] as? String
        s.systemAudio = o["system_audio"] as? String
        s.micMutedWarn = (o["mic_muted_warn"] as? Int) ?? 0
        s.resumedAt = o["resumed_at"] as? String
        s.resumedN = o["resumed_n"] as? Int
        s.finishing = (o["finishing"] as? Bool) ?? false
        // PB-269: a status.json the recorder has not written for 10 s says nothing about the sound: unknown, never quiet
        let mtime = (try? FileManager.default.attributesOfItem(atPath: path))?[.modificationDate] as? Date
        s.callSilentS = (mtime.map { Date().timeIntervalSince($0) <= 10 } ?? false) ? (o["call_silent_s"] as? NSNumber)?.intValue : nil
        s.standbyMeS = (o["standby_me_s"] as? NSNumber)?.doubleValue ?? 0
        s.asrRtf = (o["asr_rtf"] as? NSNumber)?.doubleValue
        s.queuePeak = (o["queue_peak"] as? NSNumber)?.intValue
        s.loadMode = o["load_mode"] as? String
        s.loadReason = o["load_reason"] as? String
        s.asrModel = o["asr_model"] as? String
        s.asrLagS = (mtime.map { Date().timeIntervalSince($0) <= 10 } ?? false) ? (o["asr_lag_s"] as? NSNumber)?.doubleValue : nil
        // model-tips engine numbers (state/llm.json next to status.json)
        let llm = ((path as NSString).deletingLastPathComponent as NSString).appendingPathComponent("llm.json")
        if let d2 = FileManager.default.contents(atPath: llm), let o2 = try? JSONSerialization.jsonObject(with: d2) as? [String: Any] {
            s.callSpentUSD = (o2["spent_usd"] as? Double) ?? (o2["spent_usd"] as? NSNumber)?.doubleValue ?? 0
            s.tips = (o2["tips"] as? Int) ?? s.tips
        }
        return s
    }
}

/// Workspaces found in the work folder: <workRoot>/<Name>/_notion/workspace.md (written by the mirror).
public struct Workspace: Codable, Equatable {
    public var name: String
    public var root: String
    public var projects: [String]       // project slugs whose root is inside this folder
    /// 0.8.8: the workspace's value in the Notion Workspace properties (option names or page ids, comma-separated);
    /// "" = the workspace's name. Set in Settings > Projects on the workspace card.
    public var notionValue = ""
    public init(name: String, root: String, projects: [String]) { self.name = name; self.root = root; self.projects = projects }

    enum CodingKeys: String, CodingKey { case name, root, projects, notionValue }

    /// 0.8.8: notionValue is optional in the file, so a registry saved by 0.8.7 loads as it was.
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = try c.decode(String.self, forKey: .name)
        root = (try? c.decode(String.self, forKey: .root)) ?? ""
        projects = (try? c.decode([String].self, forKey: .projects)) ?? []
        notionValue = (try? c.decode(String.self, forKey: .notionValue)) ?? ""
    }
}

public enum WorkspaceScanner {
    /// Folders in the work folder that are tools, not workspaces.
    public static let skipNames: Set<String> = ["tools", "skills", "secrets", "scheduled", "control tower", "applications",
                                                "archive", "archived", "downloads", "claude outputs"]

    /// 2026-10-26 (owner): the work folder is the model, Notion is optional.
    ///   <work folder>/<Workspace>/<Project>/...  (a "<Workspace> General" folder holds the workspace's own calls)
    /// A workspace is a folder with a Notion mirror marker (_notion/workspace.md) or with project folders
    /// inside; a project is a folder inside a workspace (not hidden, not "_...", not live/, not "* General").
    /// Returns the workspaces and the folder projects (name and folder only; a config adds the rest).
    public static func scanFolders(workRoot: String, extra: [String] = [], excluded: [String] = []) -> (workspaces: [String], projects: [Project]) {
        let fm = FileManager.default
        let root = (workRoot as NSString).expandingTildeInPath
        var wsDirs: [String] = []
        for n in ((try? fm.contentsOfDirectory(atPath: root)) ?? []).sorted() where !n.hasPrefix(".") && !n.hasPrefix("_") {
            let dir = (root as NSString).appendingPathComponent(n)
            var isDir: ObjCBool = false
            guard fm.fileExists(atPath: dir, isDirectory: &isDir), isDir.boolValue, !excluded.contains(dir) else { continue }
            let marked = fm.fileExists(atPath: (dir as NSString).appendingPathComponent("_notion/workspace.md"))
            if marked || extra.contains(dir) { wsDirs.append(dir) }
        }
        for e in extra where fm.fileExists(atPath: e) && !wsDirs.contains(e) { wsDirs.append(e) }
        var projects: [Project] = []
        for w in wsDirs {
            for d in projectDirs(w, excluded: excluded) {
                var p = Project(name: (d as NSString).lastPathComponent, slug: slug((d as NSString).lastPathComponent), root: d)
                p.workspace = (w as NSString).lastPathComponent
                projects.append(p)
            }
        }
        return (wsDirs, projects)
    }

    /// Folders in the work folder that look like workspaces (project folders inside) but are not added
    /// yet: Settings > Projects offers them with Add / Ignore, nothing is added by itself.
    public static func candidates(workRoot: String, known: [String], excluded: [String]) -> [(dir: String, projects: Int)] {
        let fm = FileManager.default
        let root = (workRoot as NSString).expandingTildeInPath
        return ((try? fm.contentsOfDirectory(atPath: root)) ?? []).sorted().compactMap { n in
            let dir = (root as NSString).appendingPathComponent(n)
            var isDir: ObjCBool = false
            guard !n.hasPrefix("."), !n.hasPrefix("_"), !skipNames.contains(n.lowercased()), !known.contains(dir), !excluded.contains(dir),
                  fm.fileExists(atPath: dir, isDirectory: &isDir), isDir.boolValue,
                  !fm.fileExists(atPath: (dir as NSString).appendingPathComponent("_notion/workspace.md")),
                  // 0.8.7 (F7): a git repository is code, not a workspace of projects
                  !fm.fileExists(atPath: (dir as NSString).appendingPathComponent(".git")) else { return nil }
            let k = projectDirs(dir, excluded: excluded).count
            return k > 0 ? (dir, k) : nil
        }
    }

    static func projectDirs(_ ws: String, excluded: [String]) -> [String] {
        let fm = FileManager.default
        return ((try? fm.contentsOfDirectory(atPath: ws)) ?? []).sorted().compactMap { n in
            let low = n.lowercased()
            guard !n.hasPrefix("."), !n.hasPrefix("_"), low != "live", !low.hasSuffix(" general") else { return nil }
            let d = (ws as NSString).appendingPathComponent(n)
            var isDir: ObjCBool = false
            guard fm.fileExists(atPath: d, isDirectory: &isDir), isDir.boolValue, !excluded.contains(d) else { return nil }
            return d
        }
    }

    public static func slug(_ s: String) -> String {
        let cleaned = s.replacingOccurrences(of: "[^\\p{L}\\p{N}\\s_-]", with: "", options: .regularExpression)
            .trimmingCharacters(in: .whitespaces).lowercased()
        let out = cleaned.replacingOccurrences(of: "[\\s_]+", with: "-", options: .regularExpression)
        return out.isEmpty ? "project" : out
    }

    public static func scan(workRoot: String, projects: [Project], extra: [String] = [], excluded: [String] = []) -> [Workspace] {
        let found = scanFolders(workRoot: workRoot, extra: extra, excluded: excluded).workspaces
        return found.map { dir in
            let members = projects.filter { !$0.root.isEmpty && ($0.root + "/").hasPrefix(dir + "/") }.map { $0.slug }
            return Workspace(name: (dir as NSString).lastPathComponent, root: callFolder(dir), projects: members)
        }
    }

    /// Where calls about the whole workspace live. The Cowork skill keeps them in "<Workspace> General"
    /// (settings.workspaces.<key>.project_root); the app uses the same folder, so the prep, the calls and
    /// the local index are shared (2026-10-23: the app looked in <Workspace>/live and saw no prep).
    /// A <Workspace>/live link to another folder wins; then a "* General" subfolder; else the workspace folder.
    public static func callFolder(_ dir: String) -> String {
        let fm = FileManager.default
        let live = (dir as NSString).appendingPathComponent("live")
        if let dest = try? fm.destinationOfSymbolicLink(atPath: live) {
            let abs = dest.hasPrefix("/") ? dest : (dir as NSString).appendingPathComponent(dest)
            return ((abs as NSString).standardizingPath as NSString).deletingLastPathComponent
        }
        if fm.fileExists(atPath: live) { return dir }
        let subs = ((try? fm.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.lowercased().hasSuffix(" general") }
        if subs.count == 1 { return (dir as NSString).appendingPathComponent(subs[0]) }
        return dir
    }
}
