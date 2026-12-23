import Foundation

/// The times of a recorded call on one line, in seconds from its start: the lines of the transcript (clock times,
/// "10:12:02") and the parts of the recording (when each one started and how long it is). The page of a past call shows
/// these times and moves the player and the conversation together by them.
public struct CallAxis: Equatable {
    public struct Part: Equatable {
        public var start: Double
        public var length: Double
        public var end: Double { start + length }
        public init(start: Double, length: Double) { self.start = start; self.length = length }
    }
    /// The start of each line of the transcript, in its order; nil where the time cannot be read.
    public let lines: [Double?]
    public let parts: [Part]
    /// The clock time (seconds of the day) that is 0:00 here.
    let origin: Double

    public init() { lines = []; parts = []; origin = 0 }

    /// `lines`: the times as the transcript has them. `parts`: the clock time a part started at and its length.
    public init(lines: [String], parts: [(clock: Double, seconds: Double)] = []) {
        let read = lines.map(Self.clock)
        let first = read.compactMap { $0 }.first ?? parts.first?.clock ?? 0
        func off(_ c: Double) -> Double { Self.near(c - first) }
        var at = parts.map { Part(start: off($0.clock), length: max(0, $0.seconds)) }
        let said = read.compactMap { $0.map(off) }
        // the clocks of the two do not meet (another time zone, a file moved between Macs): they start together
        if let a = at.first, let z = at.last, !said.isEmpty, !said.contains(where: { $0 >= a.start - 60 && $0 <= z.end + 60 }) {
            at = at.map { Part(start: $0.start - a.start, length: $0.length) }
        }
        let zero = min(0, at.first?.start ?? 0)
        self.lines = read.map { $0.map { off($0) - zero } }
        self.parts = at.map { Part(start: $0.start - zero, length: $0.length) }
        origin = first + zero
    }

    /// Where a clock time of the notes ("10:06:29" or "10:06") is on the line.
    public func at(_ clock: String) -> Double? { Self.clock(clock).map { max(0, Self.near($0 - origin)) } }

    /// The line a moment of the notes points to: the first one at that time or after it, else the last one.
    public func line(from x: Double) -> Int? {
        if let i = lines.firstIndex(where: { l in l.map { $0 >= x - 0.001 } ?? false }) { return i }
        return lines.lastIndex { $0 != nil }
    }

    /// The line being said at a moment: the latest one that has begun; nil before the first.
    public func line(during x: Double) -> Int? {
        var best: Int?
        var last = -Double.infinity
        for (i, l) in lines.enumerated() {
            guard let l, l <= x + 0.05, l >= last else { continue }
            best = i; last = l
        }
        return best
    }

    /// The end of the recording.
    public var length: Double { parts.map(\.end).max() ?? 0 }

    /// The part of the recording that has a moment and the place inside it. Between two parts: the start of the next one;
    /// after the last: nil.
    public func place(_ x: Double) -> (part: Int, seconds: Double)? {
        guard let i = parts.firstIndex(where: { x < $0.end }) else { return nil }
        return (i, max(0, x - parts[i].start))
    }

    /// "8:14", "1:02:03".
    public static func text(_ x: Double) -> String {
        let n = Int(max(0, x))
        let s = n % 60, m = n / 60
        return m >= 60 ? String(format: "%d:%02d:%02d", m / 60, m % 60, s) : String(format: "%d:%02d", m, s)
    }

    /// Seconds of the day of "10:12:02" or "10:12".
    public static func clock(_ s: String) -> Double? {
        let p = s.split(separator: ":").map { Int($0) }
        guard p.count == 2 || p.count == 3, !p.contains(where: { $0 == nil }) else { return nil }
        let n: [Int] = p.compactMap { $0 }
        let minutes: Int = n[0] * 60 + n[1]
        return Double(minutes * 60 + (n.count == 3 ? n[2] : 0))
    }
    public static func clock(_ d: Date, _ cal: Calendar = .current) -> Double {
        let c = cal.dateComponents([.hour, .minute, .second, .nanosecond], from: d)
        let h: Int = c.hour ?? 0, m: Int = c.minute ?? 0, s: Int = c.second ?? 0, ns: Int = c.nanosecond ?? 0
        let whole: Int = (h * 60 + m) * 60 + s
        return Double(whole) + Double(ns) / 1_000_000_000
    }
    /// A call over midnight: 00:05 is after 23:55.
    private static func near(_ d: Double) -> Double { d < -43200 ? d + 86400 : d > 43200 ? d - 86400 : d }
}
