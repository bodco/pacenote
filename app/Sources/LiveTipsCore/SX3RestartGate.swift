import Foundation

/// PB-348: how often the app starts the SX3 worker again after it ended by itself. A worker that ends before it said a
/// single word (its first stdout line is `ready`, after the hello) never got going: a Python package missing, a broken
/// engine folder. On build 5013 it ended 161 times in a day because every later op started it again. After
/// `restartsAllowed` restarts the gate is closed and no process is started; `ended` tells the caller once per streak
/// to show a notice. A worker that spoke before it ended, a new account session or the person's retry opens it again.
public struct SX3RestartGate: Equatable {
    public static let restartsAllowed = 3

    public enum Verdict: Equatable {
        case restart                  // start it again
        case giveUp(notify: Bool)     // do not; `notify` is true only for the first give-up of a streak
    }

    public private(set) var earlyEnds = 0
    private var told = false
    private var restartedAfterSpeaking = false

    public init() {}

    /// No process may be started while true.
    public var closed: Bool { earlyEnds > Self.restartsAllowed }

    /// A worker that was not asked to stop ended; `spoke` is true when it had sent any line before it ended (a worker
    /// that ends for its own reasons, a bad token or a server that does not answer, is not this gate's business).
    public mutating func ended(spoke: Bool) -> Verdict {
        if spoke {
            // it ran and then ended (a bad token, a protocol error): one automatic restart, later ones only by an op
            earlyEnds = 0; told = false
            if restartedAfterSpeaking { return .giveUp(notify: false) }
            restartedAfterSpeaking = true
            return .restart
        }
        earlyEnds += 1
        guard closed else { return .restart }
        defer { told = true }
        return .giveUp(notify: !told)
    }

    public mutating func reset() { earlyEnds = 0; told = false; restartedAfterSpeaking = false }
}
