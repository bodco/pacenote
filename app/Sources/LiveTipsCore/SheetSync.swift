import Foundation

/// PB-270: the upcoming call page follows its Meeting Sheet file without redrawing when nothing changed.
/// Every `@Published` assignment redraws every view that observes the owner, so a reload hands its result over only
/// when it differs from what the page already shows, and the file is watched by its stamp (not by a forced timer).
public enum SheetSync {
    /// True when `new` is not what is already shown. Used for the sheet and any other Equatable value.
    public static func changed<T: Equatable>(_ old: T?, _ new: T?) -> Bool { old != new }

    /// True when the version lists differ (numbers and paths, in order).
    public static func versionsChanged(_ old: [(n: Int, path: String)], _ new: [(n: Int, path: String)]) -> Bool {
        !old.elementsEqual(new) { $0.n == $1.n && $0.path == $1.path }
    }
}

/// PB-270: everything a fact row shows besides the fact itself, as a value. The row and its block card compare these,
/// so a changed sheet redraws only the cards whose facts, sources, replaced values or conflict partners changed.
public struct SheetFactContext: Equatable {
    public var hasSheet: Bool
    public var sources: [SheetSource]             // the fact's own sources, in its order
    public var was: SheetFact?                    // the first fact this one replaced ("was X")
    public var wasSourceTitle: String?
    public var partners: [SheetFact]              // its conflict partners (they can sit in another block)
    public var titles: [String: String]           // source id to title, for the fact and its partners

    public static let empty = SheetFactContext(hasSheet: false, sources: [], was: nil, wasSourceTitle: nil, partners: [], titles: [:])

    public init(hasSheet: Bool, sources: [SheetSource], was: SheetFact?, wasSourceTitle: String?, partners: [SheetFact], titles: [String: String]) {
        self.hasSheet = hasSheet; self.sources = sources; self.was = was; self.wasSourceTitle = wasSourceTitle
        self.partners = partners; self.titles = titles
    }

    public static func of(_ s: MeetingSheet?, _ fact: SheetFact) -> SheetFactContext {
        guard let s else { return .empty }
        let was = s.replaced(by: fact.id).first
        let partners = (fact.conflictWith ?? []).compactMap { s.fact(id: $0) }
        var titles: [String: String] = [:]
        for f in [fact] + partners { for id in f.sourceIds { if let src = s.source(id: id) { titles[id] = src.title } } }
        return SheetFactContext(hasSheet: true, sources: fact.sourceIds.compactMap { s.source(id: $0) }, was: was,
                                wasSourceTitle: was?.sourceIds.first.flatMap { s.source(id: $0)?.title },
                                partners: partners, titles: titles)
    }

    /// The contexts of every fact of one block, keyed by fact id (what a block card hands to its rows).
    public static func of(_ s: MeetingSheet?, block: SheetBlock) -> [String: SheetFactContext] {
        var out: [String: SheetFactContext] = [:]
        for f in block.facts { out[f.id] = of(s, f) }
        return out
    }
}

/// PB-270: remembers the last stamp of a watched file; `changed(_:)` is true only when the stamp moved (or the file
/// appeared or went away). The first call records the baseline and reports no change.
public struct SheetStampWatch {
    private var seen = false
    private var last: FileStamp.Probe = .missing

    public init() {}

    public mutating func changed(_ now: FileStamp.Probe) -> Bool {
        if case .failed = now { return false }      // a stat error keeps the last good state
        defer { last = now; seen = true }
        return seen && now != last
    }
}
