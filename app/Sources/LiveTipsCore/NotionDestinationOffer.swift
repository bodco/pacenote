import Foundation

/// PB-218 / PB-219: what the Notion destination pickers offer, as pure logic.
///
/// PB-218: the picker used to show only databases (`data_source`). A page the integration sees that is not a database
/// (an empty page, a notes page) was in the search result but hidden, so a workspace with only pages looked empty.
/// Now such a page is offered as a place for a new table (the same schema Pacenote makes on Connect, NotionBlueprint).
///
/// PB-219: the list was loaded once into the shared model and every automatic load was guarded by "never loaded" or
/// "list is empty", so a page shared in Notion later showed up only after a reconnect (which always searches). The list
/// now reloads whenever a picker or the Notion settings open.
public struct NotionOfferItem: Equatable, Hashable, Identifiable {
    public let id: String
    public let kind: String          // "data_source" | "page"
    public let title: String
    public init(id: String, kind: String, title: String) { self.id = id; self.kind = kind; self.title = title }
}

public enum NotionDestinationOffer {
    public static let databaseKind = "data_source"
    public static let pageKind = "page"

    public struct Offer: Equatable {
        public var databases: [NotionOfferItem]
        public var pages: [NotionOfferItem]
    }

    /// What the empty part of the picker says.
    public enum EmptyState: Equatable {
        case fine               // at least one database to pick
        case onlyPages          // no database, but pages that can hold a new table
        case nothingShared      // the integration sees neither
    }

    /// Databases first, then the pages that can hold a new table. `query` filters both by title. The root "Pacenote"
    /// page Pacenote made itself stays in the list: it is a fine place for a table.
    public static func offer(_ items: [NotionOfferItem], query: String = "") -> Offer {
        let q = query.trimmingCharacters(in: .whitespaces)
        func keep(_ it: NotionOfferItem) -> Bool { q.isEmpty || it.title.localizedCaseInsensitiveContains(q) }
        func order(_ a: NotionOfferItem, _ b: NotionOfferItem) -> Bool { a.title.lowercased() < b.title.lowercased() }
        return Offer(databases: items.filter { $0.kind == databaseKind && keep($0) }.sorted(by: order),
                     pages: items.filter { $0.kind == pageKind && keep($0) }.sorted(by: order))
    }

    /// The state of the whole list (no search text), so a search that matches nothing is not "nothing shared".
    public static func emptyState(_ items: [NotionOfferItem]) -> EmptyState {
        let o = offer(items)
        if !o.databases.isEmpty { return .fine }
        return o.pages.isEmpty ? .nothingShared : .onlyPages
    }

    /// The body for POST /databases that makes the table of `kind` (meetings | tasks | decisions | risks) inside a page.
    /// The same schema as Connect with Notion (NotionBlueprint): there is no second schema.
    public static func createBody(kind: String, parentPage: String) -> [String: Any]? {
        guard let db = NotionBlueprint.databases(tracker: true).first(where: { $0.kind == kind }), !parentPage.isEmpty else { return nil }
        return NotionBlueprint.databaseBody(db, parentPage: parentPage)
    }

    public static func tableTitle(kind: String) -> String? {
        NotionBlueprint.databases(tracker: true).first { $0.kind == kind }?.title
    }

    /// Connect finished: how many things the person shared that are worth a choice (a database, or a page that is not
    /// the "Pacenote" page Pacenote made itself). Pages count too, so a person who shared only a page is offered it.
    public static func choiceCount(_ items: [NotionOfferItem], rootPage: String?) -> Int {
        func norm(_ s: String) -> String { s.replacingOccurrences(of: "-", with: "").lowercased() }
        let root = rootPage.map(norm) ?? ""
        return items.filter { it in
            if it.kind == databaseKind { return true }
            return it.kind == pageKind && (root.isEmpty || norm(it.id) != root) && it.title != NotionBlueprint.rootTitle
        }.count
    }

    /// A picker or the Notion settings opened: reload what the integration sees. Always, unless a load is running or
    /// the last one is only seconds old (the pane and the picker open together).
    public static let freshFor: TimeInterval = 3

    public static func shouldReload(connected: Bool, busy: Bool, loadedAt: Date?, now: Date = Date()) -> Bool {
        guard connected, !busy else { return false }
        guard let t = loadedAt else { return true }
        return now < t || now.timeIntervalSince(t) >= freshFor
    }
}
