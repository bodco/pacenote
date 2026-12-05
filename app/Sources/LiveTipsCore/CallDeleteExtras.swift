import Foundation

// PB-6 "Delete a call everywhere", T8: the pages and activities made from the call (owner decision D2; spec
// docs/specs/PB-6-delete-call-everywhere.md, 4.1 Extras, 4.2, 4.3). Pure logic over what the caller read off the main
// thread: `.notion.json` (the decision and risk pages decision_notion and risk_notion made) and `.crm-log.json` (what
// Pacenote created in HubSpot). Listed by name, default keep, one box per system. Nothing here writes or calls the
// network; T9 deletes them (CallDeleteExtrasRun.swift) and adds their ledger marks (CallDeleteStore.swift).

/// A system whose extras can be deleted with the call. Raw values go into the plan and the retry journal.
public enum ExtraSystem: String, Codable, CaseIterable, Sendable {
    case notion, hubspot
}

/// One page or activity made from the call. Copied into the retry journal at confirm time (ids, names, portal and
/// revision, never transcript text), so Retry never reads the sidecars that Local may have trashed.
public struct DeleteExtra: Codable, Equatable, Sendable {
    public var system: ExtraSystem
    /// Notion: `decisions`, `risks`. HubSpot: `tasks`, `notes`, `meetings`, `contacts`.
    public var type: String
    public var id: String
    /// Notion: the item text as `.notion.json` keys it. HubSpot: the log line's label; "" for a line written before
    /// the label (and always for a note), shown by `type` and `at`.
    public var name: String
    public var url: String
    /// HubSpot: the portal the object was written to and HubSpot's `updatedAt` from that write (T9 checks both).
    public var portal: String
    public var revision: String
    /// HubSpot: when the log line was written.
    public var at: Date?
    public var reachable: Bool
    public var why: DeleteWhy?
    public var enabled: Bool { reachable }

    public init(system: ExtraSystem, type: String, id: String, name: String, url: String = "", portal: String = "",
                revision: String = "", at: Date? = nil, reachable: Bool = true, why: DeleteWhy? = nil) {
        self.system = system; self.type = type; self.id = id; self.name = name; self.url = url; self.portal = portal
        self.revision = revision; self.at = at; self.reachable = reachable; self.why = why
    }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        system = try c.decode(ExtraSystem.self, forKey: .system)
        type = c.lenient(.type, "")
        id = c.lenient(.id, "")
        name = c.lenient(.name, "")
        url = c.lenient(.url, "")
        portal = c.lenient(.portal, "")
        revision = c.lenient(.revision, "")
        at = (try? c.decodeIfPresent(Date.self, forKey: .at)) ?? nil
        reachable = c.lenient(.reachable, false)
        why = (try? c.decodeIfPresent(DeleteWhy.self, forKey: .why)) ?? nil
    }
}

/// The "Made from this call" block of one system: a box ("Also delete what this call made in …"), off by default,
/// and the items under it. Listed when it has items, or (HubSpot) when the sync log cannot be read.
public struct DeleteExtrasGroup: Equatable, Sendable {
    public var system: ExtraSystem
    public var items: [DeleteExtra]
    /// Why the whole box cannot be ticked: not connected, the connected portal unknown, or the log unreadable.
    public var why: DeleteWhy?
    /// Default keep (owner decision D2).
    public var defaultOn: Bool { false }
    /// The box can be ticked: the system is reachable and at least one item can be deleted.
    public var enabled: Bool { why == nil && items.contains(where: \.enabled) }
}

extension CallDelete {
    /// Extras go before their parent place (4.3 step 3): HubSpot's before Notion's.
    public static let extrasOrder: [ExtraSystem] = [.hubspot, .notion]

    /// The Notion kinds that are extras. Notion tasks are not (the register cannot tell a page Pacenote made from a
    /// task it linked; follow-up F4).
    public static let notionExtraTypes = ["decisions", "risks"]
    /// The HubSpot objects that are extras. The Call is the `hubspot` place; deals, companies, leads and the Email stay.
    public static let hubspotExtraTypes = ["tasks", "notes", "meetings", "contacts"]

    /// Spec 4.4 fallback: when logging the Call or a note against a contact moves its `updatedAt`, every contact reads
    /// as changed, so contacts are listed disabled (`extraContactByHand`, Open in HubSpot, delete by hand) instead of
    /// dropping the revision check. NOT VERIFIED on a test portal (T9 had no test portal); T10a and QA close it and
    /// turn this on if `updatedAt` moves. Off is still safe: a moved revision gives a failed "changed" row, never a delete.
    public static let contactsByHand = false

    /// The decision and risk pages of `.notion.json` (`{kind: {key: {id, url}}}`), by kind then name. A missing or
    /// damaged file lists nothing.
    public static func notionExtras(_ data: Data?) -> [DeleteExtra] {
        guard let data, let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return [] }
        var out: [DeleteExtra] = []
        for kind in notionExtraTypes {
            guard let items = o[kind] as? [String: Any] else { continue }
            for key in items.keys.sorted() {
                let v = items[key] as? [String: Any] ?? [:]
                out.append(DeleteExtra(system: .notion, type: kind, id: v["id"] as? String ?? "", name: key, url: v["url"] as? String ?? ""))
            }
        }
        return out
    }

    /// What Pacenote created in HubSpot for this call, from its sync log: the latest `create` line per object that is
    /// `ok` and not `undone`, of `hubspotExtraTypes` only. Only the create line's own `undone` counts: an `undo` line
    /// can belong to a later update of the same object (the object is still there). Updates (a deal, a contact's
    /// fields, a Meeting the PM picked) are never listed: Pacenote did not make that object.
    /// Each item carries its page in HubSpot (`hubspotURL`), built from the item's own portal; `region` is the data
    /// region of `connected` (the connected portal) and is used only for items of that portal.
    public static func hubspotExtras(_ log: [CRMSyncEntry], connected: String = "", region: String = "") -> [DeleteExtra] {
        func key(_ e: CRMSyncEntry) -> String { e.object + "/" + e.hubspotId }
        var latest: [String: CRMSyncEntry] = [:], order: [String] = []
        for e in log where hubspotExtraTypes.contains(e.object) && e.action == "create" && e.ok {
            let k = key(e)
            if let old = latest[k] { if e.at >= old.at { latest[k] = e } } else { latest[k] = e; order.append(k) }
        }
        return order.compactMap { k -> DeleteExtra? in
            guard let e = latest[k], !e.undone else { return nil }
            let url = hubspotURL(type: e.object, portal: e.portal, region: e.portal == connected ? region : "", id: e.hubspotId)
            return DeleteExtra(system: .hubspot, type: e.object, id: e.hubspotId, name: e.object == "notes" ? "" : e.label,
                               url: url, portal: e.portal, revision: e.revision, at: e.at)
        }
    }

    /// PB-6 T10a fix round 2 (spec 4.1, 4.2, 4.4): the page of a HubSpot item, for Open in HubSpot. Tasks use the task
    /// view (`CRMTasks.url`); contacts, notes and meetings their record page (object types 0-1, 0-46, 0-47). The EU
    /// data region has its own app host. "" with no portal or id. The note and meeting pages are NOT VERIFIED on a
    /// test portal (QA).
    public static func hubspotURL(type: String, portal: String, region: String, id: String) -> String {
        guard !portal.isEmpty, !id.isEmpty else { return "" }
        if type == "tasks" { return CRMTasks.url(portal: portal, region: region, id: id) }
        guard let object = ["contacts": "0-1", "notes": "0-46", "meetings": "0-47"][type] else { return "" }
        let host = region.lowercased().hasPrefix("eu") ? "app-eu1.hubspot.com" : "app.hubspot.com"
        return "https://\(host)/contacts/\(portal)/record/\(object)/\(id)"
    }

    /// The "Made from this call" groups, Notion then HubSpot, each only when it has something to show.
    /// - Notion: connected; an entry with an empty id is disabled.
    /// - HubSpot: connected and the connected portal known; an item of another portal (or with no id) is disabled;
    ///   an unreadable log is a disabled group with no items, never an empty list.
    /// The groups do not depend on the call page or the Call place: each can go without the other.
    /// - Contacts with `contactsByHand`: listed disabled, never in the journal.
    public static func extras(_ f: DeleteFacts, contactsByHand byHand: Bool = CallDelete.contactsByHand) -> [DeleteExtrasGroup] {
        var out: [DeleteExtrasGroup] = []
        if !f.notionExtras.isEmpty {
            let items = f.notionExtras.map { x -> DeleteExtra in
                var x = x
                x.why = x.id.isEmpty ? .extraNoID : nil; x.reachable = x.why == nil
                return x
            }
            out.append(DeleteExtrasGroup(system: .notion, items: items, why: f.notionConnected ? nil : .notionNotConnected))
        }
        guard let log = f.hubspotLog else {
            out.append(DeleteExtrasGroup(system: .hubspot, items: [], why: .extrasLogUnreadable))
            return out
        }
        let found = hubspotExtras(log, connected: f.hubspotPortal, region: f.hubspotRegion)
        if !found.isEmpty {
            let items = found.map { x -> DeleteExtra in
                var x = x
                x.why = x.id.isEmpty ? .extraNoID : (x.portal.isEmpty || x.portal != f.hubspotPortal ? .extraOtherPortal : nil)
                if x.why == nil, byHand, x.type == "contacts" { x.why = .extraContactByHand }
                x.reachable = x.why == nil
                return x
            }
            let why: DeleteWhy? = !f.hubspotConnected ? .hubspotNotConnected : (f.hubspotPortal.isEmpty ? .hubspotPortal : nil)
            out.append(DeleteExtrasGroup(system: .hubspot, items: items, why: why))
        }
        return out
    }

    /// One tick or untick of a system's extras box. A box that cannot be ticked does not change; the places stay.
    public static func toggleExtras(_ s: DeleteSelection, _ system: ExtraSystem, on: Bool, groups: [DeleteExtrasGroup]) -> DeleteSelection {
        let enabled = enabledExtras(groups)
        guard enabled.contains(system) else { return s }
        var x = s.extras.intersection(enabled)
        if on { x.insert(system) } else { x.remove(system) }
        return DeleteSelection(chosen: s.chosen, extras: x)
    }

    /// The journal's copy of the extras at confirm time: the enabled items of the ticked systems that can be ticked.
    public static func journalExtras(_ s: DeleteSelection, groups: [DeleteExtrasGroup]) -> [DeleteExtra] {
        let x = s.extras.intersection(enabledExtras(groups))
        return extrasOrder.filter(x.contains).flatMap { sys in groups.filter { $0.system == sys }.flatMap { $0.items.filter(\.enabled) } }
    }

    static func enabledExtras(_ groups: [DeleteExtrasGroup]) -> Set<ExtraSystem> {
        Set(groups.filter(\.enabled).map(\.system))
    }

    /// T9: an item's name in the journal's results: "system/type/id".
    public static func extraKey(_ x: DeleteExtra) -> String { x.system.rawValue + "/" + x.type + "/" + x.id }
}
