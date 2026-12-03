import Foundation

/// PB-2: the demo state of the screenshot modes (`--shots`, `--render-sheet-shots`), so two runs of the same build give
/// the same pictures. Off by default: `now` is then `Date()` and every caller behaves as before. Only `main.swift`
/// turns it on, in the two shot branches, before any demo data is written.
/// - `now`: a frozen clock, a Wednesday at 10:25 local time, so offsets of a few hours or days used by the demo data
///   (the next full hour, yesterday, three days ago) never cross midnight or a week boundary in another way.
/// - `active`: views draw a still frame (no live timers, no animations) and read fixed component and permission state.
public enum ShotDemo {
    nonisolated(unsafe) public private(set) static var frozen: Date?

    public static var active: Bool { frozen != nil }

    /// The app's clock: the frozen instant in a shot mode, the real time otherwise.
    public static var now: Date { frozen ?? Date() }

    /// Turns the shot demo on (shot modes only).
    public static func start(at date: Date? = nil) { frozen = date ?? reference() }

    /// Back to the real clock (CoreChecks only; the shot modes exit without it).
    public static func stop() { frozen = nil }

    /// Wednesday 18 Nov 2026, 10:25:00 in the given calendar's time zone.
    public static func reference(calendar: Calendar = .current) -> Date {
        var c = DateComponents()
        c.year = 2026; c.month = 11; c.day = 18; c.hour = 10; c.minute = 25; c.second = 0
        return calendar.date(from: c) ?? Date(timeIntervalSince1970: 1_795_000_000)
    }

    /// A document-start script for a web view: `Date.now()` and `new Date()` give the frozen instant; `new Date(x)`,
    /// `Date.UTC` and `Date.parse` work as before.
    public static func frozenDateJS(_ date: Date) -> String {
        let ms = Int64((date.timeIntervalSince1970 * 1000).rounded())
        return "(function(){var T=\(ms),D=Date;function F(){if(!(this instanceof F))return new D(T).toString();"
            + "if(!arguments.length)return new D(T);var a=[null].concat([].slice.call(arguments));"
            + "return new (Function.prototype.bind.apply(D,a))();}"
            + "F.now=function(){return T};F.UTC=D.UTC;F.parse=D.parse;F.prototype=D.prototype;window.Date=F;})();"
    }

    /// `Calendar.isDateInToday` and friends compare with the real clock; these compare with `ShotDemo.now`.
    public static func isToday(_ d: Date, _ cal: Calendar = .current) -> Bool { cal.isDate(d, inSameDayAs: now) }
    public static func isTomorrow(_ d: Date, _ cal: Calendar = .current) -> Bool { isDay(d, offset: 1, cal) }
    public static func isYesterday(_ d: Date, _ cal: Calendar = .current) -> Bool { isDay(d, offset: -1, cal) }
    static func isDay(_ d: Date, offset: Int, _ cal: Calendar) -> Bool {
        guard let other = cal.date(byAdding: .day, value: offset, to: cal.startOfDay(for: now)) else { return false }
        return cal.isDate(d, inSameDayAs: other)
    }

    /// The marker a sheet-shots run leaves in its `<out>/work` folder.
    public static let workMarker = ".pacenote-sheet-shots"

    /// Claims `<out>/work` for a `--render-sheet-shots` run: an absent or empty folder, or one an earlier shot run wrote (its
    /// marker, or from a build before the marker the support config pointing at `<work>/projects`), is removed and made
    /// again with the marker as its first file; true. Any other folder is not touched at all (nothing deleted, created
    /// or stamped); false, and the run stops.
    public static func claimWorkFolder(_ work: String) -> Bool {
        let fm = FileManager.default
        if fm.fileExists(atPath: work) {
            guard ownsWorkFolder(work) else { return false }
            guard (try? fm.removeItem(atPath: work)) != nil else { return false }
        }
        guard (try? fm.createDirectory(atPath: work, withIntermediateDirectories: true)) != nil else { return false }
        return fm.createFile(atPath: work + "/" + workMarker, contents: Data())
    }

    static func ownsWorkFolder(_ work: String) -> Bool {
        if FileManager.default.fileExists(atPath: work + "/" + workMarker) { return true }
        // an empty folder (a claim that stopped before its marker) holds nothing to lose
        if (try? FileManager.default.contentsOfDirectory(atPath: work))?.isEmpty == true { return true }
        guard let d = FileManager.default.contents(atPath: work + "/support/config.json"),
              let cfg = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return false }
        return cfg["workRoot"] as? String == work + "/projects" && cfg["appRoot"] as? String == work + "/app"
    }

    /// A live timer drawn as text at the frozen time ("14:00", "1:02:03"), the way `Text(_, style: .timer)` shows it.
    public static func elapsed(since start: Date, now: Date = ShotDemo.now) -> String {
        let s = max(0, Int(now.timeIntervalSince(start)))
        let h = s / 3600, m = (s % 3600) / 60, sec = s % 60
        return h > 0 ? String(format: "%d:%02d:%02d", h, m, sec) : String(format: "%d:%02d", m, sec)
    }
}
