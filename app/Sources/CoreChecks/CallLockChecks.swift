import Foundation
import PacenoteCallsCore

/// PB-145 (stage 1): the shared calls package. No call runs twice for one meeting when Pacenote and a host app are both
/// open (a real second process holds the lock), and a start from a host app opens only the live tips window.
func callLockPB145() {
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent("pb145-locks-" + UUID().uuidString, isDirectory: true)
    defer { try? FileManager.default.removeItem(at: dir) }
    let key = MeetingCallLock.calendarEventID(eventIdentifier: "EVT-1", start: Date(timeIntervalSince1970: 1_800_000_000))

    // the meeting key: the calendar event id Pacenote uses, nil for a call without one
    expect(key == "EVT-1@1800000000", "PB-145 lock: the event id format of CalendarService (\(key))")
    expect(MeetingCallLock.key(calendarEventID: nil) == nil && MeetingCallLock.key(calendarEventID: "  ") == nil,
           "PB-145 lock: a call without a calendar event takes no lock")
    expect(MeetingCallLock.key(calendarEventID: " \(key) ") == key, "PB-145 lock: the key is trimmed")
    expect(!MeetingCallLock.file(for: key, in: dir).lastPathComponent.contains("EVT"), "PB-145 lock: no event id in the file name")

    // the same meeting twice: refused with the holder's name; another meeting is free; a released lock is free again
    guard case .success(let first) = MeetingCallLock.acquire(key: key, holder: "Pacenote", in: dir) else {
        expect(false, "PB-145 lock: the first start takes the lock"); return
    }
    if case .failure(let held) = MeetingCallLock.acquire(key: key, holder: "Host", in: dir) {
        expect(held.holder == "Pacenote", "PB-145 lock: the second start names the first app (\(held.holder ?? "nil"))")
    } else { expect(false, "PB-145 lock: a second start of the same meeting is refused") }
    if case .success(let other) = MeetingCallLock.acquire(key: "EVT-2@1800003600", holder: "Host", in: dir) {
        expect(other.isHeld, "PB-145 lock: another meeting is not blocked"); other.release()
    } else { expect(false, "PB-145 lock: another meeting is not blocked") }
    // a child process started during the call (like the recorder) does not keep the meeting locked after the release
    let child = Process()
    child.executableURL = URL(fileURLWithPath: "/bin/sleep")
    child.arguments = ["20"]
    try? child.run()
    first.release()
    expect(!first.isHeld, "PB-145 lock: released")
    if case .success(let again) = MeetingCallLock.acquire(key: key, holder: "Host", in: dir) {
        expect(again.isHeld, "PB-145 lock: free again after the call ends, also with a child process alive"); again.release()
    } else { expect(false, "PB-145 lock: free again after the call ends, also with a child process alive") }
    if child.isRunning { child.terminate() }

    // a real second app: another process holds the meeting's flock; the start here is refused, and freed when it dies
    let path = MeetingCallLock.file(for: key, in: dir).path
    let other = Process()
    other.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
    other.arguments = ["-I", "-c", """
        import fcntl, os, sys, time
        fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        os.ftruncate(fd, 0); os.pwrite(fd, b"Other app\\n123\\n", 0)
        print("locked", flush=True)
        time.sleep(30)
        """, path]
    let out = Pipe()
    other.standardOutput = out
    if (try? other.run()) == nil { expect(false, "PB-145 lock: the second process starts"); return }
    let ready = String(data: out.fileHandleForReading.availableData, encoding: .utf8) ?? ""
    expect(ready.contains("locked"), "PB-145 lock: the second process holds the lock (\(ready))")
    if case .failure(let held) = MeetingCallLock.acquire(key: key, holder: "Pacenote", in: dir) {
        expect(held.holder == "Other app", "PB-145 lock: refused while another process runs the call (\(held.holder ?? "nil"))")
    } else { expect(false, "PB-145 lock: refused while another process runs the call") }
    other.terminate()
    other.waitUntilExit()
    if case .success(let after) = MeetingCallLock.acquire(key: key, holder: "Pacenote", in: dir) {
        expect(after.isHeld, "PB-145 lock: a quit or crashed app leaves no stale lock"); after.release()
    } else { expect(false, "PB-145 lock: a quit or crashed app leaves no stale lock") }

    // the start plan: from a host app only the tips window opens; Pacenote's own starts stay as they were
    let host = CallStartPlan.plan(for: .hostApp)
    expect(host.opensTipsWindow && !host.opensMeeting && !host.closesHome, "PB-145 plan: a host app start opens only the tips window")
    let own = CallStartPlan.plan(for: .pacenote(openMeeting: true)), quiet = CallStartPlan.plan(for: .pacenote(openMeeting: false))
    expect(own.opensTipsWindow && own.opensMeeting && own.closesHome, "PB-145 plan: Pacenote opens the meeting as before")
    expect(quiet.opensTipsWindow && !quiet.opensMeeting && quiet.closesHome, "PB-145 plan: openMeeting false keeps the meeting closed")

    // the refusal text in EN and UK, with the other app's name
    let i18nDir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("Resources/i18n")
    func i18n(_ lang: String) -> [String: String] {
        ((try? JSONSerialization.jsonObject(with: (try? Data(contentsOf: i18nDir.appendingPathComponent(lang + ".json"))) ?? Data())) as? [String: String]) ?? [:]
    }
    for lang in ["en", "uk"] {
        let t = i18n(lang)
        expect((t["call.heldElsewhere"] ?? "").contains("{app}") && !(t["call.heldElsewhere.unnamed"] ?? "").isEmpty,
               "PB-145 lock: the refusal in \(lang)")
    }
}
