import AppKit
import UserNotifications
import Foundation
import LiveTipsCore

/// 0.10.0 (Meeting Sheet, phase 3): Prepare builds a Meeting Sheet for every call type except Transcript.
/// Runs the Python sidecar (`python -m livetips_m0.sheet build|refresh --request <json>`, the same python and engine
/// folder as the packed preparation), reads its progress lines and publishes the state the Meeting Sheet screens bind
/// to (progress, stage, per-source status, passes). One build at a time: the Up next queue waits on
/// `PrepRunner.shared.running`, which this runner mirrors, so the existing UI (Up next, the tips window, Brief tab)
/// keeps working before the new screens land. The sidecar also writes the files the live call reads today
/// (<base>.brief.md as a generated copy of the sheet, cards, facts, slides, agenda), see sheet/derive.py.
///
/// Route rule (PM, 12.11): the route is Settings > AI > Preparation and is never switched silently. When it cannot
/// run, an interactive Prepare asks (`pendingSwitch`, shown by the UI; an alert until the UI takes it over), a
/// queued one without a person switches and the sheet's report says so.
@MainActor
final class SheetRunner: ObservableObject {
    static let shared = SheetRunner()

    struct SourceState: Equatable {
        var id: String
        var access: String = ""
        var status: String = ""          // checking | ok | reading | read | failed | skipped
    }

    struct PendingSwitch: Identifiable {
        let id = UUID()
        let from: String
        let to: String
        let reason: String
        fileprivate let job: Job
        var callID: UUID? { job.prep.callID }
    }

    fileprivate struct Job {
        var prep: PrepRunner.Request
        var base: String
        var refresh: Bool
        var interactive: Bool
        var route: String
        var switchedFrom: String?
        var switchReason: String?
        var live = false                 // 0.10.0 (round 2): Prepare again during this very call
        var tried: [String] = []         // 0.10.0 (AI chain): the AIs this build already tried (app and engine)
    }

    @Published var running = false
    @Published var progress: Double = 0
    @Published var stage = ""
    @Published var detail = ""
    @Published var sources: [String: SourceState] = [:]
    @Published var pass = 0
    @Published var passes = 0
    @Published var sheetPath: String?
    @Published var base: String?
    @Published var result = ""
    @Published var lastOutcome: [String: Any] = [:]
    @Published var pendingSwitch: PendingSwitch?
    @Published var callID: UUID?
    // 0.10.0 (Meeting Sheet, hardening): the UI shows `pendingSwitch` itself (SheetSwitchPrompt in the build views
    // and on the call page); never a modal alert (during a call it would sit over everything). 0.26.0 (block 3): the
    // unused alert fallback is gone.
    /// 0.10.0 (Meeting Sheet, hardening): a route switched without asking (during a call, or queued with nobody there);
    /// shown as a line in the build views and as a notification banner, never a modal. The report has it too.
    @Published var switchNotice: String?
    /// 0.10.0 (Meeting Sheet, hardening): bumped by every begin / cancel, so a build that waited on the Google links
    /// does not start after Stop.
    private var generation = 0
    /// 0.10.0 (Meeting Sheet, phase 4, ui agent): what Quick / Expert chose for a call (preset, blocks, sources, goal,
    /// participants, language, route, plan, method, focus), by call id; laid over the request built here.
    static var overrides: [UUID: [String: Any]] = [:]
    /// 0.10.0 (Meeting Sheet, round 2): Retry / Skip of the build screen (S5) for the running build. The sidecar reads
    /// {"actions": [{"action": "retry" | "skip", "source_id": "s3"}]} between sources and before every pass.
    static var controlPath: String?

    private var process: Process?
    private var buffer = Data()
    private var startedAt = Date()
    private var job: Job?

    // MARK: who goes through the sheet

    /// Every call type except Transcript (no preparation at all). The rule lives in LiveTipsCore (SheetPipeline).
    nonisolated static func handles(callType: String) -> Bool { SheetPipeline.builds(callType: callType) }
    static func handles(_ r: PrepRunner.Request) -> Bool { handles(callType: r.callType) }

    /// A preparation for the call being recorded right now (LivePrep: Prepare again / a correction during the call).
    /// 0.10.0 (round 2): it goes through the sheet too, as a refresh of the call's sheet (SheetPipeline.isRefresh).
    static func isLivePrep(_ r: PrepRunner.Request) -> Bool {
        guard r.callID != nil, CallEngine.shared.isRunning else { return false }
        return PrepRunner.joinsLiveCall(prepFor: r.callID, liveCall: CallEngine.shared.currentCallID)
    }

    static func baseName(live: String, date: Date, title: String) -> String {
        let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd-HHmm"
        return (live as NSString).appendingPathComponent("prep-\(f.string(from: date))-\(StartCallModel.slugify(title))")
    }

    /// The preset for a call: the PM's choice for the series (sheet.preset.<series>), else from the call settings.
    static func preset(callType: String, audience: String, sales: Bool, title: String, earlier: Bool) -> String {
        SheetPipeline.preset(callType: callType, sales: sales, title: title, earlier: earlier,
                             seriesChoice: UserDefaults.standard.string(forKey: "sheet.preset." + EditLog.seriesKey(title)))
    }

    // MARK: routes

    static func usable(_ r: String, config c: AppConfig) -> Bool {
        let p = PrepRunner.shared
        let ok: Bool
        switch r {
        case AIRoute.codex: ok = CodexAccount.cliPath != nil
        case AIRoute.openai: ok = p.hasOpenAIKey
        case AIRoute.gemini: ok = p.hasGeminiKey
        case AIRoute.api: ok = p.hasAPIKey
        case AIRoute.local: ok = true
        default: ok = PrepRunner.claudePath != nil && p.loggedIn != false
        }
        return ok && !SpendWatch.capped(route: r, config: c)
    }

    /// The first other route that can run, in the order the app already falls back (the other Claude way, the
    /// ChatGPT account, Gemini, the model on this Mac).
    static func alternative(to r: String, config c: AppConfig) -> String? {
        let order = [AIRoute.other(r), AIRoute.code, AIRoute.codex, AIRoute.gemini, AIRoute.local]
        return order.first { $0 != r && usable($0, config: c) }
    }

    /// 0.10.0 (AI chain, owner 12.11): the next AI of the chain for the preparation that can run now (connected,
    /// not out or its reset time passed, not at its monthly limit), the ones already tried skipped.
    static func nextInChain(after tried: [String], config c: AppConfig) -> String? {
        AIChain.next(Array(AIRoute.order(job: "prep", config: c).dropFirst()), tried: Set(tried)) { usable($0, config: c) && AIRoute.due($0) }
    }

    /// Why an AI is out now, from the shared out state ("limit reached, resets at 12:48").
    static func outWhy(_ r: String) -> String? {
        guard let st = AIRoute.outStates()[r], st.down, !AIRoute.due(r) else { return nil }
        let reason = L("ai.reason." + (st.reason.isEmpty ? "error" : st.reason))
        return st.until.map { L("ai.status.outWhyUntil", ["reason": reason, "time": AIStatus.hhmm($0)]) } ?? reason
    }

    static func whyNot(_ r: String) -> String {
        // PB-192: the real cause for this route (an API key missing is never "not signed in", Claude Code missing is not "signed out")
        let p = PrepRunner.shared
        let key = r == AIRoute.api ? p.hasAPIKey : r == AIRoute.openai ? p.hasOpenAIKey : r == AIRoute.gemini ? p.hasGeminiKey : true
        let cli = r == AIRoute.codex ? CodexAccount.cliPath != nil : PrepRunner.claudePath != nil
        if let c = PrepFailure.setup(route: r, hasKey: key, cliInstalled: cli, signedIn: p.loggedIn) { return L(PrepFailure.i18nKey(c)) }
        switch r {
        case AIRoute.codex: return L("ai.codex.missing")
        case AIRoute.openai: return L("prep.err.noOpenAIKey")
        case AIRoute.gemini: return L("prep.err.noGeminiKey")
        case AIRoute.api: return L("prep.err.noKey")
        default: return L("prep.err.notSigned")
        }
    }

    // MARK: start

    /// Starts a build (or a refresh when the call already has a sheet). Returns an error line, or nil.
    func start(_ r: PrepRunner.Request, interactive: Bool) -> String? {
        if running || PrepRunner.shared.running { return L("prep.err.running") }
        switchNotice = nil
        let live = (r.root as NSString).appendingPathComponent("live")
        try? FileManager.default.createDirectory(atPath: live, withIntermediateDirectories: true)
        let b = r.refreshBase ?? Self.baseName(live: live, date: r.date, title: r.title)
        let duringCall = Self.isLivePrep(r)
        let refresh = SheetPipeline.isRefresh(sheetExists: FileManager.default.fileExists(atPath: CallLayout.sidecar(b, ".sheet.json")),
                                              refreshAsked: r.refreshBase != nil, duringCall: duringCall)
        // An old brief of this call (made before 0.10.0) is kept as the previous version (Restore previous version):
        // the sheet writes <base>.brief.md again as its own copy.
        let fm = FileManager.default
        if !fm.fileExists(atPath: CallLayout.sidecar(b, ".sheet.json")), fm.fileExists(atPath: CallLayout.sidecar(b, ".brief.md")) {
            try? fm.removeItem(atPath: CallLayout.sidecar(b, ".brief.prev.md"))
            try? fm.copyItem(atPath: CallLayout.sidecar(b, ".brief.md"), toPath: CallLayout.sidecar(b, ".brief.prev.md"))
        }
        let c = AIRoute.effective(AppConfig.load(from: AppPaths.config))
        let chosen = r.callID.flatMap { Self.overrides[$0]?["route"] as? String } ?? c.ai.prep   // 0.10.0 (ui): the route shown in Quick / Expert
        var j = Job(prep: r, base: b, refresh: refresh, interactive: interactive, route: chosen)
        j.live = duringCall
        // 0.10.0 (AI chain, owner 12.11): the chosen AI cannot run or is out until its reset time: the next AI of the
        // chain, automatically and never silently (a line in the build views, a banner, the report)
        if c.ai.autoSwitch, !Self.usable(chosen, config: c) || Self.outWhy(chosen) != nil {
            let why = Self.outWhy(chosen) ?? Self.whyNot(chosen)
            guard let alt = Self.nextInChain(after: [chosen], config: c) else { return why }
            j.route = alt; j.switchedFrom = chosen; j.switchReason = why; j.tried = [chosen]
            noticeSwitch(from: chosen, to: alt, why: why)
            AIRoute.noteSwitch(job: "prep", from: chosen, to: alt, reason: AIRoute.outStates()[chosen]?.reason ?? "missing")
            return launch(j)
        }
        if !Self.usable(chosen, config: c) {
            guard let alt = Self.alternative(to: chosen, config: c) else { return Self.whyNot(chosen) }
            let why = Self.whyNot(chosen)
            // 0.10.0 (Meeting Sheet, hardening): during a live call nobody is asked (SheetPipeline.asksRouteSwitch)
            if SheetPipeline.asksRouteSwitch(interactive: interactive, callLive: CallEngine.shared.isRunning) {
                j.route = alt
                ask(PendingSwitch(from: chosen, to: alt, reason: why, job: j))
                return nil
            }
            j.route = alt; j.switchedFrom = chosen; j.switchReason = why        // queued, nobody to ask: switch, report it
            noticeSwitch(from: chosen, to: alt, why: why)
        }
        return launch(j)
    }

    /// 0.10.0 (Meeting Sheet, hardening): a switch nobody was asked about: a line in the build views and a banner.
    private func noticeSwitch(from: String, to: String, why: String) {
        let text = L("sheet.switch.notice", ["from": AIRoute.name(from), "to": AIRoute.name(to), "why": why])
        switchNotice = text
        let c = UNMutableNotificationContent()
        c.title = L("sheet.switch.noticeTitle")
        c.body = text
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "pn-sheet-switch-" + UUID().uuidString, content: c, trigger: nil))
    }

    private func ask(_ p: PendingSwitch) {
        pendingSwitch = p
        result = L("sheet.switch.waiting")
        UpNext.shared.prepFinished(id: p.job.prep.callID, base: nil, ok: false, stopped: true)
    }

    /// The person agreed to run this build on the other route (SheetSwitchPrompt's button).
    func acceptSwitch() {
        guard var j = pendingSwitch?.job, let p = pendingSwitch else { return }
        // 0.10.0 (Meeting Sheet, hardening): Up next may have started another preparation while the question was open
        if running || PrepRunner.shared.running { result = L("prep.err.running"); return }
        pendingSwitch = nil
        j.switchedFrom = p.from; j.switchReason = p.reason + " (" + L("sheet.switch.accepted") + ")"
        if let err = launch(j) { result = err }
    }

    func declineSwitch() {
        pendingSwitch = nil
        result = L("sheet.switch.declined")
    }

    // MARK: the sidecar

    private func requestJSON(_ j: Job, config c: AppConfig, google: [String: Any]) -> [String: Any] {
        let r = j.prep
        let iso = ISO8601DateFormatter(); iso.formatOptions = [.withInternetDateTime]; iso.timeZone = .current
        let ev = CalendarService.shared.events.first {
            abs($0.start.timeIntervalSince(r.date)) < 120 && StartCallModel.slugify($0.title) == StartCallModel.slugify(r.title)
        }
        var meeting: [String: Any] = ["title": r.title, "start": iso.string(from: r.date), "tz": TimeZone.current.identifier]
        if let e = ev {
            meeting["end"] = iso.string(from: e.end)
            meeting["event_id"] = e.id
            if let l = e.link { meeting["where"] = l }
        }
        let me = c.nameAliases.first ?? ""
        // PB-314: the invitees fill the list; the names the PM added or took off by hand stay as they left them. With
        // the call in Up next this is the very list the sheet and Start call show (SheetDraft.theirPeople).
        let call = r.callID.flatMap { id in UpNext.shared.items.first { $0.id == id } }
        let theirs: [[String: Any]]
        var oursList: [[String: Any]] = me.isEmpty ? [] : [["name": me]]
        if let m = call {
            theirs = SheetDraft.theirPeople(m).filter { $0.name != me }.map { p -> [String: Any] in
                var d: [String: Any] = ["name": p.name]
                if let c = p.company, !c.isEmpty { d["company"] = c }
                if let dm = p.domain, !dm.isEmpty { d["domain"] = dm }
                return d
            }
            // our side: the same list as the sheet (the team, and a person the PM moved over)
            oursList += SheetDraft.ourPeople(m).filter { $0 != me }.map { ["name": $0] }
        } else {
            let invitees = (ev?.attendees ?? []).filter { !$0.isEmpty && $0 != me }.map { HandPerson(name: $0) }
            theirs = PeopleEdits.apply(invited: invitees, edits: r.callID.flatMap { SheetPeopleStore.edits[$0] }).map { p -> [String: Any] in
                p.company.isEmpty ? ["name": p.name] : ["name": p.name, "company": p.company]
            }
        }
        let live = (r.root as NSString).appendingPathComponent("live")
        // PB-174: this call's own sheet (a Prepare after a Prepare) is not an earlier call of the series; counting it
        // turned sales_intro into repeat_call on the second Prepare of one event
        let own = (j.base as NSString).lastPathComponent + ".sheet.json"
        let earlier = CallLayout.prepFiles(live: live, suffix: ".sheet.json").contains {
            let name = ($0 as NSString).lastPathComponent
            return name != own && name.contains("-" + StartCallModel.slugify(r.title) + ".sheet")
        }
        // 0.10.0 (Meeting Sheet, phase 7): the running call's transcript (Prepare again during a call) is a "transcript"
        // source of the sheet, not a plain file
        let liveFile = CallEngine.shared.isRunning ? EngineStatus.load(path: CallEngine.shared.statusPath).file : nil
        var sources: [[String: Any]] = r.folders.filter { !StartCallModel.isDir($0) }.map { p -> [String: Any] in
            p == liveFile ? ["path": p, "title": L("sheet.live.transcriptSource"), "type": "transcript"]
                          : ["path": p, "title": (p as NSString).lastPathComponent]
        }
        // 0.10.0 (Meeting Sheet, folders): a folder added to the call is a folder source (its recent files for the
        // preparation, all of it searchable during the call), not a list of candidates
        for f in r.folders where StartCallModel.isDir(f) {
            sources.append(["path": f, "type": SourceType.folder.rawValue, "title": (f as NSString).lastPathComponent])
        }
        if let d = r.deck, let info = d.info {
            var owners: [String: String] = [:]
            for (k, v) in d.owners { owners[String(k)] = v }
            sources.append(["path": d.path ?? info.file, "title": (info.file as NSString).lastPathComponent, "deck_json": info.jsonPath,
                            "deck": ["owners": owners, "minutes": d.talkMin, "qa_minutes": d.qaOn ? d.qaMin : 0]])
        }
        let appRoot = c.effectiveAppRoot(appSupport: AppPaths.support.path)
        let lt = (appRoot as NSString).appendingPathComponent("bin/lt")
        let model: String
        switch j.route {
        case AIRoute.openai: model = c.ai.openaiPrep
        case AIRoute.gemini: model = c.ai.geminiPrep
        case AIRoute.local: model = LocalLLM.model
        case AIRoute.codex: model = ""
        default: model = PrepRunner.shared.model
        }
        var req: [String: Any] = [
            "meeting": meeting,
            "participants": ["ours": oursList, "theirs": theirs],
            "preset": Self.preset(callType: r.callType, audience: r.audience, sales: r.salesMethod != nil, title: r.title, earlier: earlier),
            "language": PrepRunner.outputLanguage(r.languages), "languages": r.languages, "route": j.route, "model": model,
            "project": ["slug": r.slug, "root": r.root, "config": r.config],
            "call_type": r.callType, "audience": r.audience, "context": r.context,
            "sources": sources, "folders": [String](), "options": ["folder_days": SheetPrefs.storedFolderDays],
            "use_project_folder": r.useProjectFolder, "live": live, "base": j.base, "app_root": appRoot,
            "lt": [c.engine.python, lt], "google": google, "notion": ["connected": false],
            "auto_pick": 12, "on_too_much": "passes", "timeout": 1500,
            // 0.17.0 (SEC-01): what the build's agent may never read, and the oldest Claude Code it runs with
            "deny_read": PrepSecurity.readDenies(home: FileManager.default.homeDirectoryForCurrentUser.path,
                                                 workRoot: (c.workRoot as NSString).expandingTildeInPath,
                                                 allowed: [r.root, live, r.deck?.info?.dir ?? ""] + r.folders.map { StartCallModel.isDir($0) ? $0 : ($0 as NSString).deletingLastPathComponent },
                                                 otherRoots: PrepRunner.otherRoots(r)),
            "min_claude": PrepSecurity.minClaude
        ]
        if j.route == AIRoute.api, let pa = PrepAgent.plan(c.prepAgent, route: j.route, economy: SpendWatch.economyOn), let b = pa.budgetUSD {
            req["max_budget_usd"] = b
        }
        if let from = j.switchedFrom { req["route_switch"] = ["from": from, "to": j.route, "reason": j.switchReason ?? ""] }
        if let claude = PrepRunner.claudePath { req["claude"] = claude }
        // 0.10.0 (Meeting Sheet, fix 2026-11-12, owner): the Tracker of every build: the project's register, for a
        // workspace call every project of the workspace (the sidecar adds the folders added to the call)
        req["tracker_folders"] = Self.trackerFolders(root: r.root)
        // 0.10.0 (Meeting Sheet, phase 4, ui agent): the wizard's choices win; its sources come first, the deck and
        // the files found here stay unless the wizard has them; nothing is auto-picked once the person ticked.
        if let id = r.callID, let o = Self.overrides[id] {
            let mine = o["sources"] as? [[String: Any]] ?? []
            let paths = Set(mine.compactMap { $0["path"] as? String })
            for (k, v) in o where k != "sources" { req[k] = v }
            req["sources"] = mine + sources.filter { !paths.contains(($0["path"] as? String) ?? "\u{0}") }
            req["auto_pick"] = nil
        }
        // PB-111 (SX4): the call's method as chosen (no general -> bant), also over an older wizard choice
        req["method"] = SalesMethod.forPrep(call: r.salesMethod, wizard: req["method"] as? String)
        // PB-112 (SX5): Sales on or off for this call; on, the sheet is prepared by the method (a question and a Gaps
        // row per open criterion); off, as before
        req["sales"] = SalesMethod.prepBySales(call: r.salesMethod)
        // PB-53 G3 (S3, spec 9.2): the flag, the project's evidence uid and the PM's choices (the wizard's, else the
        // series'); with the flag off nothing is added and an older request's fields are taken out
        EvidenceService.shared.prepare(&req, choices: call.flatMap { SheetSeriesMemory.shared.lookup($0)?.evidence })
        return req
    }

    /// The live folders whose commitments register feeds the sheet's Tracker source (sheet/tracker.py).
    static func trackerFolders(root: String) -> [String] {
        let reg = ProjectRegistry.load(from: AppPaths.projects)
        var roots = [root]
        if let ws = reg.workspaces.first(where: { $0.root == root }) {
            roots += reg.projects.filter { $0.status != "archived" && !$0.root.isEmpty && ($0.workspace == ws.name || ws.projects.contains($0.slug)) }
                .map(\.root)
        }
        var seen = Set<String>()
        return roots.filter { !$0.isEmpty }.map { ($0 as NSString).appendingPathComponent("live") }.filter { seen.insert($0).inserted }
    }

    private func launch(_ j: Job) -> String? {
        let r = j.prep
        // Google links of the context, the sources and the invitation are read through the PM's accounts first
        // (rules/google.yaml > links); the sidecar gets local copies and, for a link no account opens, "denied".
        let ev = CalendarService.shared.events.first {
            abs($0.start.timeIntervalSince(r.date)) < 120 && StartCallModel.slugify($0.title) == StartCallModel.slugify(r.title)
        }
        let linkText = ([r.context] + (ev?.attachments ?? [])).joined(separator: "\n")
        begin(j)
        if GoogleService.shared.connected, !GoogleLink.find(in: linkText).isEmpty {
            set(0.01, L("prep.st.google"))
            let folder = ((r.root as NSString).appendingPathComponent("live") as NSString).appendingPathComponent("google")
            let gen = generation
            Task { @MainActor in
                let res = await GoogleService.shared.readLinks(in: r.context, extra: ev?.attachments ?? [], folder: folder)
                // 0.10.0 (Meeting Sheet, hardening): Stop while the links were read: no build afterwards
                guard self.generation == gen, self.running else { return }
                var copies: [String: String] = [:], status: [String: String] = [:]
                for (l, p) in res.files { copies[l.id] = p; status[l.id] = "ok" }
                for p in res.problems {
                    let u = String(p.split(separator: " ").first ?? "").trimmingCharacters(in: CharacterSet(charactersIn: ":"))
                    if let l = GoogleLink.parse(u) { status[l.id] = res.notNative.contains(l.id) ? "not_native" : "denied" }
                }
                var j2 = j
                j2.prep.googleDone = true
                // the links found become sources, so their access shows in the report
                j2.prep.googleRead = res.files.map { $0.0.url }
                self.afterMemory(j2) {
                    if let err = self.run(j2, google: ["connected": true, "copies": copies, "status": status],
                                          links: GoogleLink.find(in: linkText).map { $0.url }) { self.fail(j2, err) }
                }
            }
            return nil
        }
        let links = GoogleLink.find(in: linkText).map { $0.url }
        // with project memory off (or a project without a uid) afterMemory runs the build at once, so its error is returned
        // here as before; after a memory read it ends the job itself
        var now = true, syncErr: String?
        afterMemory(j) {
            guard let err = self.run(j, google: ["connected": GoogleService.shared.connected], links: links) else { return }
            if now { syncErr = err } else { self.fail(j, err) }
        }
        now = false
        if let err = syncErr {
            end(j, ok: false)
            return err
        }
        return nil
    }

    /// PB-158: project memory's AI reads the few documents it finds for this meeting first (once, cached by the
    /// engine; at most a minute of waiting), then the build. At once with project memory off. Stop meanwhile: no build.
    private func afterMemory(_ j: Job, _ then: @escaping @MainActor () -> Void) {
        let r = j.prep
        let iso = ISO8601DateFormatter(); iso.formatOptions = [.withInternetDateTime]; iso.timeZone = .current
        let req: [String: Any] = ["meeting": ["title": r.title, "start": iso.string(from: r.date)], "instructions": r.context,
                                  "project": ["root": r.root]]
        let gen = generation
        var waiting = false, finished = false
        EvidenceService.shared.readForMeeting(req, root: r.root) { [weak self] in
            finished = true
            guard let self = self, self.generation == gen, self.running else { return }
            if waiting { self.set(0.02, L("sheet.st.sources")) }
            self.withSavedPeople(j, then)
        }
        if !finished, running, generation == gen {        // a read runs: the build view says so meanwhile
            waiting = true
            set(0.02, L("sheet.st.memory"))
        }
    }

    /// PB-314 fix round 1: the hand edits of the other side live in memory, so after a restart this call's own sheet
    /// (the list the PM left) is read off the main thread before the request is built; a Prepare from Start call then
    /// never writes a new sheet without the hand-added names. At once when the edits are known or the call is not in Up next.
    private func withSavedPeople(_ j: Job, _ then: @escaping @MainActor () -> Void) {
        guard let id = j.prep.callID, !SheetPeopleStore.known.contains(id),
              let m = UpNext.shared.items.first(where: { $0.id == id }) else { then(); return }
        let path = j.base + ".sheet.json"
        let gen = generation
        BackgroundIO.sheetQueue.async {
            let sheet: MeetingSheet? = FileManager.default.fileExists(atPath: path) ? (try? MeetingSheetIO.load(path)) : nil
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    SheetPeopleStore.seed(m, from: sheet)
                    guard self.generation == gen, self.running else { return }
                    then()
                }
            }
        }
    }

    private func begin(_ j: Job) {
        generation += 1
        job = j
        running = true
        startedAt = Date()
        callID = j.prep.callID
        base = j.base
        sources = [:]; pass = 0; passes = 0; result = ""; lastOutcome = [:]; sheetPath = nil
        let pr = PrepRunner.shared
        pr.running = true
        pr.startedAt = startedAt
        pr.callID = j.prep.callID
        pr.forTitle = j.prep.title; pr.forDate = j.prep.date
        pr.target = (j.base as NSString).lastPathComponent
        pr.runRoute = j.route
        pr.result = ""
        pr.liveFailure = nil
        pr.failure = nil
        pr.costUSD = nil
        set(0.02, L("sheet.st.sources"))
        // PB-116 round 3 (owner 26.11): temporary .xls copies a quit or a crash left in Drive go before each preparation
        Task { await GoogleService.shared.sweepTempCopies() }
    }

    private func set(_ p: Double, _ s: String, _ d: String = "") {
        progress = p; stage = s; detail = d
        let pr = PrepRunner.shared
        pr.progress = p; pr.stage = s; pr.detail = d
    }

    private func run(_ j: Job, google: [String: Any], links: [String]) -> String? {
        let c = AIRoute.effective(AppConfig.load(from: AppPaths.config))
        var req = requestJSON(j, config: c, google: google)
        if !links.isEmpty {         // a Google link of the context or the invitation is a source of its own
            var src = req["sources"] as? [[String: Any]] ?? []
            for u in links where !src.contains(where: { ($0["uri"] as? String) == u }) { src.append(["uri": u]) }
            req["sources"] = src
        }
        let appRoot = c.effectiveAppRoot(appSupport: AppPaths.support.path)
        let state = (appRoot as NSString).appendingPathComponent("state")
        try? FileManager.default.createDirectory(atPath: state, withIntermediateDirectories: true)
        let reqPath = (state as NSString).appendingPathComponent("sheet-request.json")
        // 0.10.0 (Meeting Sheet, round 2): a fresh control file per build; a person watching gets 30 s per failed source
        let ctl = (state as NSString).appendingPathComponent("sheet-control.json")
        if let cd = try? JSONSerialization.data(withJSONObject: ["actions": [Any]()]) { try? cd.write(to: URL(fileURLWithPath: ctl), options: .atomic) }
        Self.controlPath = ctl
        req["control"] = ctl
        // 0.10.0 (AI chain, owner 12.11): the next AIs of the chain (connected, enabled, in the PM's order) and their
        // models, so the engine moves a failed pass to the next AI without stopping the build
        let chain = c.ai.autoSwitch ? AIRoute.order(job: "prep", config: c).filter { $0 != j.route && !j.tried.contains($0) } : []
        req["chain"] = [j.route] + chain
        req["models"] = ["openai": c.ai.openaiPrep, "gemini": c.ai.geminiPrep, "local": LocalLLM.model,
                         "code": PrepRunner.shared.model, "api": PrepRunner.shared.model]
        req["control_wait_s"] = j.interactive ? 30 : 0
        // PB-174: a plain Prepare whose input equals the call's last build reuses that sheet (the engine compares)
        req["reuse"] = !j.refresh && !j.live
        guard let d = try? JSONSerialization.data(withJSONObject: req, options: [.prettyPrinted]) else { return L("sheet.err.request") }
        try? d.write(to: URL(fileURLWithPath: reqPath))
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
        p.arguments = ["-m", "livetips_m0.sheet", j.refresh ? "refresh" : "build", "--request", reqPath]
        p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
        // Keys go to the child only, and only the one of the route (as PrepRunner); never written or logged.
        var env = ProcessInfo.processInfo.environment
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        env["PATH"] = [home + "/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", env["PATH"] ?? ""].joined(separator: ":")
        for k in ["ANTHROPIC_API_KEY", "ANTHROPIC_CUSTOM_HEADERS", "OPENAI_API_KEY", "GEMINI_API_KEY"] { env.removeValue(forKey: k) }
        let store = SecretStore(service: BuildVariant.appBundleID)
        env["LT_AI_STATE"] = AIRoute.statePath          // 0.10.0 (AI chain): the shared out state, switches, account usage
        env[PromptAdditions.env] = PromptsFile.path      // PB-8: the PM's additions for the Meeting Sheet prompt
        switch j.route {
        case AIRoute.api:
            if let key = store.get(.claudeAPIKey), !key.isEmpty {
                env["ANTHROPIC_API_KEY"] = key
                if let ws = store.get(.claudeWorkspaceID), !ws.isEmpty { env["ANTHROPIC_CUSTOM_HEADERS"] = "anthropic-workspace-id: " + ws }
            }
        case AIRoute.openai: if let k = store.get(.openaiAPIKey), !k.isEmpty { env["OPENAI_API_KEY"] = k }
        case AIRoute.gemini: if let k = store.get(.geminiAPIKey), !k.isEmpty { env["GEMINI_API_KEY"] = k }
        case AIRoute.codex: env = CodexCLI.environment(env); env["LT_CODEX_CLI"] = CodexAccount.cliPath
        default: break
        }
        // 0.10.0 (AI chain): after the route's own environment (an account's strips every key): the keys of the
        // chain's API AIs too; the account providers strip them again for their own CLI (to the child only, never written or logged)
        for r in chain {
            switch r {
            case AIRoute.api: if let k = store.get(.claudeAPIKey), !k.isEmpty { env["CLAUDE_API"] = k }
            case AIRoute.openai: if let k = store.get(.openaiAPIKey), !k.isEmpty { env["OPENAI_API_KEY"] = k }
            case AIRoute.gemini: if let k = store.get(.geminiAPIKey), !k.isEmpty { env["GEMINI_API_KEY"] = k }
            case AIRoute.codex: env["LT_CODEX_CLI"] = CodexAccount.cliPath
            default: break
            }
        }
        if let claude = PrepRunner.claudePath { env["LT_CLAUDE_CLI"] = claude }
        EvidencePrep.env(&env, on: EvidenceFlag.on(c), support: AppPaths.support.path)     // PB-53 G3: the store's folder
        p.environment = env
        let logs = (appRoot as NSString).appendingPathComponent("logs")
        try? FileManager.default.createDirectory(atPath: logs, withIntermediateDirectories: true)
        let logPath = (logs as NSString).appendingPathComponent("sheet-build.log")
        let log = FileHandle.forAppending(path: logPath)
        try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: logPath)
        log?.write(("\n==== \(Date()) \(j.prep.title) -> \(j.base) (\(j.route))\n").data(using: .utf8)!)
        let out = Pipe()
        p.standardOutput = out
        p.standardError = log
        buffer = Data()
        out.fileHandleForReading.readabilityHandler = { [weak self] h in
            let data = h.availableData
            if data.isEmpty { return }
            Task { @MainActor in self?.consume(data) }
        }
        p.terminationHandler = { [weak self] proc in
            let rest = out.fileHandleForReading.readDataToEndOfFile()
            Task { @MainActor in
                guard let self = self, self.process === proc else { return }
                out.fileHandleForReading.readabilityHandler = nil
                if !rest.isEmpty { self.consume(rest) }
                self.consume(Data("\n".utf8))
                self.finished(j, code: proc.terminationStatus)
            }
        }
        do { try p.run() } catch { return L("prep.err.cantStart", ["err": error.localizedDescription]) }
        process = p
        return nil
    }

    private func consume(_ data: Data) {
        buffer.append(data)
        while let nl = buffer.firstIndex(of: 0x0A) {
            let line = buffer[buffer.startIndex..<nl]
            buffer.removeSubrange(buffer.startIndex...nl)
            guard let o = (try? JSONSerialization.jsonObject(with: Data(line))) as? [String: Any] else { continue }
            if o["done"] != nil || o["error"] != nil { lastOutcome = o; continue }
            let st = o["stage"] as? String ?? ""
            let sid = o["source_id"] as? String
            if let sid = sid {
                var s = sources[sid] ?? SourceState(id: sid)
                if o["skipped"] as? Bool == true { s.access = "skipped"; s.status = "skipped" }      // 0.10.0 (round 2)
                else if let a = o["access"] as? String { s.access = a; s.status = a == "ok" ? "ok" : "failed" }
                else if st == "reading" || st == "summarize" { s.status = "reading" }
                sources[sid] = s
            }
            if st == "switch", let to = o["to"] as? String {       // 0.10.0 (AI chain): the engine moved a pass on
                let from = (o["from"] as? String) ?? (job?.route ?? "")
                let why = L("ai.reason." + ((o["reason"] as? String) ?? "error"))
                if var jj = job {
                    if jj.switchedFrom == nil { jj.switchedFrom = from; jj.switchReason = why }
                    jj.tried.append(from); jj.route = to
                    job = jj
                }
                PrepRunner.shared.runRoute = to
                noticeSwitch(from: from, to: to, why: why)
                continue
            }
            if let n = o["pass"] as? Int { pass = n }
            if let n = o["passes"] as? Int { passes = n }
            let name: String
            switch st {
            case "sources": name = L("sheet.st.sources")
            case "memory": name = L("sheet.st.project_memory")      // PB-289: the related evidence block is selected
            case "size": name = L("sheet.st.size")
            case "reading": name = L("sheet.st.reading")
            case "summarize": name = L("sheet.st.summarize")
            case "model": name = passes > 1 ? L("sheet.st.pass", ["n": "\(pass)", "of": "\(passes)"]) : L("sheet.st.model")
            case "merge": name = L("sheet.st.merge")
            case "write": name = L("sheet.st.write")
            case "reused": name = L("prep.st.done")          // PB-174: the last build's sheet, nothing changed
            default: name = stage
            }
            let file = (o["file"] as? String) ?? ""
            set(max(progress, (o["progress"] as? Double) ?? progress), name, file)
        }
    }

    private func finished(_ j0: Job, code: Int32) {
        process = nil
        var j = job ?? j0                 // 0.10.0 (AI chain): the route the engine switched to, if it did
        if let r = lastOutcome["route"] as? String, !r.isEmpty, r != "fake" { j.route = r }
        let o = lastOutcome
        let ok = code == 0 && (o["done"] as? Bool) == true
        let reused = ok && (o["reused"] as? Bool) == true      // PB-174: no model call, nothing spent
        let routeName = j.route == AIRoute.code ? "plan" : j.route
        var meta: [String: Any] = ["sheet": true, "model": o["model"] ?? "", "duration_s": o["duration_s"] ?? Int(Date().timeIntervalSince(startedAt))]
        if let t = o["tokens"] { meta["tokens"] = t }
        if let f = j.switchedFrom { meta["switched_from"] = f }
        let usd = (o["cost_usd"] as? Double).flatMap { $0 > 0 ? $0 : nil }
        if ok {
            if !reused { AIRoute.markUp(j.route) }       // PB-174: no AI answered a reused sheet
            sheetPath = o["sheet"] as? String
            EvidenceService.shared.sheetFinished(sheet: sheetPath, root: j.prep.root)   // PB-52 S5: lost access -> --revoked
            for (k, v) in sources where v.status == "reading" || v.status == "ok" { sources[k]?.status = "read" }
            var extra: [String: Any] = ["route": routeName, "model": o["model"] ?? "", "sheet": sheetPath ?? ""]
            if let u = usd { extra["cost_usd"] = (u * 10000).rounded() / 10000 }
            // PB-174: a reused sheet (same input as the last build) keeps its own prepared_at and usage numbers
            if !reused {
                Freshness.writeSnapshot(base: j.base, refreshOf: j.refresh ? Date() : nil, extra: extra,
                                        usage: meta, keepModel: j.route != AIRoute.local)      // PB-170: the call_usage prep numbers
            }
            if j.route == AIRoute.api, let u = usd { SpendDays.add(u) }
            let mins = max(1, Int(Date().timeIntervalSince(startedAt) / 60))
            result = L("sheet.ready", ["min": "\(mins)", "state": (o["readiness"] as? String) ?? ""])
            UsageLog.log("prepare_run", ["type": routeName, "source": "sheet", "seconds": mins * 60])
            // 0.19.0 (S4): v2 prepare_run and the sheet's build time
            let secs = Int(Date().timeIntervalSince(startedAt))
            var ar: [String: Any] = ["type": Analytics.callType(j.prep.callType), "source": "sheet", "seconds": min(max(secs, 0), 86400),
                                     "provider": Analytics.provider(route: routeName), "ok": true]
            if let m = o["model"] as? String, !m.isEmpty, routeName != AIRoute.local { ar["model"] = m.lowercased() }   // a local model's name is the PM's own
            if !reused {           // PB-174: a reused sheet is not a build (its 1-2 s would skew prep_build)
                AnalyticsTracker.shared.track("prepare_run", ar)
                AnalyticsTracker.shared.perf("prep_build", ms: secs * 1000, provider: Analytics.provider(route: routeName), ok: true)
            }
            set(1, L("prep.st.done"))
            let pr = PrepRunner.shared
            if pr.joinsCurrentCall, CallEngine.shared.isRunning, let f = CallEngine.shared.lastFile {
                CallEngine.shared.adoptLatePrep(base: j.base, file: f)
            }
        } else {
            let err = (o["error"] as? String) ?? L("prep.failedExit", ["code": "\(code)"])
            result = err
            if let why = AIRoute.outReason(j.route, err) {
                AIRoute.markDown(j.route, why, text: err)
                let c = AIRoute.effective(AppConfig.load(from: AppPaths.config))
                // 0.10.0 (AI chain, owner 12.11): the next AI of the chain, automatically, with a notice; every AI once
                let tried = j.tried + [j.route] + (((o["switches"] as? [[String: Any]]) ?? []).compactMap { $0["from"] as? String })
                if c.ai.autoSwitch, let alt = Self.nextInChain(after: tried, config: c) {
                    PrepRunner.ledger(job: "prep", route: routeName, usd: usd, meta: meta, ok: false, reason: PrepFailure.runtime(route: j.route, text: err))
                    var j2 = j
                    end(j, ok: false, notify: false)
                    j2.switchedFrom = j2.switchedFrom ?? j.route; j2.switchReason = err; j2.route = alt; j2.tried = tried
                    noticeSwitch(from: j.route, to: alt, why: L("ai.reason." + why))
                    AIRoute.noteSwitch(job: "prep", from: j.route, to: alt, reason: why)
                    if let e = launch(j2) { fail(j2, e) }
                    return
                }
                if !c.ai.autoSwitch, j.switchedFrom == nil, let alt = Self.alternative(to: j.route, config: c) {
                    PrepRunner.ledger(job: "prep", route: routeName, usd: usd, meta: meta, ok: false, reason: PrepFailure.runtime(route: j.route, text: err))
                    var j2 = j
                    end(j, ok: false, notify: false)
                    if SheetPipeline.asksRouteSwitch(interactive: j.interactive, callLive: CallEngine.shared.isRunning) {
                        j2.route = alt
                        ask(PendingSwitch(from: j.route, to: alt, reason: err, job: j2))
                    } else {
                        j2.route = alt; j2.switchedFrom = j.route; j2.switchReason = err
                        noticeSwitch(from: j.route, to: alt, why: err)
                        if let e = launch(j2) { fail(j2, e) }
                    }
                    return
                }
            }
        }
        if !reused {
            PrepRunner.ledger(job: j.refresh ? "prep_refresh" : "prep", route: routeName, usd: usd, meta: meta, ok: ok,
                              reason: ok ? nil : PrepFailure.runtime(route: j.route, text: result))     // PB-192
        }
        if !ok {     // 0.19.0 (S4): the failed build in v2 (never the error text)
            let secs = Int(Date().timeIntervalSince(startedAt)), prov = Analytics.provider(route: j.route)
            AnalyticsTracker.shared.track("prepare_run", ["type": Analytics.callType(j.prep.callType), "source": "sheet",
                                                          "seconds": min(max(secs, 0), 86400), "provider": prov, "ok": false])
            AnalyticsTracker.shared.perf("prep_build", ms: secs * 1000, provider: prov, ok: false)
            let low = result.lowercased()
            AnalyticsTracker.shared.error("prep", low.contains("limit") ? "rate_limit" : low.contains("timed out") ? "timeout" : "other", provider: prov)
        }
        // 0.10.0 (round 2, L5): a failed refresh during the call leaves the call's sheet as it was (the sidecar writes
        // nothing on failure) and the tips window says so; never an old brief instead.
        if SheetPipeline.liveOutcome(ok: ok, duringCall: j.live && CallEngine.shared.isRunning) == .keepPrevious {
            PrepRunner.shared.liveFailure = L("sheet.live.refreshFailed", ["err": String(result.prefix(160))])
        }
        end(j, ok: ok)
    }

    private func fail(_ j: Job, _ err: String) {
        result = err
        // 0.19.0 (S4): the failed build in v2 (never the error text)
        let secs = Int(Date().timeIntervalSince(startedAt)), prov = Analytics.provider(route: j.route)
        AnalyticsTracker.shared.track("prepare_run", ["type": Analytics.callType(j.prep.callType), "source": "sheet",
                                                      "seconds": min(max(secs, 0), 86400), "provider": prov, "ok": false])
        AnalyticsTracker.shared.perf("prep_build", ms: secs * 1000, provider: prov, ok: false)
        let low = err.lowercased()
        AnalyticsTracker.shared.error("prep", low.contains("limit") ? "rate_limit" : low.contains("timed out") ? "timeout" : "other", provider: prov)
        if SheetPipeline.liveOutcome(ok: false, duringCall: j.live && CallEngine.shared.isRunning) == .keepPrevious {
            PrepRunner.shared.liveFailure = L("sheet.live.refreshFailed", ["err": String(err.prefix(160))])
        }
        end(j, ok: false)
    }

    private func end(_ j: Job, ok: Bool, notify: Bool = true) {
        // 0.17.0 (block 3): "since your last prep" counts from here; PB-174: a reused sheet is not a new prep
        if ok, (lastOutcome["reused"] as? Bool) != true { OrgCardStore.notePrep(root: j.prep.root) }
        running = false
        job = nil
        let pr = PrepRunner.shared
        pr.running = false
        pr.result = result
        // 2026-11-17 (owner): a final failure (not a switch to the next AI, not a stop) is shown as such, with its reason,
        // and written to logs/sheet-build.log (the sidecar's error came only on stdout, so the log had no trace of it)
        if notify && !ok {
            let why = String((result.isEmpty ? L("sheet.ui.err.noResult") : result).prefix(160))
            pr.failure = why
            let logPath = ((CallEngine.shared.appRoot as NSString).appendingPathComponent("logs") as NSString).appendingPathComponent("sheet-build.log")
            FileHandle.forAppending(path: logPath)?.write("!!!! \(Date()) failed after \(Int(Date().timeIntervalSince(startedAt))) s (\(j.route)): \(why)\n".data(using: .utf8)!)
        } else if ok { pr.failure = nil }
        if notify { UpNext.shared.prepFinished(id: j.prep.callID, base: ok ? j.base : nil, ok: ok) }
    }

    /// Stop (PrepRunner.cancel calls this first): the sidecar ends; PrepRunner reports the stop.
    /// 0.10.0 (Meeting Sheet, hardening): also while the Google links are read (no process yet) and while the route
    /// question is open: the build does not start afterwards.
    func cancel() {
        generation += 1
        if pendingSwitch != nil { pendingSwitch = nil; result = L("prep.stopped") }
        guard running || process != nil else { return }
        if let p = process {
            (p.standardOutput as? Pipe)?.fileHandleForReading.readabilityHandler = nil
            process = nil
            p.terminate()
        }
        running = false
        job = nil
        set(0, "")
    }
}

extension SheetRunner {
    // 0.10.0 (Meeting Sheet, smoke): the route question for the offscreen pictures only (SheetShots); starts nothing.
    func shotQuestion(from: String, to: String, reason: String, call: StartCallModel) {
        guard let r = call.prepRequest() else { return }
        pendingSwitch = PendingSwitch(from: from, to: to, reason: reason, job: Job(prep: r, base: "", refresh: false, interactive: true, route: to))
    }
}
