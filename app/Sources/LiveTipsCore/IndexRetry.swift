import Foundation

/// PB-191: when `lt index` fails with the same error, the app retries after 30 s, 1 min and 5 min, then stops until the
/// installed components change (a person opened Settings > Components and fixed it). While components install no run
/// starts at all (the Python packages are half there: "No module named numpy"). Pure; IndexService holds one value.
public struct IndexRetry: Sendable {
    public static let delays: [TimeInterval] = [30, 60, 300]

    public enum Verdict: Equatable, Sendable {
        case run
        case wait(until: Date)
        case stopped
        case installing
    }

    private struct State {
        var signature: String
        var failures: Int
        var nextAt: Date
        var componentsKey: String
    }
    private var states: [String: State] = [:]

    public init() {}

    /// Whether `root` may start now. A changed components key lifts a stop and clears the wait.
    public mutating func verdict(root: String, componentsKey: String, installing: Bool, now: Date) -> Verdict {
        if installing { return .installing }
        guard let s = states[root] else { return .run }
        if s.componentsKey != componentsKey { states[root] = nil; return .run }
        if s.failures > Self.delays.count { return .stopped }
        return now >= s.nextAt ? .run : .wait(until: s.nextAt)
    }

    /// A run failed with `signature` (the last error line). Returns the one log line for the new state, nil when the
    /// state is already stopped (nothing new to say).
    @discardableResult
    public mutating func failed(root: String, signature: String?, componentsKey: String, now: Date) -> String? {
        var s = states[root]
        // no error line captured (the process ended first): it counts as the same error as the one before
        let signature = signature ?? s?.signature ?? "unknown error"
        if s == nil || s?.signature != signature || s?.componentsKey != componentsKey {
            s = State(signature: signature, failures: 0, nextAt: now, componentsKey: componentsKey)
        }
        guard var st = s else { return nil }
        if st.failures > Self.delays.count { return nil }
        st.failures += 1
        if st.failures > Self.delays.count {
            states[root] = st
            return "index stopped after \(Self.delays.count + 1) failures with the same error, waits for a component change: \(signature)"
        }
        let wait = Self.delays[st.failures - 1]
        st.nextAt = now.addingTimeInterval(wait)
        states[root] = st
        return "index failed (\(st.failures)), next try in \(Int(wait)) s: \(signature)"
    }

    /// The key of the installed components. While a check runs (`settled` false) the last settled key stays, so a routine
    /// re-check never lifts a stop; the first key (nothing settled yet) is taken as it is.
    public static func componentsKey(okSteps: [String], settled: Bool, previous: String) -> String {
        if !settled && !previous.isEmpty { return previous }
        return okSteps.sorted().joined(separator: ",")
    }

    public mutating func succeeded(root: String) { states[root] = nil }

    /// A manual Reindex (or a Retry click) tries at once.
    public mutating func reset(root: String) { states[root] = nil }
    public mutating func resetAll() { states = [:] }
}
