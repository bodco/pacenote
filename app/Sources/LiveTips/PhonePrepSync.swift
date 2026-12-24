import AppKit
import LiveTipsCore

/// PB-363 (PB-29 P3, owner 24.12): the Mac prepares a call asked for on the phone ("Prepare my call"). It asks the server
/// for pending requests (`GET /v1/prep-requests?pending`) every `PN_PWA_MAC_POLL_S` seconds (default 10, the server's answer
/// wins) and when the Mac wakes, only while it runs and is signed in and never during a live call; with the feature off on
/// the server, or an older server, it asks every 10 minutes. It claims with this Mac's device id, prepares through Up next as
/// a queued run (nobody is asked anything: a phone request never opens a dialog), lets the existing phone calendar pass
/// upload the Meeting Sheet (no Verbatim, no researched pages, the same rules) and tells the server `complete` or `failed`
/// with a fixed code. Rules and the fake-server checks: LiveTipsCore/PhonePrep.swift, CoreChecks/PhonePrepChecks.swift.
///
/// The preparation shows where a preparation started on the Mac shows: the event is in Up next, with its running, ready or
/// failed state. Nothing here logs a title, a link or a sheet. Windows is a follow-up.
@MainActor
final class PhonePrepSync {
    static let shared = PhonePrepSync()

    private var started = false
    private var polling = false
    private var generation = 0
    private var state = PhonePrep.State(pollS: PhonePrep.Cadence.pollS(server: nil, env: ProcessInfo.processInfo.environment[PhonePrep.Cadence.envName]))
    private var stateAccount = ""
    private var wake: NSObjectProtocol?

    private static var demo: Bool { SheetShots.active || ProcessInfo.processInfo.environment["LT_SUPPORT_DIR"] != nil }

    func start() {
        guard !started, !Self.demo else { return }
        started = true
        wake = NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { PhonePrepSync.shared.pollSoon() }
        }
        schedule(state.delay)
    }

    /// After the Mac wakes: one poll in a few seconds (the network needs a moment), then the usual cadence.
    func pollSoon() {
        guard started, !polling else { return }
        schedule(5)
    }

    private func schedule(_ seconds: Int) {
        generation += 1
        let g = generation
        DispatchQueue.main.asyncAfter(deadline: .now() + Double(seconds)) {
            MainActor.assumeIsolated {
                guard PhonePrepSync.shared.generation == g else { return }
                let span = ActionTrail.span(UITimerPolicy.tickName("phone_prep")); defer { span.end() }
                Task { @MainActor in await PhonePrepSync.shared.poll() }
            }
        }
    }

    private var callOn: Bool { LiveStatusStore.shared.isLive || CallEngine.shared.isRunning }

    private func poll() async {
        let acct = PacenoteAccount.shared
        let who = acct.session?.email ?? ""
        if who != stateAccount { state = PhonePrep.State(pollS: state.pollS); stateAccount = who }     // another account: its own list
        let env = PhonePrep.Env(callOn: callOn, signedIn: acct.signedIn, deviceID: acct.session?.deviceID,
                                envPoll: ProcessInfo.processInfo.environment[PhonePrep.Cadence.envName])
        guard PhonePrep.mayPoll(callOn: env.callOn, signedIn: env.signedIn, deviceID: env.deviceID, polling: polling) else {
            schedule(state.delay)           // a call, a signed-out Mac: no request; the same wait again
            return
        }
        polling = true
        defer { polling = false }
        let next = await PhonePrep.tick(env, state: state, send: { method, path, body in
            guard let r = try? await acct.api(method, path, body: body) else { return nil }
            return (r.1, r.0)
        }, prepare: { [self] req in await prepare(req) }, log: { AppLog.app("phone prep: " + $0) })
        state = next
        schedule(state.delay)
    }

    // MARK: one request

    /// The event's row in the calendar, by the key the phone knows it by.
    private func event(key: String, userID: String) -> CalendarService.CalEvent? {
        CalendarService.shared.events.first { PhoneCalendar.eventKey(userID: userID, sourceKey: $0.uid ?? $0.id, start: $0.start) == key }
    }

    private func routeSetupMissing(_ r: String) -> Bool {
        let p = PrepRunner.shared
        let key = r == AIRoute.api ? p.hasAPIKey : r == AIRoute.openai ? p.hasOpenAIKey : r == AIRoute.gemini ? p.hasGeminiKey : true
        let cli = r == AIRoute.codex ? CodexAccount.cliPath != nil : PrepRunner.claudePath != nil
        return PrepFailure.setup(route: r, hasKey: key, cliInstalled: cli, signedIn: p.loggedIn) != nil
    }

    /// Why this Mac cannot (or could not) prepare: a code, never a text. The chosen AI out of credit first, then a missing
    /// route, key or Claude Code, else a plain error.
    private func troubleCode(noRequest: Bool = false) -> PhonePrep.Failure {
        let c = AIRoute.effective(AppConfigStore.shared.config)
        let chosen = c.ai.prep
        let out = SheetRunner.outWhy(chosen) != nil || SpendWatch.capped(route: chosen, config: c)
        return PhonePrep.failure(creditOut: out, setupMissing: noRequest || routeSetupMissing(chosen))
    }

    private func prepare(_ req: PhonePrep.Request) async -> PhonePrep.Prepared {
        let acct = PacenoteAccount.shared
        guard acct.signedIn, let userID = acct.session?.userID, !userID.isEmpty else { return .failed(.notSignedIn) }
        // a live call, a running preparation or one waiting in line: this one does not start (the claim is answered `busy`)
        if callOn || PrepRunner.shared.running || SheetRunner.shared.running || !UpNext.shared.queue.isEmpty { return .failed(.busy) }
        guard let ev = event(key: req.eventKey, userID: userID) else { return .failed(.error) }

        // the event in its usual place: the Up next row of this event, or a new one set up as it would be from the calendar
        let m: StartCallModel
        if let have = UpNext.shared.items.first(where: { ev.has($0.calEventID) }) {
            m = have
        } else {
            m = StartCallModel()
            m.applyEvent(ev, scanDisk: false)
        }
        m.useDefaultTargetIfEmpty()          // no project: the app's own folder, the preparation still runs (and stays on this Mac)
        guard m.prepRequest() != nil else { return .failed(troubleCode(noRequest: true)) }
        UpNext.shared.save(m)

        let project = m.project
        if let err = UpNext.shared.prepare(m, unattended: true) {
            _ = err         // the line is for the person; the server gets a code only
            AppLog.app("phone prep: not started")
            return .failed(troubleCode())
        }
        // wait for the preparation: the runner, or the line it waits in, until Up next knows how it ended
        let t0 = Date()
        var sawBusy = false
        while true {
            let busy = PrepRunner.shared.running || SheetRunner.shared.running
            sawBusy = sawBusy || busy
            let o: PhonePrep.Observed
            // An older preparation of this event can leave a `prepBase` that reads as ready: a failure mark wins, and a
            // ready state counts only after this run was seen working and has stopped.
            if m.prepFailed && !busy { o = .failed } else {
                switch UpNext.shared.prepState(m) {
                case .running: o = .running
                case .queued: o = .queued
                case .ready: o = (sawBusy && !busy) ? .ready : .idle
                case .failed: o = .failed
                case .none: o = .idle
                }
            }
            if let v = PhonePrep.settled(o, since: Date().timeIntervalSince(t0)) {
                if v == .failed { return .failed(troubleCode()) }
                break
            }
            try? await Task.sleep(nanoseconds: 1_000_000_000)
        }
        return await uploaded(for: m, project: project, eventKey: req.eventKey)
    }

    /// The sheet goes up by the phone calendar pass, only when the event's project syncs; otherwise nothing is uploaded
    /// and the answer says `local_only`.
    private func uploaded(for m: StartCallModel, project: Project?, eventKey: String) async -> PhonePrep.Prepared {
        let sync = CallSyncService.shared
        let goes = project.map { PhoneCalendar.projectGoes(syncs: sync.syncsForPhone($0), privateByDefault: $0.privateByDefault) } ?? false
        let pid: String? = goes ? await sync.projectIDForPhone(project!) : nil
        let mode = project.map { sync.mode(of: $0) } ?? .local
        let local = PhonePrep.localOnly(projectGoes: goes, hasProjectID: pid != nil, phoneSwitchOn: PhoneCalendarSync.enabled, mode: mode)
        if !local, PhoneCalendar.uploadsSheet(mode: mode) {
            await PhoneCalendarSync.shared.syncNow()
            // the sheet is on the server, or the preparation did not reach the phone: nothing is claimed as done
            if !PhoneCalendarSync.shared.holdsSheet(eventKey: eventKey) { return .failed(.error) }
        }
        return .done(localOnly: local)
    }
}
