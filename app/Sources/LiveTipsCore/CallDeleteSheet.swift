import Foundation

// PB-6 "Delete a call everywhere", T10a: the view model of the sheet and of its result (spec
// docs/specs/PB-6-delete-call-everywhere.md, 4.2, 4.3 step 5, section 6). Pure: the app gathers `DeleteFacts` off the
// main thread, this file turns them into rows with string keys, keeps the ticks valid (through `CallDelete`), builds
// the journal entry the Delete button starts, and turns a journal entry into result rows with Retry. Nothing here
// reads a file, writes or calls the network; the views (LiveTips/CallDeleteSheetView.swift) only draw what it says.

/// A string of the sheet: an i18n key and its arguments. A step's own reason with no key (`raw`) is shown as it is.
public struct DeleteText: Equatable, Sendable {
    public var key: String
    public var args: [String: String]
    public init(_ key: String, _ args: [String: String] = [:]) { self.key = key; self.args = args }
    /// No key: `args["text"]` is shown as it is (an English reason a step gave that has no string of its own).
    public static func raw(_ s: String) -> DeleteText { DeleteText("", ["text": s]) }
    public var isRaw: Bool { key.isEmpty }
}

/// Where a disabled row leads: a Settings tab, or a page (Open in Notion).
public enum DeleteLink: Equatable, Sendable { case settings(String), url(String) }

/// One place of the sheet.
public struct DeleteSheetRow: Equatable, Sendable {
    public var place: DeletePlace
    public var label: DeleteText
    public var on: Bool
    public var enabled: Bool
    /// Notion and HubSpot while unticked: "Needs your tick".
    public var needsTick: Bool
    public var why: DeleteText?
    public var link: DeleteLink?
}

/// One page or activity under "Made from this call".
public struct DeleteSheetItem: Equatable, Sendable {
    public var type: DeleteText
    /// "" for an item with no name (a note, a line written before the label): shown by its type and `at`.
    public var name: String
    public var at: Date?
    public var url: String
    public var enabled: Bool
    public var why: DeleteText?
    public var system: ExtraSystem = .notion
    /// HubSpot: "Open in HubSpot" beside the item (any item with a link: one to delete, a contact to delete by hand,
    /// one of another portal). A Notion item's name is its link.
    public var open: DeleteText? { system == .hubspot && !url.isEmpty ? DeleteText("htask.open") : nil }
}

/// One system's "Also delete what this call made in …" box with its items.
public struct DeleteSheetBlock: Equatable, Sendable {
    public var system: ExtraSystem
    public var label: DeleteText
    public var on: Bool
    public var enabled: Bool
    public var why: DeleteText?
    /// The items shown (the first `CallDeleteSheet.shownItems` until expanded).
    public var items: [DeleteSheetItem]
    /// How many more are hidden behind "and {n} more".
    public var more: Int
    /// "These stay in {system}." while the box is off.
    public var kept: DeleteText?
    /// HubSpot with contacts listed: "Contacts may be linked to other calls and deals…".
    public var contactsWarning: Bool
    public var moreText: DeleteText? { more > 0 ? DeleteText("call.delete.extras.more", ["n": "\(more)"]) : nil }
}

/// The sheet: what the call has, the PM's ticks, and the entry the Delete button starts. Reading only.
public struct CallDeleteSheet: Equatable, Sendable {
    /// Long lists show this many items and "and {n} more" (4.2).
    public static let shownItems = 10

    public let title: String
    public let options: [DeleteOption]
    public let groups: [DeleteExtrasGroup]
    public let localCount: Int
    public let localBytes: Int64
    public let notionURL: String
    public private(set) var selection: DeleteSelection
    public private(set) var expanded: Set<ExtraSystem> = []
    /// PB-122 app-T10 (spec 4.5): the mode the call's project acts in (M1 while the flag `sx3` is off), and the choice an
    /// M2 or M3 dialog asks for first. Nil until the person picks one.
    public let mode: StorageMode
    public private(set) var choice: SX3DeleteChoice?

    public init(title: String, facts: DeleteFacts, localBytes: Int64 = 0, contactsByHand: Bool = CallDelete.contactsByHand,
                mode: StorageMode = .local) {
        self.title = title
        self.mode = mode
        options = CallDelete.options(facts)
        groups = CallDelete.extras(facts, contactsByHand: contactsByHand)
        localCount = facts.localFiles
        self.localBytes = localBytes
        notionURL = facts.notionURL
        selection = CallDelete.defaults(options)
    }

    public var subtitle: DeleteText { DeleteText("call.delete.sub", ["title": title]) }

    public var rows: [DeleteSheetRow] {
        options.map { o in
            let on = o.enabled && selection.chosen.contains(o.place)
            let external = o.place == .notion || o.place == .hubspot
            return DeleteSheetRow(place: o.place, label: label(o.place, kind: o.kind), on: on, enabled: o.enabled,
                                  needsTick: external && o.enabled && !on, why: o.why.map(Self.whyText),
                                  link: o.why.flatMap { Self.whyLink($0, notionURL: notionURL) })
        }
    }

    func label(_ p: DeletePlace, kind: NotionKind?) -> DeleteText {
        switch p {
        case .pacenote: return DeleteText("call.delete.pacenote")
        case .local: return DeleteText("call.delete.local", ["n": "\(localCount)", "size": Self.size(localBytes)])
        case .notion: return DeleteText(kind == .sectionOnPMPage ? "call.delete.notionSection" : "call.delete.notion")
        case .hubspot: return DeleteText("call.delete.hubspot")
        case .server: return DeleteText("call.delete.server")
        }
    }

    public var blocks: [DeleteSheetBlock] {
        groups.map { g in
            let on = g.enabled && selection.extras.contains(g.system)
            let all = g.items.map(Self.item)
            let shown = expanded.contains(g.system) ? all : Array(all.prefix(Self.shownItems))
            return DeleteSheetBlock(system: g.system, label: DeleteText("call.delete.extras." + g.system.rawValue), on: on,
                                    enabled: g.enabled, why: g.why.map(Self.whyText), items: shown, more: all.count - shown.count,
                                    kept: on ? nil : DeleteText("call.delete.extras.kept", ["system": Self.systemName(g.system)]),
                                    contactsWarning: g.system == .hubspot && g.items.contains { $0.type == "contacts" })
        }
    }

    static func item(_ x: DeleteExtra) -> DeleteSheetItem {
        DeleteSheetItem(type: typeText(x.type), name: x.name, at: x.at, url: x.url, enabled: x.enabled, why: x.why.map(whyText),
                        system: x.system)
    }

    /// With the local files ticked the sheet says they stay in the Trash until it is emptied (section 5).
    public var trashNote: Bool { selection.chosen.contains(.local) && options.contains { $0.place == .local && $0.enabled } }
    public var plan: DeletePlan { CallDelete.plan(selection, options: options, extras: groups) }
    /// Something is ticked (a place or an extras box): the Delete, or Delete everywhere, button can be pressed.
    public var hasPlan: Bool { !plan.isEmpty }
    /// The Delete button: a place or an extras box ticked, and in M2 and M3 Delete everywhere chosen.
    public var canConfirm: Bool { hasPlan && SX3Delete.mayRun(mode, choice: choice) }
    /// PB-122 app-T10: M2 and M3 ask Export first (the default) or Delete everywhere before anything runs.
    public var needsChoice: Bool { SX3Delete.needsChoice(mode) }

    public mutating func choose(_ c: SX3DeleteChoice) { choice = c }
    public mutating func toggle(_ p: DeletePlace, on: Bool) { selection = CallDelete.toggle(selection, p, on: on, options: options) }
    public mutating func toggleExtras(_ s: ExtraSystem, on: Bool) { selection = CallDelete.toggleExtras(selection, s, on: on, groups: groups) }
    public mutating func expand(_ s: ExtraSystem) { expanded.insert(s) }

    /// The journal entry of the confirm button: the plan in execution order, the ticked extras copied with their ids.
    /// `ids` are the places' ids the app copied (`CallDeleteNotion/HubSpot/Server.journalIDs`, the file list). Nil when
    /// nothing is ticked, and in M2 and M3 until Delete everywhere is chosen (spec 4.5: without a choice nothing is
    /// deleted). Building it runs nothing.
    public func entry(callKey: String, project: String, ids: DeleteIDs) -> DeleteJournalEntry? {
        let p = plan
        guard !p.isEmpty, SX3Delete.mayRun(mode, choice: choice) else { return nil }
        var i = ids
        i.extras = CallDelete.journalExtras(selection, groups: groups)
        return DeleteJournalEntry(callKey: callKey, project: project, title: title, plan: p.steps, ids: i, extras: p.extras)
    }

    // MARK: words

    public static func whyText(_ w: DeleteWhy) -> DeleteText {
        switch w {
        case .notionUnconfirmed: return DeleteText("call.delete.notionUnconfirmed")
        case .notionNotConnected: return DeleteText("call.delete.why.notionNotConnected")
        case .hubspotNotConnected: return DeleteText("call.delete.why.hubspotNotConnected")
        case .hubspotPortal: return DeleteText("call.delete.why.hubspotPortal")
        case .serverSignIn: return DeleteText("call.delete.serverSignIn")
        case .serverOtherAccount: return DeleteText("call.delete.serverOtherAccount")
        case .extrasLogUnreadable: return DeleteText("call.delete.extras.logUnreadable")
        case .extraNoID: return DeleteText("call.delete.why.extraNoID")
        case .extraOtherPortal: return DeleteText("call.delete.why.extraOtherPortal")
        case .extraContactByHand: return DeleteText("call.delete.extras.contactByHand")
        }
    }

    /// Where a reason can be fixed: Settings, or the page itself in Notion.
    public static func whyLink(_ w: DeleteWhy, notionURL: String) -> DeleteLink? {
        switch w {
        case .notionUnconfirmed: return notionURL.isEmpty ? nil : .url(notionURL)
        case .notionNotConnected: return .settings("notion")
        case .hubspotNotConnected, .hubspotPortal: return .settings("hubspot")
        case .serverSignIn, .serverOtherAccount: return .settings("account")
        case .extrasLogUnreadable, .extraNoID, .extraOtherPortal, .extraContactByHand: return nil
        }
    }

    public static func typeText(_ type: String) -> DeleteText {
        let k = ["decisions": "decision", "risks": "risk", "tasks": "task", "notes": "note", "meetings": "meeting", "contacts": "contact"][type]
        return k.map { DeleteText("call.delete.type." + $0) } ?? .raw(type)
    }

    public static func systemName(_ s: ExtraSystem) -> String { s == .notion ? "Notion" : "HubSpot" }

    /// "2.5 MB".
    public static func size(_ bytes: Int64) -> String {
        let f = ByteCountFormatter()
        f.countStyle = .file
        return f.string(fromByteCount: bytes)
    }

    /// The HubSpot row also exists with no stored Call id when the sync log has a Call line (Pacenote logged it). A call
    /// key alone is not proof: `CRMCallKey.ensure` writes it before the first log. An unreadable log proves nothing.
    public static func hubspotLogged(callId: String, log: [CRMSyncEntry]?) -> Bool {
        guard callId.isEmpty, let log else { return false }
        return log.contains { $0.object == "calls" && $0.ok }
    }

    /// 4.3 step 1: the sheet does not open while the call is still being written; the word for what is running.
    /// `crm`: a HubSpot write of this call is waiting or running (its `CRMCallQueue` key, or the tasks after the call).
    public static func busy(live: Bool, notes: Bool, notion: Bool, sync: Bool, crm: Bool) -> DeleteText? {
        let what = live ? "live" : notes ? "notes" : notion ? "notion" : sync ? "sync" : crm ? "crm" : nil
        return what.map { DeleteText("call.delete.busy", ["what": "call.delete.busy." + $0]) }
    }

    /// Every key the sheet, the result and the menus can show (the i18n check reads them in en and uk).
    public static let keys: [String] = [
        "call.delete.menu", "call.delete.title", "call.delete.sub", "call.delete.pacenote", "call.delete.local", "call.delete.localShort",
        "call.delete.notion", "call.delete.notionSection", "call.delete.notionUnconfirmed", "call.delete.hubspot",
        "call.delete.server", "call.delete.serverSignIn", "call.delete.serverOtherAccount", "call.delete.serverBusy",
        "call.delete.external", "call.delete.unavailable", "call.delete.busy", "call.delete.busy.live", "call.delete.busy.notes",
        "call.delete.busy.notion", "call.delete.busy.sync", "call.delete.busy.crm", "htask.open","call.delete.confirm", "call.delete.result", "call.delete.done",
        "call.delete.gone", "call.delete.failed", "call.delete.skipped", "call.delete.running", "call.delete.retry",
        "call.delete.finish", "call.delete.cancelRetry", "call.delete.loading", "call.delete.refused", "call.delete.trashNote",
        "call.delete.noTrash", "call.delete.extras.title", "call.delete.extras.notion", "call.delete.extras.hubspot",
        "call.delete.extras.kept", "call.delete.extras.more", "call.delete.extras.contacts", "call.delete.extras.logUnreadable",
        "call.delete.extras.changed", "call.delete.extras.contactByHand", "call.delete.why.notionNotConnected",
        "call.delete.why.hubspotNotConnected", "call.delete.why.hubspotPortal", "call.delete.why.extraNoID",
        "call.delete.why.extraOtherPortal", "call.delete.why.listUnreadable", "call.delete.why.listNotSaved",
        "call.delete.why.nothingToRun", "call.delete.type.decision", "call.delete.type.risk", "call.delete.type.task",
        "call.delete.type.note", "call.delete.type.meeting", "call.delete.type.contact",
    ]
}

/// How a row of the result ended (4.3 step 4); `waiting` until the run reaches it.
public enum DeleteRowState: Equatable, Sendable {
    case waiting, done, gone, failed(DeleteText), skipped

    init(_ r: DeleteStepResult?) {
        switch r {
        case nil: self = .waiting
        case .deleted?: self = .done
        case .alreadyGone?: self = .gone
        case .skipped?: self = .skipped
        case .failed(let why)?: self = .failed(CallDeleteResult.reason(why))
        }
    }
}

public struct DeleteResultItem: Equatable, Sendable {
    public var type: DeleteText
    public var name: String
    public var at: Date?
    public var state: DeleteRowState
    /// The item's page as the journal copied it at confirm time ("" in an entry written before the link).
    public var url: String = ""
    public var system: ExtraSystem = .hubspot
    /// A failed item (changed since Pacenote wrote it, no access) links to its page: Open in HubSpot or Open in Notion.
    public var open: DeleteText? {
        guard case .failed = state, !url.isEmpty else { return nil }
        return DeleteText(system == .hubspot ? "htask.open" : "home.recent.notion")
    }
}

/// One line of the result: a place, or a system's extras with a line per item.
public struct DeleteResultRow: Equatable, Sendable {
    public var place: DeletePlace?
    public var system: ExtraSystem?
    public var label: DeleteText
    public var state: DeleteRowState
    public var items: [DeleteResultItem]
}

/// The result sheet of one journal entry (4.3 step 5): a row per place and per extras system, Retry while something
/// failed or did not run. Retry runs every failed row and item of the entry (`CallDeleteRunner.retry`).
public struct CallDeleteResult: Equatable, Sendable {
    public let entry: DeleteJournalEntry
    public init(_ entry: DeleteJournalEntry) { self.entry = entry }

    public var rows: [DeleteResultRow] {
        let places = DeletePlace.allCases.filter(entry.plan.contains).map { p -> DeleteResultRow in
            let label: DeleteText
            switch p {
            case .notion: label = DeleteText(entry.ids.notionKind == .sectionOnPMPage ? "call.delete.notionSection" : "call.delete.notion")
            case .local: label = DeleteText("call.delete.localShort")
            default: label = DeleteText("call.delete." + p.rawValue)
            }
            return DeleteResultRow(place: p, system: nil, label: label, state: DeleteRowState(entry.result(p)), items: [])
        }
        let extras = ExtraSystem.allCases.filter(entry.extras.contains).map { s -> DeleteResultRow in
            let items = entry.items(s).map { x in
                DeleteResultItem(type: CallDeleteSheet.typeText(x.type), name: x.name, at: x.at, state: DeleteRowState(entry.result(x)),
                                 url: x.url, system: x.system)
            }
            return DeleteResultRow(place: nil, system: s, label: DeleteText("call.delete.extras." + s.rawValue),
                                   state: Self.sum(items.map(\.state)), items: items)
        }
        return places + extras
    }

    /// A system's line: failed when an item failed (its reason), waiting while one has not run, done when every item
    /// is deleted, gone when every item was gone, skipped when none ran.
    static func sum(_ s: [DeleteRowState]) -> DeleteRowState {
        for x in s { if case .failed = x { return x } }
        if s.contains(.waiting) || s.isEmpty { return .waiting }
        if s.allSatisfy({ $0 == .gone }) { return .gone }
        if s.allSatisfy({ $0 == .skipped }) { return .skipped }
        return .done
    }

    /// Something failed or never ran (a crash stopped the run): Retry and Stop retrying. The view hides them while a run
    /// is going.
    public var canRetry: Bool { entry.hasWork }
    /// The files went to the Trash: say they stay there until it is emptied.
    public var trashNote: Bool { entry.result(.local) == .deleted }

    /// A step's reason as the PM reads it: the reasons with a string of their own, else the step's words as they are.
    public static func reason(_ why: String) -> DeleteText {
        switch why {
        case CallDeleteLocal.noTrash: return DeleteText("call.delete.noTrash")
        case CallDeleteNotion.noAccess: return DeleteText("callEdit.err.noAccess")
        case CallDeleteExtrasRun.changed: return DeleteText("call.delete.extras.changed")
        case CallDeleteServer.busyText: return DeleteText("call.delete.serverBusy")
        case CallDeleteServer.otherAccount: return DeleteText("call.delete.serverOtherAccount")
        case CallDeleteServer.signedOut: return DeleteText("call.delete.serverSignIn")
        default: return .raw(why)
        }
    }
}
