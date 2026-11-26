import Foundation

// PB-99 (owner 25.11, "a click shows nothing for a moment, so I click again"): the pure parts of the app's
// responsiveness. PendingGate keeps one action of a kind running at a time (a second click while it is pending does
// nothing); StallMeter turns the main thread's delay on one probe into a stall over the budget, for app.log.

/// One pending action per key: `begin` says whether this click may start it, `end` frees the key.
public final class PendingGate {
    private var keys = Set<String>()
    public init() {}

    /// True when nothing with this key is pending (the action starts), false while one is (the click is ignored).
    public func begin(_ key: String) -> Bool { keys.insert(key).inserted }
    public func end(_ key: String) { keys.remove(key) }
    public func isPending(_ key: String) -> Bool { keys.contains(key) }
}

public enum StallMeter {
    /// The longest the main thread may be busy before it counts as a stall (acceptance of PB-99).
    public static let budget: TimeInterval = 0.25

    /// A probe was posted to the main thread at `posted` and ran at `ran` (seconds, one monotonic clock): the stall in
    /// milliseconds when the delay is over `budget`, nil when it is within it.
    public static func stall(posted: TimeInterval, ran: TimeInterval, budget: TimeInterval = budget) -> Int? {
        let d = ran - posted
        return d > budget ? Int((d * 1000).rounded()) : nil
    }

    /// The app.log line of one stall; `screen` is the last screen shown (never a call title or a name).
    public static func line(ms: Int, screen: String) -> String { "stall: main thread busy \(ms) ms (screen \(screen))" }
}

/// A completion that runs once: the first `fire` calls it, later ones do nothing. Used on one thread (the main thread)
/// by CallEngine.adoptPrep, where the prep check ending and its 20 s timeout both fire it.
public final class PrepDoneOnce {
    private var action: (() -> Void)?
    public private(set) var fired = false
    public init(_ action: @escaping () -> Void) { self.action = action }

    public func fire() {
        guard !fired else { return }
        fired = true
        let a = action
        action = nil
        a?()
    }
}
