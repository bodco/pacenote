import Foundation

// PB-6 "Delete a call everywhere", T9: the pages and activities made from the call are deleted (owner decision D2; spec
// docs/specs/PB-6-delete-call-everywhere.md, 4.4 Extras). Pure logic over an injected transport or connector, so the
// CoreChecks drive it with fakes; the app's adapter (LiveTips/CallDeleteExtrasStep.swift) hands it Notion and HubSpot.
// Ids come from the journal's copy only (`DeleteIDs.extras`), never from the sidecars.
// - Notion decision and risk pages: the `ownPage` rules (Pacenote made every page of `.notion.json`): GET first, in
//   trash or archived is `alreadyGone`, a live page gets PATCH {"in_trash": true}; a 404 is `failed`, never gone.
// - HubSpot tasks, notes, contacts and a Meeting Pacenote created: `CRMPortal.verify` against the item's portal first
//   (a mismatch sends no DELETE); tasks, notes and contacts must still carry the logged revision (`CRMSyncLog.guardUndo`
//   without its time window); a Meeting is deleted on the portal check alone, as Undo does; a 404 after the portal
//   check is `alreadyGone`.
// After a delete the adapter takes the entry out of `.notion.json` and marks the log lines undone (both only while the
// file is still there), so a later run neither reuses a dead page nor lists the item again.

public enum CallDeleteExtrasRun {
    /// Failure reasons (English; the result sheet maps `changed` to `call.delete.extras.changed`, T10a).
    public static let changed = "changed in HubSpot since Pacenote wrote it"
    public static let badItem = "not an item Pacenote can delete"
    public static let noIDs = "no id recorded for this item"
    public static let noPortal = "the HubSpot portal of this item is not known"

    /// One Notion decision or risk page.
    public static func notion(_ x: DeleteExtra, transport t: NotionDeleteTransport) -> DeleteStepResult {
        guard x.system == .notion, CallDelete.notionExtraTypes.contains(x.type) else { return .failed(badItem) }
        let id = CallDelete.notionID(x.id)
        // only a bare page id (dashes allowed) is sent: anything else could change the request path
        guard !id.isEmpty, id == x.id.replacingOccurrences(of: "-", with: "").lowercased() else { return .failed(noIDs) }
        return CallDeleteNotion.item(t, get: "/pages/\(id)", write: ("PATCH", "/pages/\(id)", ["in_trash": true]), parent: nil)
    }

    /// The HubSpot items of one call, one after another; `abandoned` is asked before each, so an adapter that stopped
    /// waiting makes the rest send nothing.
    public static func hubspot(_ items: [DeleteExtra], connector c: CRMConnector,
                               abandoned: @escaping @Sendable () -> Bool = { false }) async -> [DeleteStepResult] {
        var out: [DeleteStepResult] = []
        for x in items {
            if abandoned() { out.append(.failed(CallDeleteHubSpot.timedOut)); continue }
            out.append(await hubspot(x, connector: c))
        }
        return out
    }

    /// One HubSpot item.
    public static func hubspot(_ x: DeleteExtra, connector c: CRMConnector) async -> DeleteStepResult {
        guard x.system == .hubspot, CallDelete.hubspotExtraTypes.contains(x.type) else { return .failed(badItem) }
        guard CallDeleteHubSpot.isObjectID(x.id) else { return .failed(noIDs) }
        guard !x.portal.isEmpty else { return .failed(noPortal) }
        do {
            try await CRMPortal.verify(link: x.portal, connector: c)
            if x.type != "meetings" {
                // Undo's rule without its window: nobody changed the object since Pacenote wrote it
                do {
                    try await CRMSyncLog.guardUndo(type: x.type, id: x.id, revision: x.revision, deadline: .distantFuture, connector: c)
                } catch let e as CRMError where e.code == 404 {
                    return .alreadyGone
                } catch let e as CRMError where e.code == CRMSyncLog.changedCode && e.scope == "undo" {
                    return .failed(changed)
                }
            }
            do {
                try await c.delete(type: x.type, id: x.id)
            } catch let e as CRMError where e.code == 404 {
                return .alreadyGone
            }
            return .deleted
        } catch let e as CRMError {
            return .failed(e.message.isEmpty ? "HTTP \(e.code)" : e.message)
        } catch {
            return .failed(error.localizedDescription)
        }
    }

    /// `.notion.json` without the entries of this page in this kind; nil when nothing changes or it cannot be read.
    public static func removingNotionLink(_ data: Data, type: String, id: String) -> Data? {
        let target = CallDelete.notionID(id)
        guard !target.isEmpty, var o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              var items = o[type] as? [String: Any] else { return nil }
        let drop = items.filter { CallDelete.notionID(($0.value as? [String: Any])?["id"] as? String ?? "") == target }.map(\.key)
        guard !drop.isEmpty else { return nil }
        for k in drop { items[k] = nil }
        o[type] = items
        return try? JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted, .sortedKeys])
    }

    /// Takes the page out of the call's `.notion.json`, only when the file is there (one in the Trash is never made
    /// again). Off the main thread. false when nothing was written.
    @discardableResult
    public static func dropNotionLink(path: String, type: String, id: String) -> Bool {
        guard FileManager.default.fileExists(atPath: path), let d = FileManager.default.contents(atPath: path),
              let out = removingNotionLink(d, type: type, id: id) else { return false }
        return (try? out.write(to: URL(fileURLWithPath: path), options: .atomic)) != nil
    }
}

extension CRMSyncLog {
    /// PB-6 T9: an object deleted with the call: every good write of it is marked undone (it is gone, so none can be
    /// undone and the create line no longer lists it as an extra). No line is added; other objects stay.
    public static func markGone(_ log: [CRMSyncEntry], object: String, hubspotId: String) -> [CRMSyncEntry] {
        log.map { e in
            var e = e
            if e.object == object && e.hubspotId == hubspotId && e.ok && e.action != "undo" { e.undone = true }
            return e
        }
    }

    /// The same on disk, only when the call's log is there and can be read (one in the Trash is never made again, an
    /// unreadable one is left as it is). Off the main thread.
    @discardableResult
    public static func recordGone(object: String, hubspotId: String, stem: String) -> Bool {
        let p = path(stem: stem)
        guard FileManager.default.fileExists(atPath: p), let old = read(path: p) else { return false }
        return save(markGone(old, object: object, hubspotId: hubspotId), path: p)
    }
}
