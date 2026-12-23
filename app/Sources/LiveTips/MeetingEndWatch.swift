import AppKit
import CoreAudio
import Darwin
import UserNotifications
import LiveTipsCore

/// 2026-11-10 (owner): hanging up in the meeting ends the call in Pacenote, the way Notion stops its notes, with a
/// short grace in case the guess is wrong. The signal is not silence: while you are in a meeting, Zoom, Teams, Meet in
/// the browser or the Meet app keeps the microphone open, also when you are muted, quiet or away from the Mac. Hanging
/// up closes it. Every 2 s the app asks CoreAudio which processes capture from a microphone (macOS 14.4+: the process
/// objects). Once another app has held it for 10 s during the call, 4 s without it (a device switch takes about 1 s)
/// show "The meeting has ended? Stopping in 5 s" (2026-11-11, owner: was 10 s) in the tips window and as a notification, both with Keep recording.
/// The microphone coming back hides it; otherwise the call stops as End call does. Pacenote's own recorder and screen
/// recording never count (also the macOS capture service replayd, 2026-11-17); a call with no meeting app (in person) is never stopped. Settings > Integrations >
/// Calendars > "Stop the call when the meeting ends" (on by default).
/// PB-269 (13.12: a webinar stopped by itself while it played): the microphone being released is not enough. The call
/// stops only when the system channel has also been quiet for 60 s (status.json call_silent_s; unknown counts as
/// playing); app.log says "microphone released but system audio is playing, not stopping". The decision is
/// MeetingEndPolicy in LiveTipsCore; corespeechd never counts as a meeting app.
@MainActor
final class MeetingEndWatch {
    static let shared = MeetingEndWatch()
    static let defaultsKey = "meetingEndStop"
    static let notificationId = "pn-meetend"
    static let category = "pn-meetend-cat"
    static let keepAction = "pn-meetend-keep"
    static let step = MeetingEndPolicy.step
    static let grace = MeetingEndPolicy.grace

    var enabled: Bool { UserDefaults.standard.object(forKey: Self.defaultsKey) as? Bool ?? true }
    private var timer: Timer?
    private var callKey = ""
    private var policy = MeetingEndPolicy()     // PB-269: the decision lives in LiveTipsCore (CoreChecks drive it)
    private var asking = false
    /// PB-333: status.json and the CoreAudio and process checks run here, never on the main thread (a tick took up to
    /// 113 ms there at a call's start, when coreaudiod answers slowly). Serial: one check at a time, in order.
    nonisolated static let checkQueue = DispatchQueue(label: "pacenote.meetend.check", qos: .userInitiated)
    private var checkInFlight = false
    /// The holders the last check saw, for the End call by hand line (no CoreAudio call on the main thread).
    private var lastHolders: [String]?

    func start() {
        let keep = UNNotificationAction(identifier: Self.keepAction, title: L("meetend.keep"), options: [])
        let cat = UNNotificationCategory(identifier: Self.category, actions: [keep], intentIdentifiers: [], options: [])
        UNUserNotificationCenter.current().getNotificationCategories { have in
            UNUserNotificationCenter.current().setNotificationCategories(have.filter { $0.identifier != MeetingEndWatch.category }.union([cat]))
        }
        sync()
    }

    /// PB-346: the timer runs only while a call may be live (the engine runs, or the polled state is recording or standby).
    /// With no call there is no tick at all (it woke the main thread every 2 s for nothing). The menu bar poll calls this
    /// on every status, so a call that starts arms the timer within one poll; the first check comes one `step` later, and
    /// the policy needs several seconds of a meeting holding the microphone anyway.
    func sync() {
        let ce = CallEngine.shared
        let wanted = enabled && (ce.isRunning || Self.liveStates.contains(CallLiveState.polledStatusState))
        if wanted {
            guard timer == nil else { return }
            timer = Timer.scheduledTimer(withTimeInterval: Self.step, repeats: true) { _ in let s = ActionTrail.span(UITimerPolicy.tickName("meeting_end")); MainActor.assumeIsolated { MeetingEndWatch.shared.tick() }; s.end() }
        } else if let t = timer {
            t.invalidate(); timer = nil
            if asking { hideAsk() }
            callKey = ""
        }
    }

    /// PB-333: the main thread only reads memory here. With no call (the polled status says idle and the engine is not
    /// running) nothing is read at all; with one, the status file and the microphone holders are read on `checkQueue`
    /// and the decision is taken back on the main thread in `apply`.
    func tick() {
        let ce = CallEngine.shared
        let maybeLive = ce.isRunning || Self.liveStates.contains(CallLiveState.polledStatusState)
        guard enabled, maybeLive else { if asking { hideAsk() }; callKey = ""; return }
        guard !checkInFlight else { return }
        checkInFlight = true
        let statusPath = ce.statusPath
        let running = ce.isRunning
        Self.checkQueue.async {
            let st = EngineStatus.load(path: statusPath)
            let live = running || Self.liveStates.contains(st.state)
            let holders: [String]? = live ? Self.micHolders() : []
            DispatchQueue.main.async {
                MainActor.assumeIsolated { MeetingEndWatch.shared.apply(status: st, live: live, holders: holders, wasRunning: running) }
            }
        }
    }

    nonisolated static let liveStates: Set<String> = ["recording", "standby"]

    /// One check's result, on the main thread: the same decision the tick took before PB-333.
    func apply(status st: EngineStatus, live: Bool, holders: [String]?, wasRunning: Bool = false) {
        checkInFlight = false
        // PB-346: the timer was stopped (the call ended) while this check ran; its result must not show the question again
        guard timer != nil else { return }
        let span = ActionTrail.span("meeting_end.apply"); defer { span.end() }
        // The call ended (End call by hand) while this check ran: its result is stale and must not stop anything
        if wasRunning && !CallEngine.shared.isRunning { return }
        guard enabled, live else { if asking { hideAsk() }; callKey = ""; return }
        lastHolders = holders
        let key = CallEngine.shared.appTipsFile ?? st.tipsFile ?? ""
        if key != callKey { if asking { hideAsk() }; callKey = key; policy.reset() }
        let o = policy.tick(holders: holders, callSilentS: st.callSilentS, now: Date())
        for n in o.notes {
            switch n {
            case .meetingHolds: AppLog.app("meeting end: a meeting holds the microphone (\(Self.names(holders)))")
            case .micBack: AppLog.app("meeting end: the microphone is back (\(Self.names(holders)))")
            case .released: AppLog.app("meeting end: the microphone was released")
            case .systemPlaying: AppLog.app("meeting end: microphone released but system audio is playing, not stopping")
            }
        }
        if o.hideAsk, asking { hideAsk() }
        switch o.action {
        case .none: break
        case .ask(let left): showAsk(left: left)
        case .stop: stop()
        }
    }

    /// Keep recording (the tips window or the notification): no more questions on this call.
    func keepRecording() {
        guard asking else { return }
        policy.done = true; hideAsk()
        UsageLog.log("meeting_end", ["action": "keep"])
        AppLog.app("meeting end: keep recording")
    }

    func stopNow() { guard asking else { return }; stop() }

    private func stop() {
        hideAsk()
        policy.done = true
        UsageLog.log("meeting_end", ["action": "stop"])
        AppLog.app("meeting end: stopping the call")
        CallEngine.shared.endReason = "meeting_end"     // PB-130: the call can be continued (no notice from this)
        CallEngine.shared.stop()
    }

    private func showAsk(left: Int) {
        (NSApp.delegate as? AppDelegate)?.tips?.push("window.LiveTips && LiveTips.setMeetEnd({left: \(max(0, left))})")
        guard !asking else { return }
        asking = true
        UsageLog.log("meeting_end", ["action": "ask"])
        AppLog.app("meeting end: asking, stops in \(left) s")
        let c = UNMutableNotificationContent()
        c.title = L("meetend.notif.title")
        c.body = L("meetend.notif.body", ["n": "\(Int(Self.grace))"])
        c.categoryIdentifier = Self.category
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: Self.notificationId, content: c, trigger: nil))
    }

    private func hideAsk() {
        asking = false
        (NSApp.delegate as? AppDelegate)?.tips?.push("window.LiveTips && LiveTips.setMeetEnd(null)")
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: [Self.notificationId])
    }

    /// 0.27.2: End call pressed by hand: what the watcher knew at that moment, so a call that did not stop by itself can
    /// be explained from app.log (the owner's call of 23.11 ended by hand with no meeting_end event at all).
    func noteManualEnd() {
        guard enabled else { AppLog.app("meeting end: off in Settings"); return }
        var state: String
        if policy.done {
            state = "kept recording"
        } else if policy.seen < MeetingEndPolicy.meetingSeen {
            state = "no meeting app held the microphone (" + String(Int(policy.seen)) + " s)"
        } else if policy.waitingOnSystem {
            state = "the microphone was released but system audio is playing, not stopping"
        } else if let r = policy.releasedSince {
            state = "the microphone was released " + String(Int(Date().timeIntervalSince(r))) + " s ago"
        } else {
            state = "a meeting still holds the microphone (" + Self.names(lastHolders) + ")"     // PB-333: the last check's holders
        }
        AppLog.app("meeting end: End call by hand, " + state)
    }

    /// The short names of the processes in a holders list, for app.log (never sent anywhere).
    nonisolated static func names(_ h: [String]?) -> String {
        guard let h = h else { return "unknown" }
        if h.isEmpty { return "none" }
        return Array(Set(h)).sorted().joined(separator: ", ")
    }

    /// Some process other than Pacenote and its recorder is capturing from an input device. When CoreAudio cannot
    /// say, the answer is yes: a call is never stopped on a guess.
    nonisolated static func otherAppsUseMicrophone() -> Bool { micHolders().map { !$0.isEmpty } ?? true }

    /// 0.27.2: the processes other than Pacenote capturing from an input now (file names); nil when CoreAudio cannot say.
    nonisolated static func micHolders() -> [String]? {
        let sys = AudioObjectID(kAudioObjectSystemObject)
        var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyProcessObjectList,
                                              mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(sys, &addr, 0, nil, &size) == noErr, size > 0 else { return nil }
        var objs = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(sys, &addr, 0, nil, &size, &objs) == noErr else { return nil }
        let me = getpid()
        var out: [String] = []
        for o in objs {
            var running: UInt32 = 0
            var s = UInt32(MemoryLayout<UInt32>.size)
            var a = AudioObjectPropertyAddress(mSelector: kAudioProcessPropertyIsRunningInput,
                                               mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
            guard AudioObjectGetPropertyData(o, &a, 0, nil, &s, &running) == noErr else { return nil }
            if running == 0 { continue }
            var pid: pid_t = 0
            s = UInt32(MemoryLayout<pid_t>.size)
            a.mSelector = kAudioProcessPropertyPID
            guard AudioObjectGetPropertyData(o, &a, 0, nil, &s, &pid) == noErr else { return nil }
            if pid == me || isOurs(pid, me: me) || isScreenCapture(pid) { continue }
            var buf = [CChar](repeating: 0, count: 4 * Int(MAXPATHLEN))
            let hasPath = proc_pidpath(pid, &buf, UInt32(buf.count)) > 0
            if hasPath, MeetingEndPolicy.isSystemDaemon(path: String(cString: buf)) { continue }   // PB-269: corespeechd
            out.append(hasPath ? (String(cString: buf) as NSString).lastPathComponent : "pid \(pid)")
        }
        return out
    }

    /// 2026-11-17 (owner): macOS's screen capture service. While Pacenote records the call (screen, video with sound or
    /// sound only), ScreenCaptureKit takes the Mac's sound through replayd, and replayd then holds an input for as long
    /// as the recording runs (checked on the owner's Mac: runs/ms/micdiag_1117.log). It counted as a meeting app, so
    /// hanging up never ended a recorded call. The same holds for the macOS screen recording (Shift-Cmd-5). It is never
    /// the meeting itself.
    nonisolated static func isScreenCapture(_ pid: pid_t) -> Bool {
        var buf = [CChar](repeating: 0, count: 4 * Int(MAXPATHLEN))
        guard proc_pidpath(pid, &buf, UInt32(buf.count)) > 0 else { return false }
        return String(cString: buf) == "/usr/libexec/replayd"
    }

    /// Pacenote's own processes: a child of the app (the recorder, audiocap) or a binary from its folders.
    nonisolated static func isOurs(_ pid: pid_t, me: pid_t) -> Bool {
        var p = pid
        for _ in 0..<6 {
            var info = proc_bsdinfo()
            let n = proc_pidinfo(p, PROC_PIDTBSDINFO, 0, &info, Int32(MemoryLayout<proc_bsdinfo>.size))
            guard n == Int32(MemoryLayout<proc_bsdinfo>.size) else { break }
            let parent = pid_t(info.pbi_ppid)
            if parent == me { return true }
            if parent <= 1 { break }
            p = parent
        }
        var buf = [CChar](repeating: 0, count: 4 * Int(MAXPATHLEN))
        guard proc_pidpath(pid, &buf, UInt32(buf.count)) > 0 else { return false }
        let path = String(cString: buf)
        return path.contains("/Pacenote.app/") || path.contains("/LiveTips.app/") || path.contains("/Tools/LiveTips/") || path.contains("/Tools/LiveTips-")
            || path.contains("/live-transcriber/")
    }
}
