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
        public init(claimCall: @escaping () async -> Bool, release: @escaping () async -> Void,
                    me: @escaping () async -> PacenoteServer.Me?, send: @escaping (String) async throws -> (Int, String),
                    abandoned: @escaping () -> Bool = { false }) {
            self.claimCall = claimCall; self.release = release; self.me = me; self.send = send; self.abandoned = abandoned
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
        guard !io.abandoned() else { return ServerDeleteOutcome(result: .failed(timedOut)) }
        let answer: (Int, String)
        do {
            answer = try await io.send(p)
        } catch {
            return ServerDeleteOutcome(result: .failed(error.localizedDescription))
        }
        let (status, problem) = answer
        let result: ServerDeleteResult
        switch status {
        case 200, 204: result = .deleted
        case 404, 410: result = .alreadyGone
        default: return ServerDeleteOutcome(result: .failed(problem.isEmpty ? "HTTP \(status)" : problem))
        }
        let write = await withCheckedContinuation { (k: CheckedContinuation<ServerStateWrite, Never>) in
            CallSync.stateQueue.async { k.resume(returning: writeRemoved(path: statePath, callID: callID, status: status)) }
        }
        return ServerDeleteOutcome(result: result, state: write)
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
