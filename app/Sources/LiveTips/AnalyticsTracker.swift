import AppKit
import Foundation
import IOKit
import LiveTipsCore
import SwiftUI

/// 0.19.0 (S4, D43, D45; spec research/pacenote-analytics-spec-2026-11-17.md 9, 11.3): product analytics v2 on this Mac.
/// Every UsageLog event whose name is in the v2 catalog (rules/analytics.yaml) is tracked too, plus app_launch,
/// app_quit, sign_in, sign_out and the events the app tracks directly. What may go: Help improve Pacenote on, or the
/// event belongs to an organization whose signed policy `usage_analytics` is `on` (D45; the switch then covers the rest).
/// The queue lives in <app root>/usage/queue and goes every hour and a minute after launch (the server is idempotent
/// per batch); a 429 holds every send until its Retry-After, kept on disk (PB-338). Sign-in and sign-out events go with
/// the next batch, tagged with their account. Settings > General > Privacy > Show what is sent shows the next batches as they will go.
@MainActor
final class AnalyticsTracker {
    static let shared = AnalyticsTracker()

    private var sessions = Analytics.Sessions()
    private var timer: Timer?
    private var failures = 0
    private var nextTry = Date.distantPast
    private var sending = false
    private var lastSend = Date.distantPast
    /// The last screen opened: what `from` and the page events' organization use (it stays after the screen closes).
    private(set) var openedScreen = "launch"
    /// PB-346: the screens on show now, in the order they appeared. The stall log names `lastScreen`, so it must be a
    /// screen that is visible, or "none" (it named the last one opened, also when that window had long been closed).
    /// `id` tells two views of one screen apart (two call pages): one closing does not take the other off the list.
    private var shownScreens: [(scr: String, id: String)] = []
    /// A screen with a probe (an AppKit window the app can ask) is on show only while its probe says yes, read at the
    /// moment the log asks. Every `trackScreen` view follows its own window (`WindowSeen` in ScreenTrack: hidden with
    /// orderOut, minimized, closed or covered counts as not shown), and the owner of a window marks it (`markShown`,
    /// `screenClosed`); a direct `screen()` call alone never makes a screen the visible one.
    nonisolated(unsafe) static var visibilityProbes: [String: () -> Bool] = [:]
    var lastScreen: String { shownScreens.last { Self.visibilityProbes[$0.scr]?() ?? true }?.scr ?? "none" }
    func screenClosed(_ scr: String, id: String? = nil) { let k = id ?? scr; shownScreens.removeAll { $0.id == k } }
    func markShown(_ scr: String, id: String? = nil) {
        guard !scr.isEmpty else { return }
        let k = id ?? scr
        shownScreens.removeAll { $0.id == k }; shownScreens.append((scr, k))
    }

    static var queueDir: URL { FeatureRegistry.usageDir.appendingPathComponent("queue", isDirectory: true) }
    var queue: Analytics.Queue { Analytics.Queue(dir: Self.queueDir) }

    /// The Mac's hashed hardware id (IOPlatformUUID with Pacenote's salt), for the header and for sign-in.
    static let machineID: String? = {
        let svc = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("IOPlatformExpertDevice"))
        defer { IOObjectRelease(svc) }
        guard svc != 0, let u = IORegistryEntryCreateCFProperty(svc, kIOPlatformUUIDKey as CFString, kCFAllocatorDefault, 0)?
            .takeRetainedValue() as? String else { return nil }
        return Analytics.machine(platformUUID: u)
    }()

    /// The personal switch, read from the config at most every 10 seconds (events can come many a minute in a call).
    private var personalCache: (on: Bool, at: Date) = (false, .distantPast)
    private var personalOn: Bool {
        if Date().timeIntervalSince(personalCache.at) > 10 {
            let c = AppConfig.load(from: AppPaths.config); personalCache = (c.shareUsage && c.usageLog, Date())
        }
        return personalCache.on
    }
    private var policy: [String: String] { EntitlementsStore.shared.rights.analyticsPolicy }

    func start() {
        if SheetShots.active { return }
        sessions.launch(now: Date())
        UsageLog.onLog = { e, p in
            // UsageLog is called from any thread; analytics keeps to the main one
            if Thread.isMainThread { MainActor.assumeIsolated { AnalyticsTracker.shared.fromUsageLog(e, p) } }
            else { DispatchQueue.main.async { MainActor.assumeIsolated { AnalyticsTracker.shared.fromUsageLog(e, p) } } }
        }
        launchFacts()
        settleWhenAccountKnown()
        NotificationCenter.default.addObserver(forName: PacenoteAccount.orgsChanged, object: nil, queue: .main) { _ in
            Task { @MainActor in await AnalyticsTracker.shared.flush(why: "orgs") }
        }
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: Analytics.sendEvery, repeats: true) { _ in
            Task { @MainActor in let span = ActionTrail.span(UITimerPolicy.tickName("analytics_send")); AnalyticsTracker.shared.sweepQuality(); span.end(); await AnalyticsTracker.shared.flush(why: "hour") }
        }
        // what waited from the last run goes a minute after launch (sign-in and plan info are loaded by then)
        DispatchQueue.main.asyncAfter(deadline: .now() + 60) {
            Task { @MainActor in AnalyticsTracker.shared.sweepQuality(); await AnalyticsTracker.shared.flush(why: "launch") }
        }
    }

    /// Schema 1 names that became one v2 event with a parameter.
    private func fromUsageLog(_ e: String, _ p: [String: Any]) {
        if e.hasPrefix("provider_limit_") {
            var q = p; q["level"] = String(e.dropFirst("provider_limit_".count)); track("provider_limit", q); return
        }
        guard let spec = Analytics.catalog.events[e], !Self.direct.contains(e) else { return }
        track(e, Self.v2(e, p, spec: spec), o: orgFor(e))
    }

    /// Events of a running call carry its organization; edits on a call page that of the page (spec 3.2, D36).
    static let liveEvents: Set<String> = ["tip_action", "tip_rated", "rec_started", "rec_paused", "rec_saved", "hotkey",
                                          "presentation_mode_on", "slide_sync", "meeting_end", "speakers_merged", "update_crm",
                                          "language_offer"]
    /// Events done on a call page or an upcoming call page (they carry that page's organization).
    static let pageEvents: Set<String> = ["call_page_edited", "followup_written", "followup_copied", "followup_open_mail",
                                          "decision_added", "decision_superseded", "risk_added", "google_meet", "call_reassign",
                                          "call_reassign_notion", "meet_participants", "answer_card_saved"]
    private func orgFor(_ e: String) -> String? {
        // review 17.11: the call's organization stays a while after it ends (rec_saved and ratings come later), and only
        // for events of the call; page events only while that page is the screen in front
        if let c = callOrg, Self.liveEvents.contains(e), CallEngine.shared.isRunning || Date().timeIntervalSince(callEndedAt) < 600 { return c }
        if Self.pageEvents.contains(e), ["call_page", "upcoming_page"].contains(openedScreen) { return lastScreenOrg }
        return nil
    }
    private var lastScreenOrg: String?

    /// Events whose v2 parameters differ from schema 1: the code tracks them itself (CallEngine, PrepRunner,
    /// SheetRunner); the local log keeps its schema 1 line.
    static let direct: Set<String> = ["call_started", "call_ended", "prepare_run"]

    /// A schema 1 line as v2 takes it: `code` values as the catalog lists them (snake_case), an empty plan reads
    /// `none`, a spending limit's provider as the provider list names it.
    static func v2(_ e: String, _ p: [String: Any], spec: [String: String]) -> [String: Any] {
        var q = p
        for (k, v) in p {
            guard spec[k] == "code", let str = v as? String else { continue }
            if str.isEmpty { q[k] = e == "plan_chosen" && k == "from" ? "none" : nil; continue }
            q[k] = Analytics.snake(str)
        }
        if e == "provider_limit", let pv = q["provider"] as? String, Analytics.provider(route: pv) != "none" { q["provider"] = Analytics.provider(route: pv) }
        return q
    }

    /// One event. `o` is the organization the work belongs to (a call's, a screen's), when known.
    func track(_ e: String, _ p: [String: Any] = [:], scr: String? = nil, ms: Int? = nil, o: String? = nil) {
        if SheetShots.active { return }
        let o = (o?.isEmpty ?? true) ? nil : o
        // review 17.11: until the account is known (the session is read off the main thread at launch), events wait in
        // memory, so the launch events go signed in and the D45 rule sees the right organizations
        if settling { pending.append((e, p, scr, ms, o, Date())); return }
        record(e, p, scr: scr, ms: ms, o: o, at: Date())
        // the button behind a feature event, on the screen it was pressed on ("seen but not pressed", spec 5)
        if let a = Self.actionFor[e], !(e == "rec_uploaded" && (p["auto"] as? Bool) == true) {
            track("action", ["name": a], scr: openedScreen, o: o)
        }
    }

    private func record(_ e: String, _ p: [String: Any], scr: String?, ms: Int?, o: String?, at: Date) {
        let me = PacenoteAccount.shared.me
        guard Analytics.mayGo(o: o, defaultOrg: me?.defaultOrg?.isPersonal == false ? me?.defaultOrg?.id : nil,
                              personalOn: personalOn, orgPolicy: policy),
              let c = Analytics.clean(e, p, scr: scr) else { return }
        let (s, seq) = sessions.next(now: at)
        let ev = Analytics.Event(e: e, t: at, s: s, seq: seq, scr: scr, p: c.p, ms: ms.map { min(max($0, 0), 3_600_000) },
                                 o: o?.lowercased())
        queue.append(ev, signedIn: PacenoteAccount.shared.signedIn, owner: currentOwner)      // PB-338: the account's own events
    }

    private var settling = true
    private var pending: [(e: String, p: [String: Any], scr: String?, ms: Int?, o: String?, at: Date)] = []

    /// The account is known when /v1/me answered, or 15 seconds after launch (no session, or the server is away).
    private func settleWhenAccountKnown(waited: Double = 0) {
        if PacenoteAccount.shared.me != nil || waited >= 15 { settle(); return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
            MainActor.assumeIsolated { AnalyticsTracker.shared.settleWhenAccountKnown(waited: waited + 0.5) }
        }
    }
    private func settle() {
        guard settling else { return }
        settling = false
        let waiting = pending; pending = []
        for x in waiting { record(x.e, x.p, scr: x.scr, ms: x.ms, o: x.o, at: x.at) }
    }

    /// Feature events whose button is in the `actions` list (review 17.11: not the ones that end later or by themselves,
    /// such as a preparation's result or a call the meeting's end stopped; those buttons track their action directly).
    static let actionFor: [String: String] = [
        "call_started": "start_call",
        "followup_written": "followup_write", "followup_copied": "followup_copy", "followup_open_mail": "followup_mail",
        "search_calls": "search", "rehearsal_started": "rehearsal_start", "presentation_mode_on": "presentation_on",
        "feature_try_it": "feature_try_it", "google_connect": "connect_google", "plan_request_opened": "request_plan",
        "plan_chosen": "change_plan", "org_team_started": "start_team", "console_platform": "open_platform",
        "calendar_refresh": "refresh_calendars", "speakers_merged": "merge_speakers", "risk_added": "add_risk",
        "decision_added": "add_decision", "rec_started": "record_start", "rec_paused": "record_pause",
        "rec_uploaded": "upload_drive", "project_wizard": "add_project", "project_removed": "remove_project",
        "component_removed": "remove_component", "call_reassign": "change_project", "google_export": "export",
        "sign_in": "sign_in", "sign_out": "sign_out", "org_setup_invites": "invite"]

    /// A screen opened: `screen_view {scr, sub, from}`.
    func screen(_ scr: String, sub: String? = nil, o: String? = nil) {
        guard !scr.isEmpty else { return }          // a view shown inside another screen (the Setup tab of a call page)
        let sub = sub.map(Analytics.snake)
        if Self.visibilityProbes[scr] != nil { markShown(scr) }      // PB-346: a window the app can ask (also a repeat within 2 s)
        // SwiftUI can call onAppear twice for one view; the same screen and part within 2 seconds is one view
        if let l = lastView, l.scr == scr, l.sub == sub, Date().timeIntervalSince(l.at) < 2 { return }
        lastView = (scr, sub, Date())
        var p: [String: Any] = ["from": openedScreen]
        if let sub { p["sub"] = sub }
        // review 17.11: the screen in front changes whether or not its event may go (D45), so a page's organization never
        // sticks to events done elsewhere
        openedScreen = scr; lastScreenOrg = (o?.isEmpty ?? true) ? nil : o
        track("screen_view", p, scr: scr, o: o)
    }
    private var lastView: (scr: String, sub: String?, at: Date)?

    /// A button or menu item from the fixed list: `action {scr, name}`.
    func action(_ name: String, scr: String, o: String? = nil) {
        ActionTrail.note("action." + name)      // PB-264: a stall line after a click names the button (the fixed list only)
        track("action", ["name": name], scr: scr, o: o)
    }

    var header: Analytics.Header {
        var s = TelemetrySender.load()
        if s.install.isEmpty { s = Telemetry.ensured(s, now: Date()); TelemetrySender.save(s) }
        let v = ProcessInfo.processInfo.operatingSystemVersion
        #if arch(arm64)
        let arch = "arm64"
        #else
        let arch = "x86_64"
        #endif
        let ctx = EditLog.context()
        return Analytics.Header(install: s.install, machine: Self.machineID, appVersion: PacenoteAccount.appVersion,
                                build: Bundle.main.infoDictionary?["CFBundleVersion"] as? String,
                                osVersion: "\(v.majorVersion).\(v.minorVersion)" + (v.patchVersion > 0 ? ".\(v.patchVersion)" : ""),
                                arch: arch, uiLang: L10n.lang, rulesVersion: ctx["rules_version"] as? String)
    }

    /// Seals the open events and sends the batches, oldest first. Stops at the first failure and waits (1, 2, 4 ...
    /// minutes up to an hour) unless `force`.
    /// PB-338: the server's "not before" (Retry-After of a 429) is kept on disk and holds every send, `force` included,
    /// across a restart. Sign-in sends nothing (its events go with the next batch); `signedOnly` (sign-out) sends only the
    /// signed-in batches, one request for the account that is leaving. A batch of another account waits for that account.
    func flush(why: String, force: Bool = false, signedOnly: Bool = false) async {
        let now = Date()
        guard !sending, Analytics.flushWanted(why: why, sinceLastSend: now.timeIntervalSince(lastSend)) else { return }
        sending = true; defer { sending = false }
        // the hold file is read off the main thread (PB-164: no new file access on it)
        let q = queue
        if let until = await Task.detached(operation: { q.holdUntil(now: now) }).value { await logWaiting(hold: until, now: now); return }
        guard force || now >= nextTry else { return }
        _ = queue.seal(header, now: now)
        let me = currentOwner
        if !personalOn && policy.values.allSatisfy({ $0 != "on" }) {
            // nothing may go and nothing is kept for later (the switch is off, no organization asks for it); what another
            // account made waits for that account (its consent is judged when it signs in again)
            let n = queue.filter { _, owner, _ in Analytics.foreign(owner: owner, current: me) }
            if n > 0 { AppLog.app("telemetry send: nothing sent, sharing is off and no organization asks for it; \(n) waiting events cleared") }
            await logWaiting(hold: nil, now: now); return
        }
        if !personalOn { keepOnlyOrgShared(dropForeign: false) }
        for u in queue.batches {
            guard let b = queue.read(u), let body = try? JSONSerialization.data(withJSONObject: b.body) else { queue.remove(u); continue }
            if signedOnly && b.route != "events" { continue }
            guard Analytics.canSend(route: b.route, owner: b.owner, signedIn: PacenoteAccount.shared.signedIn, current: me) else {
                // waits for sign-in (spec 8.1) or for its own account; a batch nobody comes back for goes after 14 days
                if Analytics.foreign(owner: b.owner, current: me), Analytics.stale(fileName: u.lastPathComponent, now: now) { queue.remove(u) }
                continue
            }
            let count = (b.body["events"] as? [Any])?.count ?? 0
            let status: Int, url: URL, retryAfter: String?
            if b.route == "events" {
                url = PacenoteAccount.shared.base.appendingPathComponent("v1/telemetry/events")
                let r = try? await PacenoteAccount.shared.apiWithHeaders("POST", "/v1/telemetry/events", body: body, allowed: { true })
                status = r?.1 ?? 0; retryAfter = r?.2["retry-after"]
            } else {
                url = Telemetry.serverURL(base: PacenoteAccount.shared.base)
                let r = await post(url, body)
                status = r.0; retryAfter = r.1
            }
            AppLog.app(Analytics.sendLine(route: b.route, url: url, status: status, events: count) + " why=\(why)")
            switch queue.settle(u, status: status, retryAfter: retryAfter, failures: failures + 1, now: Date()) {
            case .next:
                if Analytics.outcome(status: status) == .done || Analytics.outcome(status: status) == .drop { failures = 0; lastSend = Date() }
            case .stop(let wait):
                failures += 1; nextTry = Date().addingTimeInterval(wait)
                await logWaiting(hold: Date().addingTimeInterval(wait), now: Date()); return
            }
        }
        await logWaiting(hold: nil, now: Date())
    }

    /// PB-338 (AC3): how many events wait, and until when the server holds them (counts only).
    private func logWaiting(hold: Date?, now: Date) async {
        let q = queue
        let w = await Task.detached(operation: { q.waiting() }).value
        AppLog.app(Analytics.waitingLine(batches: w.batches, events: w.events, holdUntil: hold, now: now))
    }

    /// PB-338: the signed-in account's id, the owner of the events made now (nil: signed out, or a session without an id).
    private var currentOwner: String? {
        guard PacenoteAccount.shared.signedIn, let id = PacenoteAccount.shared.session?.userID, !id.isEmpty else { return nil }
        return id
    }

    private func post(_ url: URL, _ body: Data) async -> (Int, String?) {
        var req = URLRequest(url: url, timeoutInterval: 20)
        req.httpMethod = "POST"; req.httpBody = body
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Pacenote", forHTTPHeaderField: "User-Agent")
        guard let (_, resp) = try? await URLSession.shared.data(for: req), let h = resp as? HTTPURLResponse else { return (0, nil) }
        return (h.statusCode, h.value(forHTTPHeaderField: "Retry-After"))
    }

    // MARK: S4 part 2: launch, update, crash, settings snapshot

    private static let kVersion = "analytics.lastVersion", kClean = "analytics.cleanQuit", kSnapshot = "analytics.snapshotAt"

    /// app_launch {cold, ms_to_ready, after_update}, perf app_ready, app_update and crash_prev_session from what the
    /// last run stored; then the day's settings_snapshot. The run is marked as not quit cleanly until quit().
    private func launchFacts() {
        let d = UserDefaults.standard, cur = PacenoteAccount.appVersion
        let facts = Analytics.launchFacts(lastVersion: d.string(forKey: Self.kVersion),
                                          cleanQuit: d.object(forKey: Self.kClean) as? Bool, current: cur)
        let ready = Self.msSinceProcessStart()
        var p: [String: Any] = ["cold": true, "after_update": facts.updatedFrom != nil]
        if let ready { p["ms_to_ready"] = ready }
        track("app_launch", p)
        if let ready { track("perf", ["what": "app_ready", "ok": true], ms: ready) }
        if let from = facts.updatedFrom { track("app_update", ["from": from, "to": cur]) }
        if facts.crashed { track("crash_prev_session") }
        d.set(cur, forKey: Self.kVersion); d.set(false, forKey: Self.kClean)
        DispatchQueue.main.asyncAfter(deadline: .now() + 30) { MainActor.assumeIsolated { AnalyticsTracker.shared.snapshotIfDue() } }
    }

    /// Milliseconds from the process start to now (kinfo_proc), nil when macOS does not say.
    static func msSinceProcessStart() -> Int? {
        var kp = kinfo_proc(), size = MemoryLayout<kinfo_proc>.stride
        var mib: [Int32] = [CTL_KERN, KERN_PROC, KERN_PROC_PID, getpid()]
        guard sysctl(&mib, 4, &kp, &size, nil, 0) == 0 else { return nil }
        let tv = kp.kp_proc.p_un.__p_starttime
        let start = Double(tv.tv_sec) + Double(tv.tv_usec) / 1_000_000
        let ms = Int((Date().timeIntervalSince1970 - start) * 1000)
        return (0...3_600_000).contains(ms) ? ms : nil
    }

    /// Once a day, at the first launch of the day: how the app is set up, as types and buckets (spec 6.2).
    /// 0.24.1 (F7): also right after every finished install and every change of the AI (`force`).
    func snapshotIfDue(now: Date = Date(), force: Bool = false) {
        let d = UserDefaults.standard
        guard force || Analytics.snapshotDue(last: d.object(forKey: Self.kSnapshot) as? Date, now: now) else { return }
        // PB-164 (fix round 7): the stores the background polls and every save keep current, no read on main
        let c = AppConfigStore.shared.config
        let reg = ProjectRegistryStore.shared.registry
        let secrets = SecretStore(service: BuildVariant.appBundleID)   // presence only, no Keychain prompt
        let orgs = PacenoteAccount.shared.me?.orgs.count ?? 0
        let p: [String: Any] = [
            "route_prep": Analytics.provider(route: c.ai.prep), "route_live": Analytics.provider(route: c.ai.tips),
            "route_notes": Analytics.provider(route: c.ai.after), "route_sheet": Analytics.provider(route: c.ai.prep),
            "fallback_chain": c.ai.autoSwitch ? min(c.ai.chain.filter(\.on).count, 100) : 0,
            "tracker_on": UserDefaults.standard.object(forKey: "moduleTracker") as? Bool ?? true,
            "recording_auto": c.recording.auto,
            "server_sync": reg.projects.contains { $0.serverSync },
            "local_llm": c.ai.localFallback,
            "theme": ["system", "light", "dark"].contains(c.appearance) ? c.appearance : "system",
            "ui_lang": L10n.lang == "uk" ? "uk" : "en",
            "projects": Analytics.bucket(reg.projects.filter { !$0.sample }.count),
            "orgs": Analytics.bucket(orgs),
            "google": GoogleService.shared.connected,
            "notion": secrets.has(.notionToken) || secrets.has(.notionOAuth),
            "hubspot": secrets.has(.hubspotKey),
            "calendars": Analytics.bucket(CalendarService.shared.calendars.count)]
        track("settings_snapshot", p)
        d.set(now, forKey: Self.kSnapshot)
    }

    /// For code that is not on the main actor (CallEngine): runs `f` on the main thread, now when already there.
    nonisolated static func onMain(_ f: @escaping @MainActor () -> Void) {
        if Thread.isMainThread { MainActor.assumeIsolated { f() } } else { DispatchQueue.main.async { MainActor.assumeIsolated { f() } } }
    }

    // MARK: S4 part 2: the call

    /// The organization of the running call (D36: where its project's calls go, else the default organization).
    private(set) var callOrg: String?
    private var callEndedAt = Date.distantPast
    private var callCounts = (tips: 0, rated: 0)
    private var seenTips = Set<String>()      // review 17.11: a reopened tips window reads the file from the start again
    private(set) var callProvider = "none"     // S5: the live route's provider, for tip_shown, first_tip and answer_tip

    /// The organization a new call of this project goes to (D36), nil when none or signed out. S5: also the upcoming page's.
    static func orgFor(project: Project?) -> String? {
        guard let me = PacenoteAccount.shared.me else { return nil }
        let o = PacenoteServer.orgForCall(stored: "", onServer: false, linkedOrg: project?.homeOrg ?? "", me: me)
        return o.isEmpty ? nil : o
    }

    /// `sheet`: the Meeting Sheet preset of the call (CallBriefSignal.sheet), read off the main thread by the start.
    func callStarted(request: [String: Any], tipsRoute: String, from: String = "", sheet: String) {
        let me = PacenoteAccount.shared.me
        let dir = (request["project_dir"] as? String) ?? ""
        // PB-164 (fix round 8): the registry and the settings as decoded (no file read on the main thread)
        let proj = dir.isEmpty ? nil : ProjectRegistryStore.shared.registry.projects.first { $0.root == dir }
        callOrg = Self.orgFor(project: proj)
        callCounts = (0, 0); seenTips = []; callProvider = Analytics.provider(route: tipsRoute)
        let rec = AppConfigStore.shared.config.recording.auto
        var p: [String: Any] = ["type": Analytics.callType(request["call_type"] as? String),
                                "sales": ((request["sales"] as? [String: Any])?["enabled"] as? Bool) ?? false,
                                "has_brief": CallBriefSignal.chosen(request), "sheet": sheet,   // PB-89
                                "provider": callProvider, "recording": rec, "ready": CallEngine.shared.startReady]
        if !from.isEmpty { p["from"] = from }          // PB-89: a value outside start_from is dropped by clean()
        if let o = callOrg, let org = me?.org(o) { p["org"] = org.isPersonal ? "personal" : "team" }
        track("call_started", p, o: callOrg)
        begin("first_tip")
    }

    /// PB-130 (Continue call): no second call_started; the counters of this part start at 0, the tips already seen stay
    /// seen (part 1 tips replayed from the tips file are not counted again), the call's organization stays.
    func callResumed(n: Int?, gapMin: Int, reason: String) {
        guard let p = Analytics.callResumed(n: n, gapMin: gapMin, reason: reason) else { return }
        callCounts = (0, 0)
        track("call_resumed", p, o: callOrg)
        begin("first_tip")
    }

    /// PB-177: `tipsFile` = the call's tips file (the one quality.py reads); its asks are counted off the main thread,
    /// with the counters and the organization taken now (an Up next start may reset them before the event goes). On a
    /// continued call `asks` is the whole call's (as call_quality has it); minutes, tips and rated are this part's.
    func callEnded(minutes: Int, recorded: Bool, lines: Int? = nil, stopMs: Int? = nil, brief: String? = nil, resumed: Int = 0,
                   tipsFile: String?, load: [String: Any]? = nil) {
        let counts = callCounts, org = callOrg
        nonisolated(unsafe) let load = load          // numbers and fixed words only, read once on the queue below
        DispatchQueue.global(qos: .utility).async {
            let asks = tipsFile.map { CallAsks.count(tipsFile: $0) } ?? 0
            let base = Analytics.callEnded(minutes: minutes, tips: counts.tips, rated: counts.rated, asks: asks, recorded: recorded,
                                           lines: lines, stopMs: stopMs, brief: brief, resumed: resumed)
            let p = Analytics.callEndedLoad(base, load)          // PB-465: the call's load as the server's buckets
            AnalyticsTracker.onMain { AnalyticsTracker.shared.track("call_ended", p, o: org) }
        }
        timers["first_tip|"] = nil; timers["answer_tip|"] = nil
        callEndedAt = Date()          // the organization stays for the call's late events (orgFor), until the next call
    }

    /// PB-93 (CQ4, spec PB-90 8), review round 7 (B1): the quality file becomes final some time after the call (CQ2 writes it once the tips engine
    /// stops, the judge later), so at launch and every hour the recent calls of every project are swept and each final,
    /// unsent file goes once. Also covers a quit before sending. Waits while the account is settling.
    func sweepQuality(now: Date = Date()) {
        if SheetShots.active || settling { return }
        // loaded once per sweep; a call's organization comes from the project whose live folder holds it (a workspace: none)
        let reg = ProjectRegistry.load(from: AppPaths.projects), qualityOn = AppConfig.load(from: AppPaths.config).shareQuality
        let roots: [(String, Project?)] = reg.projects.filter { $0.status != "archived" }.map { ($0.root, $0) }
            + reg.workspaces.map { ($0.root, nil) }
        var seen = Set<String>()
        var usage: [UsageJob] = []
        for (root, project) in roots where !root.isEmpty && seen.insert(root).inserted {
            for f in CallQualityEvents.recentFiles(live: (root as NSString).appendingPathComponent("live"), now: now) {
                usage.append(sendQuality(path: f, project: project, qualityOn: qualityOn))
            }
        }
        sendUsage(usage)
    }

    /// PB-170: one call_usage candidate (the quality file and its gate as decided on the main thread).
    struct UsageJob: Sendable { let path: String; let personalOn: Bool; let mayGo: Bool; let org: String? }
    /// PB-170 (fix round 1, B2): call_usage reads the quality file, the engine's log and the whole spend ledger, so it runs
    /// on its own serial queue (two sweeps never overlap on a file), after this sweep's call_quality writes; `track` hops
    /// back to the main thread. The ledger is read once per sweep and only when a file is due.
    private static let usageQueue = DispatchQueue(label: "pacenote.analytics.call-usage", qos: .utility)

    private func sendUsage(_ jobs: [UsageJob]) {
        guard !jobs.isEmpty else { return }
        let ledgerPath = ((AIRoute.statePath as NSString).deletingLastPathComponent as NSString).appendingPathComponent("spend-ledger.jsonl")
        Self.usageQueue.async {
            var cached: [[String: Any]]?
            let ledger = { () -> [[String: Any]] in
                if let c = cached { return c }
                let r = CallUsageEvents.rows(ledgerPath)
                cached = r
                return r
            }
            for j in jobs {
                CallUsageEvents.sendOnce(path: j.path, ledger: ledger, personalOn: j.personalOn, mayGo: j.mayGo, now: Date()) { e, p in
                    DispatchQueue.main.async { MainActor.assumeIsolated { AnalyticsTracker.shared.track(e, p, o: j.org) } }
                }
            }
        }
    }

    /// Returns the call_usage candidate of the same file (sent by `sendUsage`, off the main thread).
    private func sendQuality(path: String, project: Project?, qualityOn: Bool) -> UsageJob {
        let o = Self.orgFor(project: project)
        let me = PacenoteAccount.shared.me
        let may = Analytics.mayGo(o: o, defaultOrg: me?.defaultOrg?.isPersonal == false ? me?.defaultOrg?.id : nil,
                                  personalOn: personalOn, orgPolicy: policy)
        CallQualityEvents.sendOnce(path: path, personalOn: personalOn, qualityOn: qualityOn, mayGo: may, now: Date()) { e, p in
            track(e, p, o: o)
        }
        return UsageJob(path: path, personalOn: personalOn, mayGo: may, org: o)
    }

    /// A line of the tips file reached the window: tip_shown for a finished card (never its text), first_tip once.
    /// Only cards count (review 17.11: the file also carries acks, the deal panel, notices, retractions and context
    /// resets); each card once, by its uid.
    static let notCards: Set<String> = ["retract", "context_reset", "notice"]
    func tipLine(_ d: [String: Any]) {
        guard let raw = d["kind"] as? String, let uid = Analytics.shownTipUid(d) else { return }
        let kind = Analytics.snake(raw)
        guard (Analytics.catalog.values["tip_shown.kind"] ?? []).contains(kind), !Self.notCards.contains(kind),
              seenTips.insert(uid).inserted else { return }
        callCounts.tips += 1
        track("tip_shown", ["kind": kind, "provider": callProvider], o: callOrg)
        end("first_tip", provider: callProvider, o: callOrg)
        if kind == "answer" { end("answer_tip", provider: callProvider, o: callOrg) }   // S5: a typed question or HELP NOW to its answer
    }

    /// From the tips window: a question typed, HELP NOW, a rating (the engine logs the first two locally).
    func tipsWindow(_ what: String) {
        switch what {
        case "ask": track("ask_typed", o: callOrg); begin("answer_tip")
        case "help": track("help_now", o: callOrg); action("help_now", scr: "tips_window", o: callOrg); begin("answer_tip")
        case "rated": callCounts.rated += 1
        default: break
        }
    }

    // MARK: S4 part 2: timers and errors

    private var timers: [String: Date] = [:]

    /// A timer for `perf {what}`; `key` tells apart two of the same kind running at once (two preparations).
    func begin(_ what: String, key: String = "") { timers[what + "|" + key] = Date() }

    /// Ends the timer and tracks `perf {what, ms, provider, ok}`. A timer that never began is ignored.
    func end(_ what: String, key: String = "", provider: String? = nil, ok: Bool = true, o: String? = nil) {
        guard let t0 = timers.removeValue(forKey: what + "|" + key) else { return }
        perf(what, ms: Int(Date().timeIntervalSince(t0) * 1000), provider: provider, ok: ok, o: o)
    }

    func perf(_ what: String, ms: Int, provider: String? = nil, ok: Bool = true, o: String? = nil) {
        var p: [String: Any] = ["what": what, "ok": ok]
        if let provider { p["provider"] = provider }
        track("perf", p, ms: ms, o: o)
    }

    /// `error {area, code, provider, retry, fallback_to, fatal}`: the area and code from the fixed lists, never the text.
    func error(_ area: String, _ code: String, provider: String? = nil, retry: Int? = nil, fallbackTo: String? = nil,
               fatal: Bool = false, o: String? = nil) {
        var p: [String: Any] = ["area": area, "code": code, "fatal": fatal]
        if let provider { p["provider"] = provider }
        if let retry { p["retry"] = min(max(retry, 0), 100) }
        if let fallbackTo { p["fallback_to"] = fallbackTo }
        track("error", p, o: o)
    }

    /// At quit: app_quit, then everything is sealed for the next launch (a send at quit is not waited for).
    func quit() {
        UserDefaults.standard.set(true, forKey: Self.kClean)
        if SheetShots.active { return }
        settle()
        let mins = sessions.started.map { Int(Date().timeIntervalSince($0) / 60) } ?? 0
        track("app_quit", ["session_min": min(mins, 1440)])
        _ = queue.seal(header, now: Date())
    }

    /// Show what is sent: the batches waiting and the open events as they will go.
    func preview() -> [String: Any] {
        _ = queue.seal(header, now: Date())
        let waiting = queue.batches.compactMap { queue.read($0).map { ["route": $0.route == "events" ? "/v1/telemetry/events (signed in)" : "/v1/telemetry/batch (anonymous)", "body": $0.body] } }
        return ["note": "Pacenote analytics v2: the batches waiting to go, as they will go. Never the words of a call, names, titles or files.",
                "batches": waiting]
    }

    /// The switch turned on: read it again now.
    func switchedOn() { personalCache.at = .distantPast }

    /// The switch turned off: what waits goes away unless an organization's policy keeps it on (D45).
    func switchedOff() {
        personalCache.at = .distantPast
        // PB-338: another account's events go too (its consent cannot be checked from here: privacy wins)
        if policy.values.allSatisfy({ $0 != "on" }) { queue.clear() } else { keepOnlyOrgShared(dropForeign: true) }
    }

    /// The personal switch is off but an organization keeps analytics on (D45): only that organization's events stay
    /// (review 17.11: what was collected while the switch was on must not go after it is turned off). PB-93: the judge's
    /// scores (tip_scored, a judged call_quality) never stay: only the personal switch allows them.
    private func keepOnlyOrgShared(dropForeign: Bool) {
        _ = queue.seal(header, now: Date())
        let on = Set(policy.filter { $0.value == "on" }.keys.map { $0.lowercased() })
        let me = PacenoteAccount.shared.me
        let def = me?.defaultOrg?.isPersonal == false ? me?.defaultOrg?.id.lowercased() : nil
        let owner = currentOwner
        queue.filter { route, own, ev in
            // PB-338: this account's policy never judges another account's events: they stay (flush) or go (switch off)
            if Analytics.foreign(owner: own, current: owner) { return !dropForeign }
            return CallQualityEvents.keptWhenSwitchedOff(route: route, ev, on: on, defaultOrg: def)
        }
    }

    /// Sign-out (review 17.11, PB-338): one ordinary try for this account's events with its token (the server's hold
    /// applies, no force past it). What could not go stays, tagged with the account, and goes when that same account
    /// signs in again, never with another account's token; only untagged signed-in events (older files) are dropped.
    func signingOut() async {
        settle()
        await flush(why: "sign_out", force: true, signedOnly: true)
        _ = queue.seal(header, now: Date())
        queue.filter { route, owner, _ in !(route == "events" && owner.isEmpty) }
    }
}

/// 0.19.0 (D45): the names of the organizations whose signed policy shares usage (`usage_analytics = on`), for the line
/// under Help improve Pacenote in Settings > General > Privacy.
@MainActor
enum AnalyticsOrgLine {
    static var orgs: [String] {
        let pol = EntitlementsStore.shared.rights.analyticsPolicy
        return (PacenoteAccount.shared.me?.orgs ?? []).filter { !$0.isPersonal && pol[$0.id.lowercased()] == "on" }.map(\.name)
    }
}

/// 0.19.0 (S4): `screen_view` when a view appears and when its part (tab, step, mode) changes.
struct ScreenTrack: ViewModifier {
    let scr: String
    let sub: String?
    let o: String?
    var on = true
    @State private var token = UUID().uuidString      // PB-346: this view's own row in the visible list
    func body(content: Content) -> some View {
        content
            // PB-346: the stall log's screen follows this view's window (a panel hidden with orderOut gets no onDisappear)
            .background(WindowSeen { v in
                guard on else { return }
                if v { AnalyticsTracker.shared.markShown(scr, id: token) } else { AnalyticsTracker.shared.screenClosed(scr, id: token) }
            }.frame(width: 0, height: 0).accessibilityHidden(true))
            .onAppear { if on { AnalyticsTracker.shared.screen(scr, sub: sub, o: o) } }
            .onChange(of: sub) { _, new in if on { AnalyticsTracker.shared.screen(scr, sub: new, o: o) } }
            .onDisappear { AnalyticsTracker.shared.screenClosed(scr, id: token) }      // PB-346
    }
}

extension View {
    /// `scr` is a key of `screens` in rules/analytics.yaml and `sub` one of its parts (CoreChecks scans these calls).
    /// `on: false` for a view shown inside another screen (the Setup tab of a call page).
    func trackScreen(_ scr: String, sub: String? = nil, o: String? = nil, on: Bool = true) -> some View {
        modifier(ScreenTrack(scr: scr, sub: sub, o: o, on: on))
    }
}
