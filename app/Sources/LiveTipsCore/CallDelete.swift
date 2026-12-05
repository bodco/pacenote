import Foundation

// PB-6 "Delete a call everywhere", T1: the selection model (spec docs/specs/PB-6-delete-call-everywhere.md, 4.1).
// Pure logic: the sheet reads facts about the call, lists the places, keeps the PM's ticks valid and builds the plan.
// Nothing here writes, deletes or calls the network; the executor, the journal and the ledger come in T2.
// The extras of D2 (pages and activities made from the call) are listed in CallDeleteExtras.swift (T8); T9 runs them.

/// A place where a call can have a copy. The raw values are written into the retry journal and the ledger (T2).
/// Google Drive is not a place in this version (owner decision D3, a follow-up).
public enum DeletePlace: String, Codable, CaseIterable, Sendable {
    case pacenote, local, notion, hubspot, server
}

/// What the call's Notion link points at (4.4 Notion). Derived by `CallDelete.notionKind` from the `wrapup_notion`
/// output kept on the record (T3); a call written before that is `unconfirmed` (owner decision D4: Open in Notion only).
public enum NotionKind: String, Codable, CaseIterable, Sendable {
    case ownPage, sectionOnPMPage, unconfirmed
}

/// Why an existing place cannot be deleted now. The sheet maps it to a string and, where it helps, a link (T10a).
public enum DeleteWhy: String, Codable, Sendable {
    case notionUnconfirmed      // call.delete.notionUnconfirmed, with Open in Notion
    case notionNotConnected     // Notion is not connected (Settings)
    case hubspotNotConnected    // HubSpot is not connected (Settings)
    case hubspotPortal          // CRMPortal.verify failed: another portal, or the check could not run
    case serverSignIn           // call.delete.serverSignIn: signed out, or `me` cannot be read
    case serverOtherAccount     // call.delete.serverOtherAccount: the call's organization is not one of `me`'s
    // T8, the extras of D2 (pages and activities made from the call)
    case extrasLogUnreadable    // call.delete.extras.logUnreadable: the call's .crm-log.json cannot be read
    case extraNoID              // an entry with no id: listed, never executed
    case extraOtherPortal       // written to another HubSpot portal than the connected one (or the portal is unknown)
    // T9, spec 4.4 fallback: call.delete.extras.contactByHand, with Open in HubSpot (delete by hand)
    case extraContactByHand
}

/// One row of the sheet. A place is listed when it `exists`; it can be ticked only when it is also `reachable`.
public struct DeleteOption: Equatable, Sendable {
    public var place: DeletePlace
    public var exists: Bool
    public var reachable: Bool
    public var why: DeleteWhy?
    public var defaultOn: Bool
    public var kind: NotionKind?
    public var enabled: Bool { exists && reachable }
    public init(place: DeletePlace, exists: Bool, reachable: Bool, why: DeleteWhy? = nil, defaultOn: Bool, kind: NotionKind? = nil) {
        self.place = place; self.exists = exists; self.reachable = reachable; self.why = why
        self.defaultOn = defaultOn; self.kind = kind
    }
}

/// What the app knows about the call when the sheet opens, gathered off the main thread by the caller.
/// No field is read from disk or the network here.
public struct DeleteFacts: Equatable {
    public var recordExists = false
    /// How many files of this call exist (the file selection by key comes in T5).
    public var localFiles = 0
    /// `Record.notionURL`. Never from `.notion.json`: that file holds decision and risk pages, not the call page.
    public var notionURL = ""
    public var notionConnected = false
    /// nil: the record has no `page_id` and `created` (written before T3), so the page is unconfirmed.
    public var notionKind: NotionKind?
    /// The `callId` from `.crm.json`.
    public var hubspotCallID = ""
    /// The call was logged to HubSpot even though no `callId` is stored (found by `hs_call_external_id`).
    public var hubspotLogged = false
    public var hubspotConnected = false
    /// `CRMPortal.verify` passed for the call's link.
    public var hubspotPortalOK = false
    /// The call's sync state file, nil when there is none.
    public var serverState: CallSync.State?
    /// The signed-in account, nil when signed out or when `me` cannot be read.
    public var me: PacenoteServer.Me?
    // T8, the extras of D2, read off the main thread from the sidecars (`CallDelete.notionExtras` of `.notion.json`,
    // `CRMSyncLog.read` of `.crm-log.json`):
    /// The decision and risk pages of `.notion.json`.
    public var notionExtras: [DeleteExtra] = []
    /// The call's sync log; nil when the file is there but cannot be read (never treated as empty).
    public var hubspotLog: [CRMSyncEntry]? = []
    /// The portal of the connected HubSpot key (`CRMPortal`), "" when not connected or not known.
    public var hubspotPortal = ""
    /// That portal's data region (HubSpot's `dataHostingLocation`), for the Open in HubSpot links; "" when not known.
    public var hubspotRegion = ""
    public init() {}
}

/// The PM's ticks. Build it with `CallDelete.defaults` and change it with `CallDelete.toggle` and
/// `CallDelete.toggleExtras`, which keep it valid. `extras`: the systems whose "Also delete what this call made" box is on.
public struct DeleteSelection: Equatable, Sendable {
    public var chosen: Set<DeletePlace>
    public var extras: Set<ExtraSystem>
    public init(chosen: Set<DeletePlace> = [], extras: Set<ExtraSystem> = []) { self.chosen = chosen; self.extras = extras }
}

/// What will run after the confirm button, in execution order. A plan is data: building it performs nothing.
/// `extras`: the systems whose extras go, in `CallDelete.extrasOrder` (each before its parent place, T9 runs them).
public struct DeletePlan: Codable, Equatable, Sendable {
    public var steps: [DeletePlace]
    public var extras: [ExtraSystem]
    public init(steps: [DeletePlace], extras: [ExtraSystem] = []) { self.steps = steps; self.extras = extras }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        steps = c.places(.steps)
        extras = c.lenient(.extras, [String]()).compactMap(ExtraSystem.init(rawValue:))
    }
    public var isEmpty: Bool { steps.isEmpty && extras.isEmpty }
}

public enum CallDelete {
    /// Remote first, local last, the record at the very end (4.3 step 3), so a failed remote step leaves the call and
    /// its ids in place for Retry. The extras of D2 go before their parent place (T8).
    public static let order: [DeletePlace] = [.hubspot, .notion, .server, .local, .pacenote]

    /// Own data is on by default; the external systems need an explicit tick.
    static let ownData: Set<DeletePlace> = [.pacenote, .local, .server]

    /// The rows of the sheet: only the places where the call exists, in `DeletePlace.allCases` order.
    /// An existing place that cannot be reached is listed disabled with its reason, never hidden.
    public static func options(_ f: DeleteFacts) -> [DeleteOption] {
        DeletePlace.allCases.compactMap { option($0, f) }
    }

    static func option(_ p: DeletePlace, _ f: DeleteFacts) -> DeleteOption? {
        func row(_ why: DeleteWhy?, kind: NotionKind? = nil) -> DeleteOption {
            DeleteOption(place: p, exists: true, reachable: why == nil, why: why,
                         defaultOn: why == nil && ownData.contains(p), kind: kind)
        }
        switch p {
        case .pacenote:
            return f.recordExists ? row(nil) : nil
        case .local:
            return f.localFiles > 0 ? row(nil) : nil
        case .notion:
            guard !f.notionURL.isEmpty else { return nil }
            let kind = f.notionKind ?? .unconfirmed
            // unconfirmed first: connecting Notion would not make the page deletable
            let why: DeleteWhy? = kind == .unconfirmed ? .notionUnconfirmed : (f.notionConnected ? nil : .notionNotConnected)
            return row(why, kind: kind)
        case .hubspot:
            guard !f.hubspotCallID.isEmpty || f.hubspotLogged else { return nil }
            return row(!f.hubspotConnected ? .hubspotNotConnected : (f.hubspotPortalOK ? nil : .hubspotPortal))
        case .server:
            // exists: the pure CallSync rule, without the sign-in condition
            guard CallSync.canDelete(f.serverState), let st = f.serverState else { return nil }
            return row(serverWhy(orgID: st.orgID, me: f.me))
        }
    }

    /// Reachable only for the account that holds the call. An empty `orgID` is the personal space (as the sync code
    /// treats it), reachable whenever `me` can be read; any other org must be one of `me`'s.
    static func serverWhy(orgID: String, me: PacenoteServer.Me?) -> DeleteWhy? {
        guard let me else { return .serverSignIn }
        if orgID.isEmpty { return nil }
        return me.org(orgID) == nil ? .serverOtherAccount : nil
    }

    /// The ticks the sheet opens with.
    public static func defaults(_ options: [DeleteOption]) -> DeleteSelection {
        DeleteSelection(chosen: Set(options.filter { $0.enabled && $0.defaultOn }.map(\.place)))
    }

    /// One tick or untick. A place that is not listed or not reachable does not change. Ticking `local` also ticks
    /// `pacenote` (files gone, a record pointing at nothing would be broken); unticking `pacenote` unticks `local`.
    /// `pacenote` alone is today's hide; every other place is independent.
    public static func toggle(_ s: DeleteSelection, _ p: DeletePlace, on: Bool, options: [DeleteOption]) -> DeleteSelection {
        let enabled = enabledPlaces(options)
        guard enabled.contains(p) else { return s }
        var c = s.chosen.intersection(enabled)
        if on {
            c.insert(p)
            if p == .local, enabled.contains(.pacenote) { c.insert(.pacenote) }
        } else {
            c.remove(p)
            if p == .pacenote { c.remove(.local) }
        }
        return DeleteSelection(chosen: c, extras: s.extras)     // the extras boxes are independent of the places (T8)
    }

    /// The steps to run after the confirm button: the ticked places that exist and are reachable, `pacenote` added
    /// when `local` is there, in `order`. An unreachable or missing place is never planned, whatever `chosen` says.
    /// T8: with `extras`, the ticked extras systems whose group can be ticked are planned too; an unreachable one never.
    public static func plan(_ s: DeleteSelection, options: [DeleteOption], extras: [DeleteExtrasGroup] = []) -> DeletePlan {
        let enabled = enabledPlaces(options)
        var c = s.chosen.intersection(enabled)
        if c.contains(.local), enabled.contains(.pacenote) { c.insert(.pacenote) }
        let x = s.extras.intersection(enabledExtras(extras))
        return DeletePlan(steps: order.filter { c.contains($0) }, extras: extrasOrder.filter { x.contains($0) })
    }

    /// The red Delete button is enabled only when the plan has something to run (a place or an extras box counts).
    public static func canConfirm(_ s: DeleteSelection, options: [DeleteOption], extras: [DeleteExtrasGroup] = []) -> Bool {
        !plan(s, options: options, extras: extras).isEmpty
    }

    static func enabledPlaces(_ options: [DeleteOption]) -> Set<DeletePlace> {
        Set(options.filter(\.enabled).map(\.place))
    }
}

/// T3: what `wrapup_notion` reported about the call's page, kept on the record (`CallHistory.Record`).
/// `pageID` is the 32 lower-case hex of the page; `created` is true when Pacenote made the page, false when it appended
/// its section to a page that was there. Both are nil for a line without them.
public struct NotionPageCapture: Equatable, Sendable {
    public var url: String
    public var pageID: String?
    public var created: Bool?
    public init(url: String, pageID: String?, created: Bool?) { self.url = url; self.pageID = pageID; self.created = created }
}

extension CallDelete {
    private static let idPattern = try? NSRegularExpression(
        pattern: "[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}")

    /// The 32 hex characters of a Notion page id or url (dashes allowed, any case), lower case, or "".
    /// The last id in the text wins, as `wrapup_notion.page_id_of` reads it.
    public static func notionID(_ ref: String) -> String {
        let ns = ref as NSString
        guard let m = idPattern?.matches(in: ref, range: NSRange(location: 0, length: ns.length)).last else { return "" }
        return ns.substring(with: m.range).replacingOccurrences(of: "-", with: "").lowercased()
    }

    /// The page of a successful `wrapup_notion` result line (`ok`, `url`, `page_id`, `created`); nil when the write
    /// failed or gave no url. Both callers (`CallEngine`, `CallReassignUI`) store it with `CallHistory.setNotion`.
    public static func notionCapture(_ d: [String: Any]) -> NotionPageCapture? {
        guard (d["ok"] as? Bool) == true, let url = d["url"] as? String, !url.isEmpty else { return nil }
        let id = (d["page_id"] as? String).map(notionID) ?? ""
        return NotionPageCapture(url: url, pageID: id.isEmpty ? nil : id, created: d["created"] as? Bool)
    }

    /// The `created` to store for a new write. A later write of the same call that appends to the page Pacenote created
    /// (`find_page` finds it) reports false; the page is still Pacenote's own. Any other write takes its own value, so a
    /// new page or a write that reports nothing never keeps an old true.
    public static func keepCreated(oldPageID: String?, oldCreated: Bool?, pageID: String?, created: Bool?) -> Bool? {
        if created == false, oldCreated == true, let o = oldPageID, let n = pageID, !n.isEmpty, notionID(o) == notionID(n) { return true }
        return created
    }

    /// What the record's Notion link points at (4.4 Notion). `blocksPageID` is the `page_id` of the call's
    /// `.notion-blocks.json` (`ResumableCall.recordedPageID`). Never from `.notion.json`: those are decision and risk pages.
    /// - own page: Pacenote created it and its id is the url's;
    /// - section: Pacenote appended to that page and its blocks record is of the same page;
    /// - anything else, including a record written before T3 (no page id, no created), is unconfirmed (owner decision D4).
    public static func notionKind(notionURL: String, pageID: String?, created: Bool?, blocksPageID: String?) -> NotionKind {
        let page = notionID(notionURL)
        guard !page.isEmpty, let id = pageID, notionID(id) == page, let created else { return .unconfirmed }
        if created { return .ownPage }
        return notionID(blocksPageID ?? "") == page ? .sectionOnPMPage : .unconfirmed
    }
}
