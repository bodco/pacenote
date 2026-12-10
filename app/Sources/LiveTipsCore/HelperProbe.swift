import Foundation

/// PB-216: what one probe of the audio helper (`bin/audiocap --help`) saw. `--help` prints a line and exits 0 in well
/// under a second. A helper still running when the probe time ends is not healthy: macOS holds a downloaded, ad hoc
/// signed helper at a Gatekeeper prompt ("blocked by macOS security, waiting for approval") and it hangs in dyld
/// (PB-214). The old probe took that for a working helper and the call recorded nothing.
public enum HelperProbe {
    public enum Outcome: Equatable {
        /// exited with code 0
        case answered
        /// exited by itself with a non-zero code
        case exitedWithError(code: Int32)
        /// macOS killed it (signature, dyld)
        case killed(signal: Int32)
        /// still running when the probe time ended
        case stillRunning
        /// the process could not be started at all
        case couldNotStart
    }

    /// Why a probe failed, in a form the diagnostics card (PB-205) can map to its own cause later.
    public enum Failure: Equatable {
        /// still running at the deadline: waiting for macOS approval (Gatekeeper)
        case blockedBySecurity
        case killed
        case exited
        case notStarted
    }

    public static let probeSeconds: Double = 4

    /// `running`: still running at the deadline. `signaled`: ended by a signal. `status`: exit code or signal number.
    public static func outcome(started: Bool, running: Bool, signaled: Bool, status: Int32) -> Outcome {
        if !started { return .couldNotStart }
        if running { return .stillRunning }
        if signaled { return .killed(signal: status) }
        return status == 0 ? .answered : .exitedWithError(code: status)
    }

    public static func isHealthy(_ o: Outcome) -> Bool { o == .answered }

    public static func failure(of o: Outcome) -> Failure? {
        switch o {
        case .answered: return nil
        case .stillRunning: return .blockedBySecurity
        case .killed: return .killed
        case .exitedWithError: return .exited
        case .couldNotStart: return .notStarted
        }
    }

    /// The line for logs/recorder.log after "audio helper probe failed: ".
    public static func logNote(_ o: Outcome, stderrTail: String = "") -> String {
        let tail = stderrTail.trimmingCharacters(in: .whitespacesAndNewlines)
        let suffix = tail.isEmpty ? "" : ", stderr: " + tail
        switch o {
        case .answered: return "answered"
        case .stillRunning: return "no answer in \(Int(probeSeconds)) s, still running (blocked by macOS security, waiting for approval)" + suffix
        case .killed(let s): return "killed by signal \(s)" + suffix
        case .exitedWithError(let c): return "exited with code \(c)" + suffix
        case .couldNotStart: return "could not start" + suffix
        }
    }
}
