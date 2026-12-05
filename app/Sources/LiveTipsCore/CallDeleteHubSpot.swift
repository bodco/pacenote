import Foundation

// PB-6 "Delete a call everywhere", T7b: the HubSpot place (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 HubSpot).
// Pure logic over an injected connector, so the CoreChecks drive it with a fake transport; the app's adapter
// (LiveTips/CallDeleteHubSpotStep.swift) hands it the connector of the HubSpot key.
// - In the call's `CRMCallQueue` turn (the HubSpot call key of `.crm.json`, the key Auto, Apply and Relink use), so the
//   delete never runs while a write of the same Call waits for HubSpot.
// - `CRMPortal.verify` against the journal's portal first: a link from another portal (or none) sends no DELETE.
// - DELETE /crm/v3/objects/calls/{id}. A 404 is `alreadyGone` only after one search by `hs_call_external_id` also
//   finds no Call (the reconcile path of `upsertCall` can leave the Call under another id); a Call found that way is
//   deleted too. With no stored id, the search finds the Call. A search that fails is `failed`, never gone.
// - Without the HubSpot call key nothing can be searched, so a 404 is `failed`, never gone.
// Nothing from the transcript is sent: ids only.

/// The search `upsertCall` uses: the HubSpot Call with `hs_call_external_id = pacenote:<key>`, nil when none.
public protocol CRMCallFinder {
    func findCallID(key: String) async throws -> String?
}

extension HubSpotConnector: CRMCallFinder {
    public func findCallID(key: String) async throws -> String? { try await findCall(key) }
}

public enum CallDeleteHubSpot {
    /// The step's failure reasons (English, the result sheet shows them as they are; strings come in T10a and T10b).
    public static let notConnected = "HubSpot is not connected"
    public static let noIDs = "no HubSpot ids recorded for this call"
    public static let noPortal = "the HubSpot portal of this call is not known"
    public static let noKey = "HubSpot answered 404 and the call cannot be searched by its Pacenote id"
    public static let timedOut = "HubSpot did not answer in time"
    public static let badAnswer = "unexpected answer from HubSpot"

    /// The HubSpot part of the journal (`DeleteIDs`), copied from `.crm.json` when the PM confirms. Only digits are
    /// kept as a Call id (a HubSpot object id); anything else is left empty and never put in a path.
    public static func journalIDs(_ ids: DeleteIDs, callId: String, portalId: String, callKey: String) -> DeleteIDs {
        var out = ids
        out.hubspotCallID = isObjectID(callId) ? callId : ""
        out.hubspotPortalID = portalId.trimmingCharacters(in: .whitespaces)
        out.hubspotCallKey = callKey.trimmingCharacters(in: .whitespaces)
        return out
    }

    /// A HubSpot object id: digits only, so it can never change the request path.
    public static func isObjectID(_ s: String) -> Bool { !s.isEmpty && s.allSatisfy { $0.isASCII && $0.isNumber } }

    /// The step itself. `abandoned` is asked when the turn comes and before every DELETE: an adapter that stopped
    /// waiting (a timeout) makes the late turn send nothing. `gone` hears each Call id that is deleted or found gone,
    /// inside the turn, so the app clears the stored id before the next write of the call reads it.
    public static func run(ids: DeleteIDs, connector c: CRMConnector & CRMCallFinder, queue: CRMCallQueue = .shared,
                           abandoned: @escaping @Sendable () -> Bool = { false },
                           gone: @escaping (String) -> Void = { _ in }) async -> DeleteStepResult {
        let portal = ids.hubspotPortalID, key = ids.hubspotCallKey
        let stored = isObjectID(ids.hubspotCallID) ? ids.hubspotCallID : ""
        guard !portal.isEmpty else { return .failed(noPortal) }
        guard !stored.isEmpty || !key.isEmpty else { return .failed(noIDs) }
        let turn = key.isEmpty ? "calls/" + stored : key
        do {
            return try await queue.run(turn) { () async throws -> DeleteStepResult in
                guard !abandoned() else { return .failed(timedOut) }
                try await CRMPortal.verify(link: portal, connector: c)
                if !stored.isEmpty {
                    guard !abandoned() else { return .failed(timedOut) }
                    do {
                        try await c.delete(type: "calls", id: stored)
                        gone(stored)
                        return .deleted
                    } catch let e as CRMError where e.code == 404 {
                        guard !key.isEmpty else { return .failed(noKey) }
                    }
                }
                // no stored id, or a 404 for it: one search by the Pacenote call id
                let hit = try await c.findCallID(key: key)
                if let hit, !isObjectID(hit) { return .failed(badAnswer) }
                // nothing found, or the search still lists the id that just answered 404 (its index lags a delete)
                guard let found = hit, found != stored else {
                    if !stored.isEmpty { gone(stored) }
                    return .alreadyGone
                }
                guard !abandoned() else { return .failed(timedOut) }
                do {
                    try await c.delete(type: "calls", id: found)
                } catch let e as CRMError where e.code == 404 {
                    if !stored.isEmpty { gone(stored) }
                    gone(found)
                    return .alreadyGone
                }
                if !stored.isEmpty { gone(stored) }
                gone(found)
                return .deleted
            }
        } catch let e as CRMError {
            return .failed(e.message.isEmpty ? "HTTP \(e.code)" : e.message)
        } catch {
            return .failed(error.localizedDescription)
        }
    }
}
