import AppKit
import LiveTipsCore
import SwiftUI

// PB-99 (owner 25.11, "a click shows nothing for a moment, so I click again"): Start call shows Starting at once and
// takes no second click (CallStartState, AppDelegate.launchAsync); MainThreadWatch writes every main-thread stall over
// 250 ms to logs/app.log with the screen it happened on, so the slow screens are measured on a real Mac.

/// The call being started (its model id), nil when none; the Start buttons show Starting and are disabled meanwhile.
@MainActor
final class CallStartState: ObservableObject {
    static let shared = CallStartState()
    @Published private(set) var starting: UUID?
    private let gate = PendingGate()
    private static let key = "callStart"     // a name for the gate only (not an analytics timer)

    func begin(_ id: UUID) -> Bool {
        guard gate.begin(Self.key) else { return false }
        starting = id
        (NSApp.delegate as? AppDelegate)?.armMenuTimer()      // PB-274: the 2 s poll at once for a start on battery
        return true
    }

    func end() { gate.end(Self.key); starting = nil }
}

/// A Start call button's label while its call is being started: a small spinner and "Starting...".
struct CallStartLabel: View {
    let title: String
    let busy: Bool

    var body: some View {
        if busy {
            HStack(spacing: 6) {
                PNSpinner(size: 12).accessibilityHidden(true)
                Text(L("call.starting"))
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel(L("call.starting"))
        } else {
            Text(title)
        }
    }
}

/// A probe posted to the main thread every 0.1 s from a background queue; a probe that waits more than 250 ms is one
/// stall line in app.log ("stall: main thread busy 412 ms (screen home)"). One probe at a time, so one long stall is
/// one line. A stall from about 350 ms on is always caught; the number is a lower bound (up to 0.1 s short).
/// Off in the shot harness and the command line modes (they never call start).
enum MainThreadWatch {
    private static let queue = DispatchQueue(label: "pacenote.mainwatch", qos: .utility)
    nonisolated(unsafe) private static var timer: DispatchSourceTimer?
    nonisolated(unsafe) private static var inFlight = false      // read and written on `queue` only
    nonisolated(unsafe) private static var postedAt: TimeInterval = 0     // `queue` only: when the probe in flight was posted
    nonisolated(unsafe) private static var run = StallRun()               // `queue` only (PB-344)
    // PB-472, `queue` only: the stack of a single 1 s wait, the continuous clock and the page-ins at the post, the
    // watch's last tick and its longest lateness in the wait in flight
    nonisolated(unsafe) private static var waitGate = WaitStackGate()
    nonisolated(unsafe) private static var postedContAt: TimeInterval = 0
    nonisolated(unsafe) private static var pageinsAtPost: Int?
    nonisolated(unsafe) private static var lastTick: TimeInterval = 0
    nonisolated(unsafe) private static var lateMs = 0
    nonisolated(unsafe) private static var lastBeat: TimeInterval = 0   // main thread only
    nonisolated(unsafe) private static var longest = 0                  // main thread only
    private static let wake = WakeMark()                                // PB-470: observed on `queue`, read on main

    static func start() {
        guard timer == nil, !SheetShots.active else { return }
        // PB-344: the main thread's Mach port, taken on the main thread itself (start runs at launch, MenuBar); 0 elsewhere,
        // so a wrong thread is never suspended
        let mainPort: mach_port_t = Thread.isMainThread ? pthread_mach_thread_np(pthread_self()) : 0
        let t = DispatchSource.makeTimerSource(queue: queue)
        t.schedule(deadline: .now() + 2, repeating: 0.1, leeway: .milliseconds(20))
        t.setEventHandler {
            let now = ProcessInfo.processInfo.systemUptime
            let nowCont = StallMeter.continuousNow()
            wake.observe(up: now, cont: nowCont)     // PB-470: a sleep between two ticks is a wake
            // PB-344: a run of stalls over 30 s logs the top frames of the main thread once (taken while it is busy)
            let stalled = inFlight && now - postedAt > StallMeter.budget
            if run.observe(now: now, stalled: stalled) {
                let frames = MainStack.symbols(MainStack.capture(thread: mainPort))
                AppLog.app(MainStack.line(runSeconds: Int(StallRun.after), symbols: frames))
            }
            // PB-472: the watch's own lateness in the wait in flight (its ticks come 0.1 s apart while the app is run)
            if inFlight, lastTick > 0 { lateMs = max(lateMs, Int(((now - lastTick - 0.1) * 1000).rounded())) }
            lastTick = now
            // PB-472: a single wait of 1 s writes the main thread's stack at once, while it still waits (not one that
            // crossed a sleep or began just after a wake)
            let awake = inFlight && !StallMeter.crossesSleep(posted: postedAt, ran: now, postedCont: postedContAt, ranCont: nowCont, lastWake: wake.last)
            if waitGate.observe(now: now, postedAt: awake ? postedAt : nil) {
                let state = MainStack.runState(thread: mainPort)          // before capture suspends it
                let frames = MainStack.symbols(MainStack.capture(thread: mainPort))
                let pageins = pageinsAtPost.flatMap { b in PerfSampler.pageins().map { max(0, $0 - b) } }
                var load = [0.0, 0.0, 0.0]
                if getloadavg(&load, 3) < 1 { load[0] = 0 }
                AppLog.app(MainStack.waitLine(waitMs: Int(((now - postedAt) * 1000).rounded()), state: state, lateMs: max(0, lateMs),
                                              pageins: pageins, load: load[0], cores: ProcessInfo.processInfo.activeProcessorCount,
                                              symbols: frames))
            }
            guard !inFlight else { return }
            inFlight = true
            let posted = now
            postedAt = posted
            // PB-470: the continuous clock (runs while the Mac sleeps) and the main thread's CPU, both at the post
            let postedCont = StallMeter.continuousNow()
            let cpuBefore = PerfSampler.threadSeconds(mainPort)
            postedContAt = postedCont                       // PB-472
            pageinsAtPost = PerfSampler.pageins()
            lateMs = 0
            DispatchQueue.main.async {
                let ran = ProcessInfo.processInfo.systemUptime
                let ranCont = StallMeter.continuousNow()
                let slept = StallMeter.crossesSleep(posted: posted, ran: ran, postedCont: postedCont, ranCont: ranCont, lastWake: wake.last)
                if let ms = StallMeter.stall(posted: posted, ran: ran, postedCont: postedCont, ranCont: ranCont, lastWake: wake.last) {
                    let screen = MainActor.assumeIsolated { AnalyticsTracker.shared.lastScreen }
                    // PB-264 (acceptance 3): the last action before the stall (the longest timed step inside the wait, or the
                    // newest click or tick before it), so the next report names the culprit and not only the screen
                    let action = ActionTrail.shared.describe(posted: posted, ran: ran)
                    // PB-470: the main thread's own CPU in the wait: near the wait it worked, far under it it was not run
                    let cpu = cpuBefore.flatMap { b in PerfSampler.threadSeconds(mainPort).map { max(0, Int((($0 - b) * 1000).rounded())) } }
                    AppLog.app(StallMeter.line(ms: ms, screen: screen, action: action, cpuMs: cpu))
                } else if slept, let ms = StallMeter.stall(posted: posted, ran: ran) {
                    // PB-470: the Mac slept (or was waking): one line for the report, no stall
                    let s = StallMeter.asleep(postedUp: posted, ranUp: ran, postedCont: postedCont, ranCont: ranCont, lastWake: wake.last)
                    AppLog.app(StallMeter.sleptLine(waitMs: ms, asleepS: Int(s.rounded())))
                }
                // review round 10 (acceptance 6): one heartbeat a minute with the longest wait since the last one
                if !slept { longest = max(longest, Int(((ran - posted) * 1000).rounded())) }
                if lastBeat == 0 { lastBeat = ran }
                if StallMeter.heartbeatDue(last: lastBeat, now: ran) {
                    let screen = MainActor.assumeIsolated { AnalyticsTracker.shared.lastScreen }
                    AppLog.app(StallMeter.heartbeatLine(longestMs: longest, screen: screen))
                    lastBeat = ran; longest = 0
                }
                queue.async { inFlight = false }
            }
        }
        timer = t
        t.resume()
    }
}
