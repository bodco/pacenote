import CryptoKit
import Darwin
import Foundation

/// One call per meeting on this Mac, whichever app starts it. Pacenote and a host app built on this package take the
/// lock of the meeting before a call starts and keep it until the call ends; the second app is refused with the name
/// of the first. The lock is a `flock` on a file per meeting in one folder per user, so it is freed by the system when
/// the holding app quits or crashes (no stale lock), and two opens in the same app conflict too.
public final class MeetingCallLock {
    /// What a refused start knows about the app that holds the meeting's call (nil when it has not written its name yet).
    public struct Held: Error, Equatable {
        public let holder: String?
    }

    /// The one folder per user both apps use, under the real home folder (a container home would give each app its own
    /// folder). A sandboxed host cannot write there without an entitlement for it and then gets no guard (the start is
    /// never refused). Tests point it elsewhere.
    public static var directory: URL = {
        let home = getpwuid(getuid()).flatMap { $0.pointee.pw_dir.map { String(cString: $0) } } ?? NSHomeDirectory()
        return URL(fileURLWithPath: home).appendingPathComponent("Library/Application Support/LiveTips/call-locks", isDirectory: true)
    }()

    /// The meeting key of a call: its calendar event id, or nil for a call without one (such a call takes no lock).
    /// Pacenote's ids: `calendarEventID(eventIdentifier:start:)` for a Mac calendar event, "g:" + the Google event id +
    /// "@" + the start in seconds for an event read from Google directly.
    public static func key(calendarEventID: String?) -> String? {
        guard let id = calendarEventID?.trimmingCharacters(in: .whitespacesAndNewlines), !id.isEmpty else { return nil }
        return id
    }

    /// The calendar event id Pacenote gives one occurrence of a Mac calendar event: the event identifier and its start
    /// in whole seconds. A host app that reads the same calendar gets the same id, so both apps lock the same meeting.
    public static func calendarEventID(eventIdentifier: String, start: Date) -> String {
        eventIdentifier + "@" + String(Int(start.timeIntervalSince1970))
    }

    /// The lock file of a meeting (a hash of its key, so no event id shows in a file name).
    public static func file(for key: String, in dir: URL = directory) -> URL {
        let hex = SHA256.hash(data: Data(key.utf8)).map { String(format: "%02x", $0) }.joined()
        return dir.appendingPathComponent(hex + ".lock")
    }

    /// Takes the meeting's lock for `holder` (the name the other app shows), or says who holds it.
    public static func acquire(key: String, holder: String, in dir: URL = directory) -> Result<MeetingCallLock, Held> {
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let path = file(for: key, in: dir).path
        // O_CLOEXEC: the recorder and the other helpers a call starts never inherit the lock
        let fd = open(path, O_RDWR | O_CREAT | O_CLOEXEC, 0o600)
        guard fd >= 0 else { return .success(MeetingCallLock(fd: -1, key: key)) }   // no folder: no guard, never a refused call
        if flock(fd, LOCK_EX | LOCK_NB) != 0 {
            let busy = errno == EWOULDBLOCK
            let who = busy ? readHolder(fd) : nil
            close(fd)
            // only "another open file holds it" refuses; any other error gives no guard rather than a refused call
            return busy ? .failure(Held(holder: who)) : .success(MeetingCallLock(fd: -1, key: key))
        }
        let line = Data((holder + "\n" + String(getpid()) + "\n").utf8)
        ftruncate(fd, 0)
        line.withUnsafeBytes { _ = pwrite(fd, $0.baseAddress, line.count, 0) }
        return .success(MeetingCallLock(fd: fd, key: key))
    }

    private static func readHolder(_ fd: Int32) -> String? {
        var buf = [UInt8](repeating: 0, count: 512)
        let n = pread(fd, &buf, buf.count, 0)
        guard n > 0, let s = String(bytes: buf[0..<n], encoding: .utf8) else { return nil }
        let name = s.split(separator: "\n").first.map(String.init)?.trimmingCharacters(in: .whitespaces) ?? ""
        return name.isEmpty ? nil : name
    }

    public let key: String
    private var fd: Int32

    private init(fd: Int32, key: String) {
        self.fd = fd
        self.key = key
    }

    /// Whether this object still holds the lock (false after `release`, and when the lock folder could not be made).
    public var isHeld: Bool { fd >= 0 }

    /// Frees the meeting for another app. The file stays: removing it while another app has it open would give the two
    /// apps two different files and no guard.
    public func release() {
        guard fd >= 0 else { return }
        ftruncate(fd, 0)
        flock(fd, LOCK_UN)
        close(fd)
        fd = -1
    }

    deinit { release() }
}
