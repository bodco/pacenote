import Darwin
import Foundation
import os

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

    /// PB-264 (acceptance 3): the same line with the last action before the stall ("last action update.live_check 598 ms",
    /// from `ActionTrail.describe`); tools/stall_report.py keeps the screen column clean and counts the actions.
    public static func line(ms: Int, screen: String, action: String?) -> String {
        guard let action, !action.isEmpty else { return line(ms: ms, screen: screen) }
        return "stall: main thread busy \(ms) ms (screen \(screen), last action \(action))"
    }

    /// PB-470: the same line ending with the main thread's own CPU time in the wait ("main cpu 1250 ms"): near the wait,
    /// the main thread worked; far under it, it was not run (another process had the CPU) or it waited for a lock or a
    /// file. nil (no reading) is the line without it.
    public static func line(ms: Int, screen: String, action: String?, cpuMs: Int?) -> String {
        let base = line(ms: ms, screen: screen, action: action)
        guard let cpuMs else { return base }
        return String(base.dropLast()) + ", main cpu \(cpuMs) ms)"
    }

    /// PB-470 (owner's Mac, 28.12 to 30.12): stall lines on the second the Mac went to sleep or left a dark wake. The
    /// probe's clock (`systemUptime`) stops while the Mac sleeps, the continuous clock (`continuousNow`) does not.
    /// The seconds the Mac slept during a wait: the continuous clock ran ahead of the uptime clock (both in seconds).
    public static func asleep(postedUp: TimeInterval, ranUp: TimeInterval, postedCont: TimeInterval, ranCont: TimeInterval,
                              lastWake: TimeInterval?) -> TimeInterval {
        max(0, (ranCont - postedCont) - (ranUp - postedUp))
    }

    /// A gap of the clocks under this is clock noise, not sleep; a wait that began this soon after a wake is the Mac
    /// waking (apps are thawed seconds after a dark wake begins), not the main thread busy.
    public static let sleepSlack: TimeInterval = 0.5
    public static let afterWake: TimeInterval = 15

    /// The stall of a probe with both clocks: nil when within `budget`, when the wait crossed a sleep, or when it began
    /// within `afterWake` seconds after the last wake (`lastWake`, on the continuous clock).
    public static func stall(posted: TimeInterval, ran: TimeInterval, postedCont: TimeInterval, ranCont: TimeInterval,
                             lastWake: TimeInterval?, budget: TimeInterval = budget) -> Int? {
        guard !crossesSleep(posted: posted, ran: ran, postedCont: postedCont, ranCont: ranCont, lastWake: lastWake) else { return nil }
        return stall(posted: posted, ran: ran, budget: budget)
    }

    public static func crossesSleep(posted: TimeInterval, ran: TimeInterval, postedCont: TimeInterval, ranCont: TimeInterval,
                                    lastWake: TimeInterval?) -> Bool {
        if asleep(postedUp: posted, ranUp: ran, postedCont: postedCont, ranCont: ranCont, lastWake: lastWake) > sleepSlack { return true }
        if let w = lastWake, postedCont <= w + afterWake, ranCont >= w { return true }
        return false
    }

    /// The line written instead of a stall for a wait that crossed sleep (no screen, no action: nothing ran).
    public static func sleptLine(waitMs: Int, asleepS: Int) -> String {
        "watch: a wait of \(waitMs) ms crossed sleep (\(asleepS) s asleep), not a stall"
    }

    /// Seconds on a clock that keeps running while the Mac sleeps (CLOCK_MONOTONIC on Darwin).
    public static func continuousNow() -> TimeInterval { Double(clock_gettime_nsec_np(CLOCK_MONOTONIC)) / 1e9 }

    /// Review round 10 (acceptance 6): one line a minute while the watch runs, so a window with no stall line is told
    /// apart from a window where the app did not run (tools/stall_report.py --rest needs one for every minute).
    public static let heartbeatEvery: TimeInterval = 60
    public static func heartbeatLine(longestMs: Int, screen: String) -> String {
        "watch: alive, longest wait \(longestMs) ms (screen \(screen))"
    }
    /// Whether a heartbeat is due at `now` (seconds, monotonic) after the last one at `last`.
    public static func heartbeatDue(last: TimeInterval, now: TimeInterval) -> Bool { now - last >= heartbeatEvery }
}

/// PB-470: the last wake of the Mac as the watch sees it: between two of its ticks the continuous clock ran ahead of the
/// uptime clock (the Mac slept). `observe` runs on the watch's queue, `last` is read on the main thread.
public final class WakeMark: @unchecked Sendable {
    private let lock = NSLock()
    private var gap: TimeInterval?          // continuous minus uptime at the last tick
    private var wake: TimeInterval?
    public init() {}

    /// `up`: systemUptime; `cont`: StallMeter.continuousNow, read together.
    public func observe(up: TimeInterval, cont: TimeInterval) {
        lock.lock(); defer { lock.unlock() }
        let g = cont - up
        if let old = gap, g - old > StallMeter.sleepSlack { wake = cont }
        gap = g
    }

    /// The continuous clock's time of the last wake; nil before any.
    public var last: TimeInterval? { lock.lock(); defer { lock.unlock() }; return wake }
}

/// PB-264 (acceptance 3): what the main thread did last, so a stall line names the work and not only the screen. Timers
/// and clicks put a name here (a fixed identifier like "menu_bar.refresh", never a title, a file or a person); a
/// measured section also keeps how long it ran. Thread safe (the watch reads it on the main thread, spans end there too).
public final class ActionTrail: @unchecked Sendable {
    public struct Entry: Equatable, Sendable {
        public let name: String
        public let ended: TimeInterval     // seconds, the monotonic clock of StallMeter (systemUptime)
        public let ms: Int
        public init(name: String, ended: TimeInterval, ms: Int) { self.name = name; self.ended = ended; self.ms = ms }
    }

    /// A section that runs on the main thread: `let s = ActionTrail.span("menu_bar.refresh"); defer { s.end() }`.
    /// PB-274 (acceptance 3): each span is also an os_signpost interval ("span", category "ticks"), so Instruments and
    /// `log stream --signpost` show which tick ran; the trail keeps the name for the stall line.
    public struct Span {
        let trail: ActionTrail
        let name: String
        let started: TimeInterval
        let signpost: OSSignpostIntervalState
        public func end() {
            let now = ActionTrail.now()
            ActionTrail.signposter.endInterval("span", signpost)
            trail.record(name, ended: now, ms: Int(((now - started) * 1000).rounded()))
        }
    }

    static let signposter = OSSignposter(subsystem: "pacenote", category: "ticks")
    public static let shared = ActionTrail()
    /// Sections shorter than this are not kept (a busy tick must not push the culprit out of the ring).
    public static let keepOverMs = 10
    public static let capacity = 24
    private let lock = NSLock()
    private var entries: [Entry] = []

    public init() {}

    public static func now() -> TimeInterval { ProcessInfo.processInfo.systemUptime }
    public func span(_ name: String) -> Span {
        let clean = Self.clean(name)
        let state = Self.signposter.beginInterval("span", id: Self.signposter.makeSignpostID(), "\(clean, privacy: .public)")
        return Span(trail: self, name: name, started: Self.now(), signpost: state)
    }
    public static func span(_ name: String) -> Span { shared.span(name) }

    /// A click or a state change (not a measured section): kept always, with 0 ms.
    public func note(_ name: String, at: TimeInterval = ActionTrail.now()) { push(Entry(name: Self.clean(name), ended: at, ms: 0)) }
    public static func note(_ name: String) { shared.note(name) }

    public func record(_ name: String, ended: TimeInterval, ms: Int) {
        guard ms >= Self.keepOverMs else { return }
        push(Entry(name: Self.clean(name), ended: ended, ms: ms))
    }

    public var all: [Entry] { lock.lock(); defer { lock.unlock() }; return entries }

    private func push(_ e: Entry) {
        lock.lock(); defer { lock.unlock() }
        entries.append(e)
        if entries.count > Self.capacity { entries.removeFirst(entries.count - Self.capacity) }
    }

    /// Only letters, digits and `._-` stay (nothing a person typed ends up in app.log).
    public static func clean(_ s: String) -> String {
        String(s.unicodeScalars.map { c -> Character in
            (c.isASCII && (CharacterSet.alphanumerics.contains(c) || "._-".unicodeScalars.contains(c))) ? Character(c) : "_"
        }.prefix(48))
    }

    /// The culprit of a stall whose probe was posted at `posted` and ran at `ran`: the longest section that ended inside
    /// that wait ("update.live_check 598 ms"), else the newest entry before it with its age ("action.show_tips 2 s ago",
    /// up to a minute), else nil.
    public static func describe(_ entries: [Entry], posted: TimeInterval, ran: TimeInterval) -> String? {
        let inside = entries.filter { $0.ended >= posted && $0.ended <= ran + 0.05 }
        if let top = inside.max(by: { $0.ms < $1.ms }), top.ms > 0 { return "\(top.name) \(top.ms) ms" }
        if let last = inside.last { return last.name }
        if let before = entries.filter({ $0.ended < posted }).max(by: { $0.ended < $1.ended }) {
            let age = Int((posted - before.ended).rounded())
            if age <= 60 { return "\(before.name) \(age) s ago" }
        }
        return nil
    }

    public func describe(posted: TimeInterval, ran: TimeInterval) -> String? {
        Self.describe(all, posted: posted, ran: ran)
    }
}

/// PB-164 (fix round 8, acceptance 6): one call page switch, from the click that changed the screen to the moment the
/// page shows its call's data, as one app.log line ("call page: switch 84 ms"). No title, file or name in it.
public enum SwitchTiming {
    /// The switch time in milliseconds. `changed`: when the screen changed; `appeared`: when the page appeared (used
    /// when the change is older than `window`, e.g. a page reopened by a reload); `shown`: when its data was shown.
    public static func ms(changed: TimeInterval, appeared: TimeInterval, shown: TimeInterval, window: TimeInterval = 5) -> Int {
        let start = (appeared - changed) >= 0 && (appeared - changed) <= window ? changed : appeared
        return max(0, Int(((shown - start) * 1000).rounded()))
    }
    public static func line(ms: Int, cached: Bool) -> String { "call page: switch \(ms) ms" + (cached ? " (cached)" : "") }
    /// The app.log line back to its milliseconds (tools/stall_report.py reads the same shape).
    public static func parse(_ line: String) -> Int? {
        guard let r = line.range(of: "call page: switch ") else { return nil }
        return Int(line[r.upperBound...].prefix { $0.isNumber })
    }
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

/// PB-164: nanosecond file metadata stamp for cache invalidation (modification time, size, inode).
public struct FileStamp: Equatable, Sendable {
    public let mtimeSec: Int
    public let mtimeNsec: Int
    public let size: Int64
    public let inode: UInt64

    public init(mtimeSec: Int, mtimeNsec: Int, size: Int64, inode: UInt64) {
        self.mtimeSec = mtimeSec
        self.mtimeNsec = mtimeNsec
        self.size = size
        self.inode = inode
    }

    public static func of(path: String) -> FileStamp? {
        if case .stamp(let s) = probe(path: path) { return s }
        return nil
    }

    /// PB-164 (fix round 4): `missing` only when the file (or its folder) is not there; any other stat error is
    /// `failed`, so a cache keeps its last good copy instead of taking the defaults.
    public enum Probe: Equatable { case missing, failed, stamp(FileStamp) }

    public static func probe(path: String) -> Probe {
        var st = stat()
        guard stat(path, &st) == 0 else { return errno == ENOENT || errno == ENOTDIR ? .missing : .failed }
        return .stamp(FileStamp(mtimeSec: st.st_mtimespec.tv_sec, mtimeNsec: st.st_mtimespec.tv_nsec,
                                size: st.st_size, inode: st.st_ino))
    }
}

/// PB-164: whether a call is live is computed once per timer tick and reused across all upcoming meetings.
public enum CallLiveState {
    public static let liveStates: Set<String> = ["recording", "standby", "loading_model"]

    public static func isLive(engineRunning: Bool, statusState: String) -> Bool {
        engineRunning || liveStates.contains(statusState)
    }

    /// Matches one upcoming call against the live call using only in-memory values (no disk reads).
    public static func matchesLive(callLive: Bool, engineCallID: UUID?, engineEventID: String?, engineTitleKey: String,
                                   itemID: UUID, itemEventID: String?, itemTitleKey: String,
                                   itemDate: Date, now: Date) -> Bool {
        guard callLive else { return false }
        if engineCallID == itemID { return true }
        if let a = itemEventID, let b = engineEventID { return a == b }
        return !engineTitleKey.isEmpty && engineTitleKey == itemTitleKey && abs(itemDate.timeIntervalSince(now)) < 2 * 3600
    }

    /// PB-264: the recorder's state as the last status poll saw it, readable from any thread without a file read. The
    /// menu bar poll (every 2 s, off the main thread) sets it; Settings' 3 s "is a call live" timers and the update checks
    /// read it, so they never open status.json on the main thread (0.32.0: "stall: main thread busy 250-920 ms (screen settings)").
    public static func setPolled(state: String) { polledLock.lock(); polledState = state; polledLock.unlock() }
    public static var polledStatusState: String { polledLock.lock(); defer { polledLock.unlock() }; return polledState }
    private static let polledLock = NSLock()
    nonisolated(unsafe) private static var polledState = "idle"

    /// Review round 10, finding 4: a Transcribe run waits while a call runs here. The recorder's own state and a start
    /// in progress are in memory and count at once (a start's file steps run in the background, so the recorder is not
    /// running yet while it prepares); the polled status (`polledLive`) adds a recorder this app does not own.
    public static func blocksTranscribe(engineRunning: Bool, startPending: Bool, polledLive: Bool) -> Bool {
        engineRunning || startPending || polledLive
    }
}

/// Review round 10: keeps the config and project caches current off the main thread, so a main-thread
/// `AppConfig.load` / `ProjectRegistry.load` is a memory read (`mainServesCache`). Its own serial queue, apart from the
/// status poll: a slow file there never holds the config back. One refresh at a time; a tick while one runs is skipped.
public enum ConfigRefresh {
    private static let queue = DispatchQueue(label: "pacenote.config-refresh", qos: .utility)
    private static let lock = NSLock()
    nonisolated(unsafe) private static var running = false

    /// Reads both files on the refresh queue (a cache hit when unchanged: one `stat` each). `done` runs on that queue.
    /// Returns false when a refresh is already running (this one is skipped).
    @discardableResult
    public static func refresh(config: URL, projects: URL, done: (@Sendable () -> Void)? = nil) -> Bool {
        lock.lock()
        if running { lock.unlock(); return false }
        running = true
        lock.unlock()
        queue.async {
            _ = AppConfig.load(from: config)
            _ = ProjectRegistry.load(from: projects)
            lock.lock(); running = false; lock.unlock()
            done?()
        }
        return true
    }

    /// The first read at launch, then main-thread loads serve memory from here on.
    public static func start(config: URL, projects: URL) {
        _ = AppConfig.load(from: config)
        _ = ProjectRegistry.load(from: projects)
        AppConfig.mainServesCache = true
        ProjectRegistry.mainServesCache = true
    }
}

/// The preset Get ready suggests for a call with no remembered setup. PB-164 (fix round 2): `hasEarlierSheet` is
/// asked only for a sales call and is answered from the preloaded series (read off the main thread).
public enum SheetPresetRule {
    public static func suggested(callType: String, title: String, salesActive: Bool,
                                 hasEarlierSheet: () -> Bool, audience: String) -> String {
        let t = title.lowercased()
        if callType == "interview" { return "interview" }
        if callType == "presentation" { return "internal_presentation" }
        if t.contains("stand") || t.contains("daily") || t.contains("стендап") { return "standup" }
        if salesActive { return hasEarlierSheet() ? "repeat_call" : "sales_intro" }
        if audience == "client" { return "client_sync" }
        return "blank"
    }
}

/// PB-164 (fix round 2): Get ready reads the call's sheet before its window opens; a second plain click on the same
/// call meanwhile (same model, or the same calendar event as PB-99) is dropped.
public enum SheetOpening {
    public static func isPending(id: UUID, event: String?, pending: [UUID: (token: UUID, event: String?)]) -> Bool {
        if pending[id] != nil { return true }
        guard let e = event, !e.isEmpty else { return false }
        return pending.values.contains { $0.event == e }
    }
}

/// PB-164 (fix round 2): work that must wait for a first background read (the AI lookups at launch). Callers that
/// arrive before `open()` are queued and handed back by it; after that `enter` says run now.
public struct PrimeGate<Waiter> {
    public private(set) var isOpen = false
    private var waiters: [Waiter] = []
    public init() {}

    /// true: open, run it now. false: queued until `open()`.
    public mutating func enter(_ w: Waiter) -> Bool {
        if isOpen { return true }
        waiters.append(w)
        return false
    }

    /// Opens the gate and returns the queued waiters in arrival order (once; a second call returns none).
    public mutating func open() -> [Waiter] {
        isOpen = true
        let w = waiters
        waiters = []
        return w
    }
}

/// PB-164: PrompterController.tick stops doing work when no call is running.
public enum PrompterTickPolicy {
    public static func shouldTick(isDemo: Bool, callEnded: Bool, engineRunning: Bool,
                                  statusState: String?, hasSeenStatus: Bool) -> Bool {
        if callEnded { return false }
        if isDemo { return true }
        if engineRunning { return true }
        if !hasSeenStatus { return true }
        return CallLiveState.isLive(engineRunning: false, statusState: statusState ?? "idle")
    }

    /// PB-164 (fix round 2): after End call a slower timer replaces the live tick while the window stays open.
    public static let afterCallInterval: TimeInterval = 2

    /// What one after-call tick does: the feeds (last transcript lines, translations, speaker names) every tick;
    /// the after-call screen every 10 s (5 ticks, the same cadence as before the live tick stopped), only once it is up.
    /// The after-call timer runs only for a window that is still open (QA: closed windows kept reading files).
    public static func afterCallRuns(windowClosed: Bool) -> Bool { !windowClosed }

    public static func afterCallStep(tick: Int, afterShown: Bool) -> (drain: Bool, pushAfter: Bool) {
        (true, afterShown && tick > 0 && tick % 5 == 0)
    }

    /// PB-333 (tester 0.34.2: about 0.3 s main-thread stalls every 1 to 2 s, most of them after the call had ended): the
    /// after-call refresh of a finished call ends. Every 2 s while something still moves (the transcript's tail, the
    /// translations, the notes), every 10 s after 2 quiet minutes, and it stops when quiet 21 minutes after it started: Google Meet's
    /// last try to name the speakers is 20 minutes after the end (MeetAfterCall.waits). The window becoming the key
    /// window again runs it once more (a new bounded run), and the notes and the follow-up push their own changes.
    public enum AfterCallPhase: Equatable { case fast, slow, stop }
    public static let afterCallQuiet: TimeInterval = 120
    public static let afterCallSlowEvery = 5          // ticks of 2 s: every 10 s
    public static let afterCallMaxRun: TimeInterval = 21 * 60

    /// `sinceStart`: seconds since this run of the after-call refresh began; `sinceChange`: since a drain last found
    /// something new (or since the start when nothing came yet).
    /// Fix round 1: it stops only when also quiet, so a transcript tail still arriving after 21 min keeps the window fresh.
    public static func afterCallPhase(sinceStart: TimeInterval, sinceChange: TimeInterval) -> AfterCallPhase {
        guard sinceChange >= afterCallQuiet else { return .fast }
        return sinceStart >= afterCallMaxRun ? .stop : .slow
    }

    /// Whether this tick runs in `phase` (the slow phase runs on every 5th tick, where the 10 s screen refresh also falls).
    public static func afterCallTickRuns(_ phase: AfterCallPhase, tick: Int) -> Bool {
        switch phase {
        case .fast: return true
        case .slow: return tick % afterCallSlowEvery == 0
        case .stop: return false
        }
    }
}

/// PB-164 (fix round 7): writes an export (Transcribe > Markdown or Word) whole or not at all; the reason when it
/// failed, nil when written. Called off the main thread.
public enum ExportWrite {
    public static func write(_ data: Data, to url: URL) -> String? {
        MainThreadIOGuard.check("ExportWrite.write")
        do { try data.write(to: url, options: .atomic); return nil } catch { return error.localizedDescription }
    }
}

/// PB-164: optional main-thread file I/O guard for tests and debug runs (LT_ASSERT_NO_MAIN_IO=1).
public enum MainThreadIOGuard {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var _enforce = ProcessInfo.processInfo.environment["LT_ASSERT_NO_MAIN_IO"] == "1"
    nonisolated(unsafe) private static var _onViolation: ((String) -> Void)?

    public static var enforce: Bool {
        get { lock.lock(); defer { lock.unlock() }; return _enforce }
        set { lock.lock(); defer { lock.unlock() }; _enforce = newValue }
    }

    public static var onViolation: ((String) -> Void)? {
        get { lock.lock(); defer { lock.unlock() }; return _onViolation }
        set { lock.lock(); defer { lock.unlock() }; _onViolation = newValue }
    }

    public static func check(_ operation: String) {
        guard Thread.isMainThread else { return }
        lock.lock()
        let active = _enforce
        let handler = _onViolation
        lock.unlock()
        guard active else { return }
        if let handler {
            handler(operation)
        } else {
            assertionFailure("PB-164 main-thread file I/O: \(operation)")
        }
    }
}
