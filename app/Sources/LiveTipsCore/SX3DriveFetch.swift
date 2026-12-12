import Foundation

// PB-122 (SX3) app-T14, spec 8.2 item 2 and decision 5: the Drive fallback of the one-time migration.
//
// The engine (engine-T8, `sx3.migrate.needs_fetch`) names a file of the project that is gone on this Mac but has a copy
// that Pacenote itself uploaded to Google Drive. This type gets that copy back with the existing `drive.file` access and
// hands its path to the engine (`Migration.fetched(rel, path)`), which uploads it on its next run.
//
// Rules:
// - The Drive id is read from the call's own metadata on this Mac (`video/<stem>.recording.json`, `parts[].file` and
//   `driveID`, or the transcript's `<stem>.drive.json`, `fileID`), never taken from the worker's words, so a worker can
//   not make the app read any other Drive file.
// - Only a GET of the file's content (`alt=media`). The client protocol has nothing else: Pacenote never deletes or
//   trashes a Drive file here.
// - The Google token is used only in the request to Google. The hand-back carries the file ref and the local path only,
//   so the server never gets a Drive token (ADR 3.5).
// - A file that is still on this Mac is not fetched (the engine uploads the local copy). A `.work` file, a voice print
//   or a speakers file is never fetched (the engine never sends those raw).
// - The fetched file lives in `<fetchRoot>/drive-fetch/<project>/<ref>`, outside the project folder and outside the
//   workspace's reserved temp folder, and stays there after the hand-back: the engine uploads from that path later.
//   It is written to a hidden part file next to it first and moved into place only when Drive gave the whole file.
//
// Decision 5 ("Upload recordings to Google Drive" off by default after the switch, kept for a person who had it on):
// `RecordingSettings.drive` is "manual" by default (RecordingCore.swift) and the switch never writes it; app-T14 pins
// both halves in CoreChecks (`uploadsToDriveAutomatically`).

/// The Drive side the fetch needs: one GET whose body is written to a local file. Returns the HTTP status (0 = no
/// network or the transfer broke). Nothing else is offered on purpose (no delete, no update).
public protocol SX3DriveClient {
    func get(_ request: URLRequest, to file: URL) async -> Int
}

public enum SX3DriveFetch {
    public enum Outcome: Equatable {
        /// Fetched and the engine took it: the path the engine uploads from.
        case handedBack(String)
        /// The file is on this Mac again: nothing fetched, the engine's next scan uploads the local copy.
        case localCopy
        /// No Drive id for this file in the call's metadata: nothing to fetch.
        case noDriveCopy
        /// A ref that is not a plain project path, or a file that never goes raw (`.work`, voice print, speakers).
        case refused
        /// No Google account or token for the copy's account: try later.
        case noToken
        /// Drive answered with this status (404: the copy is gone; 0: no network). The file stays pending.
        case drive(Int)
        /// Drive gave no usable file (empty or not written).
        case badFile
        /// The engine did not take the file (it is not waiting for it): the fetched copy is removed again.
        case notAccepted
    }

    /// Where the copy is in Drive: the file id and the Google account that uploaded it ("" = not recorded).
    public struct Source: Equatable {
        public var fileID: String
        public var account: String
        public var kind: String          // "recording" | "transcript"
        public init(fileID: String, account: String, kind: String) { self.fileID = fileID; self.account = account; self.kind = kind }
    }

    public static let folderName = "drive-fetch"

    // MARK: the ref

    /// The ref as path parts, or nil when it is not a plain relative path inside the project.
    public static func parts(_ ref: String) -> [String]? {
        guard !ref.isEmpty, !ref.hasPrefix("/"), !ref.contains("\\"), !ref.contains("\0") else { return nil }
        let p = ref.split(separator: "/", omittingEmptySubsequences: false).map(String.init)
        guard !p.contains(where: { $0.isEmpty || $0 == "." || $0 == ".." }) else { return nil }
        return p
    }

    /// The engine's own rule: a `.work` file, a voice print or a speakers file never goes to the server raw.
    public static func neverRaw(_ ref: String) -> Bool {
        let p = (parts(ref) ?? []).map { $0.lowercased() }
        let name = p.last ?? ""
        return p.dropLast().contains(CallLayout.workDir.lowercased()) || name.hasSuffix(".voices.json") || name.hasSuffix(".speakers.json")
    }

    // MARK: the Drive id from this Mac's metadata

    /// The Drive copy of `ref` as the call's metadata records it. A recording: a `*.recording.json` in the same `video/`
    /// folder whose part has this file name. A transcript (`.md`): its `<stem>.drive.json`.
    public static func source(root: String, ref: String) -> Source? {
        guard let p = parts(ref), !neverRaw(ref) else { return nil }
        let name = p.last!
        let dir = p.dropLast().reduce(root) { ($0 as NSString).appendingPathComponent($1) }
        if p.count >= 2, p[p.count - 2] == "video" {
            let metas = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".recording.json") }.sorted()
            for m in metas {
                guard let meta = RecordingMeta.load((dir as NSString).appendingPathComponent(m)) else { continue }
                if let part = meta.parts.first(where: { $0.file == name && !$0.driveID.isEmpty }) {
                    return Source(fileID: part.driveID, account: part.driveAccount, kind: "recording")
                }
            }
            return nil
        }
        if name.hasSuffix(".md") {
            let mp = DriveTranscript.metaPath(transcript: (dir as NSString).appendingPathComponent(name))
            guard let m = DriveTranscriptMeta.load(mp), !m.fileID.isEmpty else { return nil }
            return Source(fileID: m.fileID, account: m.account, kind: "transcript")
        }
        return nil
    }

    // MARK: the request

    /// A Drive file id is letters, digits, `-` and `_`; anything else is never put into a URL.
    public static func validFileID(_ id: String) -> Bool {
        !id.isEmpty && id.count <= 256 && id.unicodeScalars.allSatisfy { ($0.isASCII && CharacterSet.alphanumerics.contains($0)) || $0 == "-" || $0 == "_" }
    }

    /// The only request this fetch makes: GET of the file's content, on shared drives too.
    public static func request(fileID: String, token: String) -> URLRequest? {
        guard validFileID(fileID), let url = URL(string: "https://www.googleapis.com/drive/v3/files/\(fileID)?alt=media&supportsAllDrives=true") else { return nil }
        var r = URLRequest(url: url)
        r.httpMethod = "GET"
        r.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        r.timeoutInterval = 300
        return r
    }

    /// Where the fetched copy of `ref` lives: `<fetchRoot>/drive-fetch/<project>/<ref>`.
    public static func destination(fetchRoot: String, project: String, ref: String) -> String? {
        guard let p = parts(ref), let pr = parts(project), pr.count == 1 else { return nil }
        return ([folderName, project] + p).reduce(fetchRoot) { ($0 as NSString).appendingPathComponent($1) }
    }

    // MARK: the fetch

    /// Fetches `ref` of the project at `root` from Drive and hands it to the engine. `token` gives the Google access token
    /// of an account ("" = the default one); `handBack` is the engine's `fetched(rel, path)` and returns whether it took it.
    public static func fetch(ref: String, project: String, root: String, fetchRoot: String, client: SX3DriveClient,
                             token: (String) async -> String?, handBack: (String, String) async -> Bool) async -> Outcome {
        guard parts(ref) != nil, !neverRaw(ref),
              let dest = destination(fetchRoot: fetchRoot, project: project, ref: ref) else { return .refused }
        let fm = FileManager.default
        let local = (parts(ref) ?? []).reduce(root) { ($0 as NSString).appendingPathComponent($1) }
        if fm.fileExists(atPath: local) { return .localCopy }
        guard let src = source(root: root, ref: ref) else { return .noDriveCopy }
        // fetched before (a repeated needs_fetch, a restart): the engine may hold this path for its upload, so the copy is
        // handed back as it is, never fetched again and never removed by this call
        if isRegularNonEmpty(dest) {
            return await handBack(ref, dest) ? .handedBack(dest) : .notAccepted
        }
        guard let t = await token(src.account), !t.isEmpty else { return .noToken }
        guard let req = request(fileID: src.fileID, token: t) else { return .noDriveCopy }

        let dir = (dest as NSString).deletingLastPathComponent
        do { try fm.createDirectory(atPath: dir, withIntermediateDirectories: true) } catch { return .badFile }
        let part = (dir as NSString).appendingPathComponent(".\((dest as NSString).lastPathComponent).\(UUID().uuidString).part")
        defer { try? fm.removeItem(atPath: part) }
        let status = await client.get(req, to: URL(fileURLWithPath: part))
        guard status == 200 else { return .drive(status) }
        let size = ((try? fm.attributesOfItem(atPath: part))?[.size] as? NSNumber)?.int64Value ?? 0
        guard size > 0 else { return .badFile }
        do {
            if fm.fileExists(atPath: dest) || (try? fm.destinationOfSymbolicLink(atPath: dest)) != nil { try fm.removeItem(atPath: dest) }
            try fm.moveItem(atPath: part, toPath: dest)
        } catch { return .badFile }
        guard await handBack(ref, dest) else {
            try? fm.removeItem(atPath: dest)            // this call made it and nobody took it
            return .notAccepted
        }
        return .handedBack(dest)
    }

    /// A regular file (not a link, not a folder) with bytes in it.
    static func isRegularNonEmpty(_ path: String) -> Bool {
        guard let a = try? FileManager.default.attributesOfItem(atPath: path),     // does not follow a link
              a[.type] as? FileAttributeType == .typeRegular else { return false }
        return ((a[.size] as? NSNumber)?.int64Value ?? 0) > 0
    }

    /// The line the app writes to the worker so the engine calls `Migration.fetched(ref, path)`: the ref and the local
    /// path only, never a token.
    public static func fetchedLine(ref: String, path: String) -> Data {
        var d = (try? JSONSerialization.data(withJSONObject: ["op": "fetched", "ref": ref, "path": path],
                                             options: [.sortedKeys, .withoutEscapingSlashes])) ?? Data("{}".utf8)
        d.append(10)
        return d
    }

    // MARK: decision 5

    /// "Upload recordings to Google Drive" (Settings > Call recording > Upload "after every call"): on only when the
    /// person chose it. A new account has "manual" (off); a person who had "auto" keeps it after the switch.
    public static func uploadsToDriveAutomatically(_ r: RecordingSettings) -> Bool { r.drive == "auto" }
}
