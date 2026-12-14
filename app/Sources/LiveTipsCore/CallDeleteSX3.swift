import Foundation

// PB-122 app-T10 (SX3, spec 4.5, PB-6 interplay): delete, export and retention when the server holds the only copy (M2)
// or the copy on this Mac follows the server (M3). Pure: no file, no network, nothing shown while the flag `sx3` is off
// (every project then acts as M1, `CallSync.mode(of:flagOn:)`).

/// What an M2 or M3 delete dialog asks first (spec 4.5). Nothing is deleted until the person picks Delete everywhere.
public enum SX3DeleteChoice: String, Equatable, Sendable {
    /// The default: go to Export and delete nothing.
    case exportFirst
    case deleteEverywhere
}

public enum SX3Delete {
    /// Whether a delete dialog in `mode` asks "Export first" or "Delete everywhere" before anything runs: M2 and M3.
    public static func needsChoice(_ mode: StorageMode) -> Bool { mode.onServer }

    /// Whether a delete may run: always in M1 (PB-6 as before), in M2 and M3 only after Delete everywhere.
    public static func mayRun(_ mode: StorageMode, choice: SX3DeleteChoice?) -> Bool {
        !needsChoice(mode) || choice == .deleteEverywhere
    }

    /// Settings > Account > "Delete server data": with the flag on the server may hold the only copy of any project
    /// (also one kept from another Mac), so the same choice comes first.
    public static func accountNeedsChoice(flagOn: Bool) -> Bool { flagOn }
}

/// Spec 4.5, decision 11: recordings expire after `retention_days`; the owner sees an in-app notice 14 days before, with
/// Export. Read from `GET /v1/objects` (contract section 5, `ObjectList`): only the person's own, confirmed, current
/// recordings with an `expires_at` count.
public enum SX3Retention {
    public static let noticeDays = 14
    /// Pages followed per project at most; a longer list is cut and the notice still shows what was read.
    public static let maxPages = 200

    /// `GET /v1/objects` for one project's recordings, one page. The cursor is the server's, sent back encoded.
    public static func listPath(projectID: String, cursor: String?) -> String {
        var allowed = CharacterSet.alphanumerics; allowed.insert(charactersIn: "-._~")
        func enc(_ s: String) -> String { s.addingPercentEncoding(withAllowedCharacters: allowed) ?? "" }
        var p = "/v1/objects?project_id=" + enc(projectID) + "&kind=recording&current_only=true&limit=500"
        if let c = cursor, !c.isEmpty { p += "&cursor=" + enc(c) }
        return p
    }

    /// The server ids of `GET /v1/projects` (an array of rows with `id`), each once, in the server's order.
    public static func projectIDs(_ data: Data) -> [String] {
        guard let rows = (try? JSONSerialization.jsonObject(with: data)) as? [[String: Any]] else { return [] }
        var seen = Set<String>(), out: [String] = []
        for r in rows {
            guard let id = r["id"] as? String, !id.isEmpty, seen.insert(id).inserted else { continue }
            out.append(id)
        }
        return out
    }

    /// The expiry dates of one page: `kind == recording`, `owner_id` the person, `state == confirmed`, `current` not
    /// false, `expires_at` readable. A colleague's recording, a deleted one or one without a date never counts.
    public static func expiries(_ page: [String: Any], ownerID: String) -> [Date] {
        guard !ownerID.isEmpty, let items = page["items"] as? [Any] else { return [] }
        return items.compactMap { x in
            guard let o = x as? [String: Any], (o["kind"] as? String) == "recording", (o["owner_id"] as? String) == ownerID,
                  (o["state"] as? String) == "confirmed", (o["current"] as? Bool) != false,
                  let s = o["expires_at"] as? String else { return nil }
            return date(s)
        }
    }

    /// The page's `next_cursor`, nil at the end (also for an empty or odd value).
    public static func nextCursor(_ page: [String: Any]) -> String? {
        guard let c = page["next_cursor"] as? String, !c.isEmpty else { return nil }
        return c
    }

    /// The notice: how many recordings expire within 14 days and in how many days the first one goes (at least 1).
    /// Nil when none does. A date already past is not counted (the server has removed it, or does now).
    public static func notice(_ expiries: [Date], now: Date) -> DeleteText? {
        let window = now.addingTimeInterval(TimeInterval(noticeDays) * 86_400)
        let soon = expiries.filter { $0 > now && $0 <= window }
        guard let first = soon.min() else { return nil }
        let days = max(1, Int((first.timeIntervalSince(now) / 86_400).rounded(.up)))
        return DeleteText("storage.retention.notice", ["n": "\(soon.count)", "days": "\(days)"])
    }

    static func date(_ s: String) -> Date? {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = f.date(from: s) { return d }
        f.formatOptions = [.withInternetDateTime]
        return f.date(from: s)
    }
}

/// The words of an Export result (engine-T12 `ExportResult.missing`): how many recordings expired and are not in the zip.
public enum SX3Export {
    /// `missing`: the `kind` and `reason` of each missing row. Nil when no recording expired.
    public static func missingText(_ missing: [(kind: String, reason: String)]) -> DeleteText? {
        let n = missing.filter { $0.kind == "recording" && $0.reason == "expired" }.count
        return n > 0 ? DeleteText("storage.export.missing", ["n": "\(n)"]) : nil
    }
}
