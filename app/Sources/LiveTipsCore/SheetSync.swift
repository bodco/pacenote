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
