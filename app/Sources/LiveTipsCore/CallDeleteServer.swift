import Foundation

// PB-6 "Delete a call everywhere", T7c: the server place (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 Server).
// One operation for both entry points: the sheet's step (LiveTips/CallDeleteServerStep.swift, ids from the journal) and
// "Delete from server…" (`CallSyncService.deleteFromServer`, a thin wrapper that reads the ids from the state file).
// Pure logic over injected I/O, so the CoreChecks drive it with a fake server; `CallSyncService.deleteServerCopy` hands
// it the account and the sync's `running` set.
// - Busy first: a running sync of the call gives `busy` (a failed row with Retry), never a quiet success. The claim
//   never waits: a sync that holds the call may itself wait for the delete queue.
// - The account before any DELETE: `me` must be readable and, for the journal, have the user id snapshotted when the PM
//   confirmed. A non-empty org must be one of `me`'s; a team org goes as its org query, the personal org and an empty
//   org (the personal space) with none, as the sync sends them. An org id the query cannot carry is failed, never
//   sent to the personal space.
// - 200 and 204 are `deleted`; 404 and 410 `alreadyGone`, trusted only because the check above passed.
// - The `removed` state is written with `CallSync.commit` only while the state file is there and still names this call;
//   a file already in the Trash is never written (nor created): the ledger's server place stops a resend. A failed
//   state write after the DELETE is a note on a `deleted` result, not a failure.
// Nothing from the call is sent: the call id and the org id only.
// PB-361: a project kept on the server (M2, M3) also has the call's files as objects, and the file kinds (the `.work`
// archive `<folder>/<key>.work.zip`, the brief) carry no call id, so DELETE /v1/calls/{id} leaves them. With `IO.files`
// set the operation also lists the project's objects (every page, every revision) and deletes each revision of the
// person's own that belongs to this call, by the same name rule as the Local step (`CallReassign.belongs`). A listing
// that is not whole, a revision not deleted or a match still there after the deletes fails the step (Retry); the call's
// 404 or 410 goes on to the files, so a second run finishes. `removed` is written only when all of it is done. M1 has
// no `files`: the one DELETE as before. While it runs the workspace upload pass is held (`holdUploadPass`).

/// PB-361: which of the project's files are the call's: its key and its call folder ("" for the flat `live/`).
public struct ServerCallFiles: Equatable, Sendable {
    public var key: String
    public var folder: String
    public init(key: String, folder: String) { self.key = key; self.folder = folder }

    /// The key and folder of the call whose sync state is at `statePath` (`<stem>.sync.json` next to the transcript or
    /// in its `.work/`). A string rule, no disk read: an older journal that has only the state path still matches.
    public static func of(statePath: String) -> ServerCallFiles? {
        var n = (statePath as NSString).lastPathComponent
        guard n.hasSuffix(".sync.json") else { return nil }
        n = String(n.dropLast(".sync.json".count))
        return of(transcript: ((statePath as NSString).deletingLastPathComponent as NSString).appendingPathComponent(n + ".md"))
    }

    /// The key and folder of a transcript path; nil when it is not a call of a project's `live/`.
    public static func of(transcript: String) -> ServerCallFiles? {
        guard (CallLayout.liveFolder(of: transcript) as NSString).lastPathComponent == "live" else { return nil }
        let k = CallDeleteLocal.key(transcript)
        guard CallLayout.parse(k + ".md") != nil else { return nil }
        let folder = CallReassign.callFolder(of: transcript) ?? ""
        guard folder.isEmpty || RemoteOpen.safeRel(folder) == folder && !folder.contains("/") else { return nil }
        return ServerCallFiles(key: k, folder: folder)
    }

    /// An object's `rel_path` (inside the project folder) is one of this call's files: a name that starts with the key
    /// and a dot in the call folder, its `.work/` or the flat `live/`, or the call's recordings in `video/`. Another call
    /// of the folder, a call whose key starts with this one, a preparation and every project file are not.
    public func owns(_ rel: String) -> Bool {
        guard !key.isEmpty, let r = RemoteOpen.safeRel(rel) else { return false }
        let dir = (r as NSString).deletingLastPathComponent, name = (r as NSString).lastPathComponent
        if dir == "video" { return CallReassign.belongs(name, key: key, video: true) }
        var dirs: Set<String> = ["live"]
        if !folder.isEmpty { dirs.insert("live/" + folder); dirs.insert("live/" + folder + "/" + CallLayout.workDir) }
        return dirs.contains(dir) && CallReassign.belongs(name, key: key)
    }
}

/// The result of the server operation (4.4 Server).
public enum ServerDeleteResult: Equatable, Sendable {
    case deleted, alreadyGone, busy, failed(String)

    /// The row of the result sheet: busy is a failed row with Retry.
    public var step: DeleteStepResult {
        switch self {
        case .deleted: return .deleted
        case .alreadyGone: return .alreadyGone
        case .busy: return .failed(CallDeleteServer.busyText)
        case .failed(let why): return .failed(why)
        }
    }
}

/// What happened to the call's state file after a done DELETE.
public enum ServerStateWrite: Equatable {
    /// `removed` written (the saved state, for the call page's cache).
    case written(CallSync.State)
    /// No state file there (in the Trash, or never written): nothing written.
    case notThere
    /// The file names another server call (or none): left as it is.
    case unchanged
    /// The file is there but could not be read or written: left as it is (the note).
    case failed
}

public struct ServerDeleteOutcome: Equatable {
    public var result: ServerDeleteResult
    /// nil when no DELETE was done (nothing to write).
    public var state: ServerStateWrite?
    public init(result: ServerDeleteResult, state: ServerStateWrite? = nil) { self.result = result; self.state = state }
}

public enum CallDeleteServer {
    /// The step's failure reasons (English, as the other places keep them; the sheet's strings come in T10a and T10b).
    public static let busyText = "a sync of this call is running"
    public static let signedOut = "not signed in to Pacenote, or the account cannot be read"
    public static let otherAccount = "signed in to a different account"
    public static let noCallID = "no server id recorded for this call"
    public static let badOrg = "the organization of this call is not known"
    public static let timedOut = "the Pacenote server did not answer in time"
    /// PB-361: the call's files on the server (M2, M3).
    public static let uploadRunning = "an upload of this project to Pacenote is running"
    public static let noProject = "the project of this call is not known on the Pacenote server"
    public static let listIncomplete = "the list of this call's files on the Pacenote server could not be read in full"
    public static let filesLeft = "some files of this call are still on the Pacenote server"
    /// Pages of one listing at most (500 objects each); more is a failure, never a partial success.
    public static let maxPages = 400

    /// PB-361: what the file part needs: the project's server id, a GET (status and body), and the hold of the
    /// workspace upload pass (false: a pass is running, nothing is deleted). `freeUploadPass` is called once after a
    /// successful hold. The DELETEs of the revisions go through `IO.send`. Names match no function of the app (the guard).
    public struct FilesIO {
        public var files: ServerCallFiles
        public var serverProject: () async throws -> String
        public var readObjects: (String) async throws -> (Int, Data)
        public var holdUploadPass: () async -> Bool
        public var freeUploadPass: () async -> Void
        public init(files: ServerCallFiles, serverProject: @escaping () async throws -> String,
                    readObjects: @escaping (String) async throws -> (Int, Data),
                    holdUploadPass: @escaping () async -> Bool, freeUploadPass: @escaping () async -> Void) {
            self.files = files; self.serverProject = serverProject; self.readObjects = readObjects
            self.holdUploadPass = holdUploadPass; self.freeUploadPass = freeUploadPass
        }
    }

    /// What the operation needs from the app. `claimCall` checks the call is not syncing and marks it busy, without
    /// waiting; `release` is called once after a successful claim. `send` sends DELETE to the path and returns the status
    /// and the server's problem text. `abandoned` is asked right before the DELETE: a step that stopped waiting sends
    /// nothing. `claimCall`, `release` and `abandoned` match no function of the app: the main-thread guard resolves
    /// `io.x(` by name (`me` and `send` it skips as too short or too generic).
    public struct IO {
        public var claimCall: () async -> Bool
        public var release: () async -> Void
        public var me: () async -> PacenoteServer.Me?
        public var send: (String) async throws -> (Int, String)
        public var abandoned: () -> Bool
        /// PB-361: the call's files in a project kept on the server; nil in M1 (no request but the call's DELETE).
        public var files: FilesIO?
        public init(claimCall: @escaping () async -> Bool, release: @escaping () async -> Void,
                    me: @escaping () async -> PacenoteServer.Me?, send: @escaping (String) async throws -> (Int, String),
                    abandoned: @escaping () -> Bool = { false }, files: FilesIO? = nil) {
            self.claimCall = claimCall; self.release = release; self.me = me; self.send = send; self.abandoned = abandoned
            self.files = files
        }
    }

    /// The server part of the journal, copied from the call's sync state when the PM confirms, with the account's user.
    public static func journalIDs(_ ids: DeleteIDs, state: CallSync.State, statePath: String, me: PacenoteServer.Me?) -> DeleteIDs {
        var out = ids
        out.serverCallID = isCallID(state.callID) ? state.callID : ""
        out.serverOrgID = state.orgID
        out.serverUserID = me?.userID ?? ""
        out.serverStatePath = statePath
        return out
    }

    /// PB-361: the file part of the journal, copied when the PM confirms: the mode was M2 or M3, the project's slug and
    /// the call's key and folder from its transcript path.
    public static func journalFiles(_ ids: DeleteIDs, transcript: String, project: String, mode: StorageMode) -> DeleteIDs {
        var out = ids
        out.serverFilesOn = mode.onServer
        out.serverProject = project
        let f = ServerCallFiles.of(transcript: transcript)
        out.serverFilesKey = f?.key ?? ""
        out.serverFilesFolder = f?.folder ?? ""
        return out
    }

    /// PB-361: the journal was written before PB-361 (no file fields): the step decides the mode when it runs.
    public static func journalBeforeFiles(_ ids: DeleteIDs) -> Bool {
        !ids.serverFilesOn && ids.serverProject.isEmpty && ids.serverFilesKey.isEmpty
    }

    /// PB-361: what the step matches with: the journal's key and folder, else the ones of the state path (string only).
    public static func serverFiles(_ ids: DeleteIDs) -> ServerCallFiles? {
        if !ids.serverFilesKey.isEmpty { return ServerCallFiles(key: ids.serverFilesKey, folder: ids.serverFilesFolder) }
        return ServerCallFiles.of(statePath: ids.serverStatePath)
    }

    /// A server call id: letters, digits and dashes only, so it can never change the request path.
    public static func isCallID(_ s: String) -> Bool {
        !s.isEmpty && s.count <= 64 && s.allSatisfy { $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-") }
    }

    /// The path of the DELETE for this account, or why none may be sent. `userID` nil trusts the signed-in user (the
    /// server-only action: the state file does not record who sent the call); "" never matches.
    public static func path(callID: String, orgID: String, userID: String?, me: PacenoteServer.Me?) -> Result<String, Refusal> {
        guard isCallID(callID) else { return .failure(Refusal(noCallID)) }
        guard let me else { return .failure(Refusal(signedOut)) }
        if let userID, userID.isEmpty || me.userID.isEmpty || !CallOwner.same(userID, me.userID) { return .failure(Refusal(otherAccount)) }
        let base = "/v1/calls/" + callID
        guard !orgID.isEmpty else { return .success(base) }
        guard let org = me.org(orgID) else { return .failure(Refusal(otherAccount)) }
        if org.isPersonal { return .success(base) }
        let q = CallSync.orgQuery(orgID)
        return q.isEmpty ? .failure(Refusal(badOrg)) : .success(base + q)
    }

    public struct Refusal: Error, Equatable { public let why: String; init(_ w: String) { why = w } }

    /// The operation. Never on the main thread's file system: the state is read and written on `CallSync.stateQueue`.
    public static func run(callID: String, orgID: String, userID: String?, statePath: String, io: IO) async -> ServerDeleteOutcome {
        guard await io.claimCall() else { return ServerDeleteOutcome(result: .busy) }
        let out = await claimed(callID: callID, orgID: orgID, userID: userID, statePath: statePath, io: io)
        await io.release()
        return out
    }

    static func claimed(callID: String, orgID: String, userID: String?, statePath: String, io: IO) async -> ServerDeleteOutcome {
        let p: String, me = await io.me()
        switch path(callID: callID, orgID: orgID, userID: userID, me: me) {
        case .failure(let r): return ServerDeleteOutcome(result: .failed(r.why))
        case .success(let s): p = s
        }
        guard let f = io.files else { return await deleteCall(p, callID: callID, statePath: statePath, ownerID: "", io: io) }
        // PB-361: no upload pass may put a file of the call back while it is deleted
        guard await f.holdUploadPass() else { return ServerDeleteOutcome(result: .failed(uploadRunning)) }
        let out = await deleteCall(p, callID: callID, statePath: statePath, ownerID: me?.userID ?? "", io: io)
        await f.freeUploadPass()
        return out
    }

    /// The call's DELETE, then (M2, M3) its files; `removed` is written only when both are done.
    static func deleteCall(_ p: String, callID: String, statePath: String, ownerID: String, io: IO) async -> ServerDeleteOutcome {
        guard !io.abandoned() else { return ServerDeleteOutcome(result: .failed(timedOut)) }
        let answer: (Int, String)
        do {
            answer = try await io.send(p)
        } catch {
            return ServerDeleteOutcome(result: .failed(error.localizedDescription))
        }
        let (status, problem) = answer
        var result: ServerDeleteResult
        switch status {
        case 200, 204: result = .deleted
        case 404, 410: result = .alreadyGone
        default: return ServerDeleteOutcome(result: .failed(problem.isEmpty ? "HTTP \(status)" : problem))
        }
        if let f = io.files {
            // the call already gone (a second run) still goes on to its files
            switch await deleteFiles(f, callID: callID, ownerID: ownerID, io: io) {
            case .failure(let r): return ServerDeleteOutcome(result: .failed(r.why))
            case .success(let n): if n > 0 { result = .deleted }
            }
        }
        let write = await withCheckedContinuation { (k: CheckedContinuation<ServerStateWrite, Never>) in
            CallSync.stateQueue.async { k.resume(returning: writeRemoved(path: statePath, callID: callID, status: status)) }
        }
        return ServerDeleteOutcome(result: result, state: write)
    }

    // MARK: PB-361: the call's files in a project kept on the server

    /// One object of `GET /v1/objects` (contract `ObjectMeta`), the fields the match needs.
    public struct ObjectRow: Equatable, Sendable {
        public var objectID: String
        public var ownerID: String
        public var callID: String
        public var relPath: String
        public var state: String
        public init(objectID: String, ownerID: String, callID: String, relPath: String, state: String) {
            self.objectID = objectID; self.ownerID = ownerID; self.callID = callID; self.relPath = relPath; self.state = state
        }
    }

    /// `GET /v1/objects` of one project, every revision (`current_only=false`), one page.
    public static func objectsListPath(projectID: String, cursor: String?) -> String {
        var allowed = CharacterSet.alphanumerics; allowed.insert(charactersIn: "-._~")
        var p = "/v1/objects?project_id=" + projectID + "&current_only=false&limit=500"
        if let c = cursor, !c.isEmpty { p += "&cursor=" + (c.addingPercentEncoding(withAllowedCharacters: allowed) ?? "") }
        return p
    }

    /// One `ObjectList` page: its rows and `next_cursor` (nil at the end). nil for a body that is not one.
    public static func objectRows(_ d: Data) -> (rows: [ObjectRow], next: String?)? {
        guard let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let items = o["items"] as? [Any] else { return nil }
        let rows: [ObjectRow] = items.compactMap { x in
            guard let e = x as? [String: Any], let id = e["object_id"] as? String else { return nil }
            return ObjectRow(objectID: id, ownerID: e["owner_id"] as? String ?? "", callID: e["call_id"] as? String ?? "",
                             relPath: e["rel_path"] as? String ?? "", state: e["state"] as? String ?? "")
        }
        let next = (o["next_cursor"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        return (rows, next)
    }

    /// The revisions to delete: the person's own (`owner_id`), not deleted yet, marked with this call's id or at a path
    /// of this call. A colleague's object at the same path in a team project is never touched.
    public static func callRows(_ rows: [ObjectRow], files: ServerCallFiles, callID: String, ownerID: String) -> [ObjectRow] {
        guard !ownerID.isEmpty else { return [] }
        return rows.filter { r in
            guard CallOwner.same(r.ownerID, ownerID), r.state != "deleted" else { return false }
            if !callID.isEmpty && r.callID.lowercased() == callID.lowercased() { return true }
            return files.owns(r.relPath)
        }
    }

    /// Every page of the project's listing. A failed page, a body that is not a list, a cursor seen before or more than
    /// `maxPages` pages: the listing is not whole, which is a failure.
    static func listAll(projectID: String, f: FilesIO, io: IO) async -> Result<[ObjectRow], Refusal> {
        var out: [ObjectRow] = [], cursor: String?, seen = Set<String>()
        for _ in 0..<maxPages {
            guard !io.abandoned() else { return .failure(Refusal(timedOut)) }
            let answer: (Int, Data)
            do { answer = try await f.readObjects(objectsListPath(projectID: projectID, cursor: cursor)) } catch {
                return .failure(Refusal(error.localizedDescription))
            }
            guard answer.0 == 200, let page = objectRows(answer.1) else { return .failure(Refusal(listIncomplete)) }
            out += page.rows
            guard let next = page.next else { return .success(out) }
            guard seen.insert(next).inserted else { return .failure(Refusal(listIncomplete)) }
            cursor = next
        }
        return .failure(Refusal(listIncomplete))
    }

    /// Lists the project, deletes each revision of the call (204 deleted; 404 and 410 already gone), then lists again: a
    /// match still there is a failure. Returns how many revisions this run deleted.
    static func deleteFiles(_ f: FilesIO, callID: String, ownerID: String, io: IO) async -> Result<Int, Refusal> {
        guard !ownerID.isEmpty else { return .failure(Refusal(signedOut)) }
        let projectID: String
        do { projectID = try await f.serverProject() } catch { return .failure(Refusal(error.localizedDescription)) }
        guard RemoteOpen.safeID(projectID) else { return .failure(Refusal(noProject)) }
        var deleted = 0
        for pass in 0..<2 {
            let rows: [ObjectRow]
            switch await listAll(projectID: projectID, f: f, io: io) {
            case .failure(let r): return .failure(r)
            case .success(let all): rows = callRows(all, files: f.files, callID: callID, ownerID: ownerID)
            }
            if rows.isEmpty { return .success(deleted) }
            if pass == 1 { return .failure(Refusal(filesLeft)) }
            for r in rows {
                guard !io.abandoned() else { return .failure(Refusal(timedOut)) }
                guard let path = RemoteOpen.metaPath(r.objectID) else { return .failure(Refusal(filesLeft)) }
                let status: Int
                do { status = try await io.send(path).0 } catch { return .failure(Refusal(error.localizedDescription)) }
                switch status {
                case 200, 204: deleted += 1
                case 404, 410: break
                default: return .failure(Refusal(filesLeft))
                }
            }
        }
        return .failure(Refusal(filesLeft))
    }

    /// Writes `removed` into the call's state file when it is there and still names `callID`, through `CallSync.commit`
    /// (the PM's latest Private and Don't sync kept). A missing file is never created. Call on `CallSync.stateQueue`.
    public static func writeRemoved(path: String, callID: String, status: Int) -> ServerStateWrite {
        guard !path.isEmpty else { return .notThere }
        let st: CallSync.State
        switch CallSync.State.read(path) {
        case .missing: return .notThere
        case .failed: return .failed
        case .state(let s): st = s
        }
        guard st.callID == callID else { return .unchanged }
        let (next, _) = CallSync.afterDelete(st, status: status)
        guard let saved = CallSync.commit(next, path: path, started: st).saved else { return .failed }
        return .written(saved)
    }
}
