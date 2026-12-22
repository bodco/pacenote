import Foundation

/// 0.34.2: whose call is it, on a Mac (or a PC, livetips_m0.call_sync) where more than one Pacenote account signs in.
///
/// The server keeps a call per owner and client call id, so a call sent by a second account does not update the first
/// one's copy: it makes a new call of the second account. The sync state did not say who a call belongs to, so after a
/// change of account the launch sweep sent the calls of the last 30 days again as the new account's own.
///
/// The rule: the account signed in when a call ends owns it (`CallSync.State.ownerID`), and only that account syncs it.
/// A state from before has no owner. With one account ever used here the call is that account's. With several, a call
/// that is on the server is asked for (`GET /v1/calls/{id}`, `owner_id`), and one that cannot be told is held until the
/// person presses "Sync now" on its page.
public enum CallOwner {
    public enum Verdict: Equatable {
        case mine
        case other
        case ask        // no owner kept, the call has a server id: the server knows
        case unknown    // no owner kept and nothing to ask: held, "Sync now" claims it
        case signedOut  // who is signed in is not known yet: the next sync decides
    }

    /// An account id for comparing: the token has it without dashes, /v1/me with them.
    public static func norm(_ id: String) -> String { id.lowercased().filter { $0 != "-" } }

    public static func same(_ a: String, _ b: String) -> Bool { !norm(a).isEmpty && norm(a) == norm(b) }

    /// `soleAccount`: no other account ever signed in or synced on this computer.
    public static func verdict(ownerID: String, callID: String, me: String, soleAccount: Bool) -> Verdict {
        guard !norm(me).isEmpty else { return .signedOut }
        if !norm(ownerID).isEmpty { return same(ownerID, me) ? .mine : .other }
        if soleAccount { return .mine }
        return callID.isEmpty ? .unknown : .ask
    }

    public enum Answer: Equatable { case owner(String), notVisible, tryLater }

    /// The answer to `GET /v1/calls/{id}`: its owner; not visible to this account (404, 410); anything else waits.
    public static func answer(status: Int, body: Data) -> Answer {
        if status == 404 || status == 410 { return .notVisible }
        guard status == 200, let o = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any],
              let id = o["owner_id"] as? String, !norm(id).isEmpty else { return .tryLater }
        return .owner(id.lowercased())
    }

    /// Is `me` the only account of this computer? `accounts`: the ids that signed in (KeyScope.candidates); `emails`:
    /// the accounts that registered projects for the sync (the keys of server-projects.json, "<email>|...").
    public static func sole(me: String, email: String, accounts: [String], projectKeys: [String]) -> Bool {
        let mail = email.lowercased()
        let mails = projectKeys.compactMap { $0.split(separator: "|", omittingEmptySubsequences: false).first.map { $0.lowercased() } }
        return accounts.allSatisfy { norm($0).isEmpty || same($0, me) } && mails.allSatisfy { $0.isEmpty || $0 == mail }
    }

    /// "My calls" on Home: a call known to be another account's is not listed while signed in. An unknown owner stays.
    public static func listed(ownerID: String?, me: String) -> Bool {
        guard let o = ownerID, !norm(o).isEmpty, !norm(me).isEmpty else { return true }
        return same(o, me)
    }
}
