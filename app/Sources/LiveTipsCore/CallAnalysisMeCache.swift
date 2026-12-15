import Foundation

/// PB-15 A13 (spec docs/specs/PB-15-call-analysis-presets.md, 7.4): the last `/v1/me` as call analysis needs it, so an
/// offline Mac resolves a call's preset and the Decision 6 (a) default with the last known values instead of falling to
/// `regular_fallback`. Trimmed on purpose: the person's id, the default organization and, per organization, its id, kind
/// and `analysis` block; no name, email or any other organization policy, so the rest of the app never runs on it.
/// Bound to the person: used only with a session of the same user id (never signed out, locked or for another
/// account). The app keeps it at `<app root>/state/me-analysis.json`, writes it after each good `/v1/me` and removes it
/// at sign-out. Checked by CoreChecks callAnalysisMeBlockPB15.
public enum CallAnalysisMeCache {
    public static let file = "me-analysis.json"
    static let version = 1

    /// The cache of a `/v1/me`; nil without the person's id (nothing to bind it to).
    public static func encode(_ me: PacenoteServer.Me) -> Data? {
        guard !me.userID.isEmpty else { return nil }
        let orgs: [[String: Any]] = me.orgs.map { o in
            ["id": o.id, "kind": o.kind, "analysis": o.analysis.map { $0.json as Any } ?? NSNull()]
        }
        let o: [String: Any] = ["v": version, "user_id": me.userID, "default_org_id": me.defaultOrgID, "organizations": orgs]
        return try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])
    }

    /// The cached `/v1/me` of `userID`; nil when missing, unreadable, of another version or of another person.
    public static func decode(_ data: Data?, userID: String) -> PacenoteServer.Me? {
        guard let data, !userID.isEmpty, let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              (o["v"] as? Int) == version, let uid = o["user_id"] as? String, !uid.isEmpty,
              uid.lowercased() == userID.lowercased() else { return nil }
        let orgs = ((o["organizations"] as? [[String: Any]]) ?? []).map { g -> [String: Any] in
            ["id": g["id"] ?? "", "kind": g["kind"] ?? "", "analysis": g["analysis"] ?? NSNull()]
        }
        return PacenoteServer.me(["user": ["id": uid, "email": ""], "default_org_id": (o["default_org_id"] as? String) ?? "",
                                  "organizations": orgs])
    }

    /// The `/v1/me` call analysis uses: the live one, else the cache of the person signed in now.
    public static func pick(live: PacenoteServer.Me?, cached: PacenoteServer.Me?, sessionUserID: String?) -> PacenoteServer.Me? {
        if let live { return live }
        guard let uid = sessionUserID, !uid.isEmpty, let c = cached, c.userID.lowercased() == uid.lowercased() else { return nil }
        return c
    }
}
