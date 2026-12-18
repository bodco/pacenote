import Foundation

/// PB-269: the decision of MeetingEndWatch as a pure stepper (no CoreAudio, no AppKit), so CoreChecks can drive it.
/// The meeting app letting go of the microphone is not enough: a webinar or a recording you only watch holds no
/// microphone, and the owner's webinar of 13.12 stopped by itself while it still played. The call stops only when the
/// microphone was released AND the system sound has been quiet for `systemQuiet` seconds. Unknown (no status, a stale
/// status.json) counts as "sound is playing": a call is never stopped on a guess.
public struct MeetingEndPolicy {
    public static let step: TimeInterval = 2
    public static let meetingSeen: TimeInterval = 10   // another app held the microphone this long: there is a meeting
    public static let releasedFor: TimeInterval = 4    // it let go for this long (and the system was quiet): ask
    public static let grace: TimeInterval = 5          // then stop, unless the microphone comes back or the PM keeps recording
    /// 18.12 (owner): 60 s made every hang-up look broken (he pressed End call first), 20 s still outlasts a webinar's pause
    public static let systemQuiet: TimeInterval = 20   // the system channel had no sound for this long

    public enum Action: Equatable { case none, ask(left: Int), stop }
    /// What app.log should say (names are added by the caller).
    public enum Note: Equatable { case meetingHolds, micBack, released, systemPlaying }
    public struct Output: Equatable {
        public var action: Action = .none
        public var hideAsk = false
        public var notes: [Note] = []
    }

    public private(set) var seen: TimeInterval = 0
    public private(set) var releasedSince: Date?
    public private(set) var asking = false
    public var done = false
    private var loggedSeen = false
    private var loggedRelease = false
    private var loggedPlaying = false
    /// The microphone is released but the system sound plays (or is unknown): the policy is waiting for quiet.
    public var waitingOnSystem: Bool { loggedPlaying }

    public init() {}

    public mutating func reset() { self = MeetingEndPolicy() }

    /// True only when CoreAudio-side status says the system channel was silent for `systemQuiet` seconds or more.
    public static func systemIsQuiet(callSilentS: Int?) -> Bool {
        guard let s = callSilentS else { return false }
        return TimeInterval(s) >= systemQuiet
    }

    /// One watcher tick. `holders` nil = CoreAudio cannot say. `callSilentS` = status.json call_silent_s, nil = unknown.
    public mutating func tick(holders: [String]?, callSilentS: Int?, now: Date) -> Output {
        var out = Output()
        if done { return out }
        let held = holders == nil || !(holders ?? []).isEmpty
        if held {
            seen += Self.step
            if releasedSince != nil, loggedRelease { out.notes.append(.micBack) }
            releasedSince = nil; loggedRelease = false; loggedPlaying = false
            if seen >= Self.meetingSeen, !loggedSeen { loggedSeen = true; out.notes.append(.meetingHolds) }
            if asking { asking = false; out.hideAsk = true }
            return out
        }
        guard seen >= Self.meetingSeen else { return out }
        guard Self.systemIsQuiet(callSilentS: callSilentS) else {
            // Released, but the system sound plays (or is unknown): not a hang-up. The clock starts over.
            releasedSince = nil; loggedRelease = false
            if !loggedPlaying { loggedPlaying = true; out.notes.append(.systemPlaying) }
            if asking { asking = false; out.hideAsk = true }
            return out
        }
        loggedPlaying = false
        guard let r = releasedSince else {
            releasedSince = now
            if !loggedRelease { loggedRelease = true; out.notes.append(.released) }
            return out
        }
        let quiet = now.timeIntervalSince(r)
        if quiet >= Self.releasedFor + Self.grace { asking = false; done = true; out.action = .stop; return out }
        if quiet >= Self.releasedFor {
            asking = true
            out.action = .ask(left: Int((Self.releasedFor + Self.grace - quiet).rounded(.up)))
        }
        return out
    }

    /// Processes that are never the meeting: the speech service that listens for "Hey Siri" and dictation holds an input
    /// all the time (the perf review of 14.12 saw corespeechd counted as a meeting app), and macOS's screen capture
    /// service. Exact file names or paths, so FaceTime and a browser's helpers still count.
    public static func isSystemDaemon(path: String) -> Bool {
        let name = (path as NSString).lastPathComponent
        return name == "corespeechd" || path == "/usr/libexec/replayd"
    }
}
