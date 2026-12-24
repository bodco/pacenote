import AppKit
import LiveTipsCore

/// 0.9.0 (redesign phase 4, rules/live_prep.yaml): Prepare now / Prepare again during a call. The preparation runs
/// in the background like any other (PrepRunner, its own process, the way set for the Preparation job) with the
/// transcript up to this minute added to its sources. Recording, ASR and the tips loop never wait for it. When it is
/// ready, CallEngine.adoptLatePrep swaps the call's brief, cards and facts in one rename each (the brief before it
/// is kept as <stem>.brief.prev.md, one previous version), and the engine reloads them; responses still being generated from the old context are discarded.
@MainActor
enum LivePrep {
    /// The Up next call being recorded, or one built from the running call's request.
    static func liveModel() -> StartCallModel? {
        let ce = CallEngine.shared
        guard ce.isRunning else { return nil }
        if let id = ce.currentCallID {
            if let m = UpNext.shared.items.first(where: { $0.id == id }) { return m }
            if let m = StartCallWindow.model, m.id == id { return m }
        }
        let st = LiveStatusStore.shared.status
        let m = StartCallModel()
        m.title = ce.renamed ?? (ce.callRequest["title"] as? String) ?? ""
        if let slug = st.slug, m.registry.projects.contains(where: { $0.slug == slug }) { m.target = "project:" + slug }
        else if let p = st.project, let w = m.registry.workspaces.first(where: { $0.name == p }) { m.target = "workspace:" + w.name }
        m.context = ce.callContext
        m.callType = (ce.callRequest["call_type"] as? String) ?? m.callType
        m.audience = (ce.callRequest["audience"] as? String) ?? m.audience
        m.hiringRole = (ce.callRequest["hiring_role"] as? String) ?? m.hiringRole
        m.language = (ce.callRequest["langs"] as? [String])?.first ?? m.language
        if let s = ce.callRequest["sales"] as? [String: Any] {     // PB-111: the call's one method, as it started
            m.salesEnabled = (s["enabled"] as? Bool) == true
            m.salesMethod = (s["method"] as? String) ?? ""
        }
        m.useDefaultTargetIfEmpty()
        if let id = ce.currentCallID { m.id = id } else { ce.currentCallID = m.id }
        return m
    }

    /// 24.12 (owner): "Open the Meeting Sheet" on the card of the running call opens what is ready: the call's sheet, or
    /// its brief when only that exists. It used to open Get ready again. With nothing ready it prepares, as before.
    static func openReady() -> String? {
        guard let m = liveModel() else { return L("call.chooseProjectFirst") }
        // the running call's own files first: a call recorded without a plan has nothing under the preparation's name, and
        // the look-up by title and day can find the sheet of another call. The paths come from the status poll (read in the
        // background), so they are checked to be of the file being recorded.
        let live = LiveStatusStore.shared
        if let file = live.status.file ?? CallEngine.shared.lastFile, !file.isEmpty {
            let stem = file.hasSuffix(".md") ? String(file.dropLast(3)) : file
            if let p = live.liveSheetPath, p == CallLayout.sidecar(stem, ".sheet.json") { SheetViewWindow.show(path: p, model: m); return nil }
            if let p = live.liveBriefPath, p == CallLayout.sidecar(stem, ".brief.md") { PrepDocWindow.show(path: p, title: m.effectiveTitle); return nil }
        }
        if let p = SheetFiles.path(for: m) ?? SheetFiles.findPath(for: m) { SheetViewWindow.show(path: p, model: m); return nil }
        if let p = PrepDocWindow.path(for: m) { PrepDocWindow.show(path: p, title: m.effectiveTitle); return nil }
        return openSheet()
    }

    /// 0.10.1 (A4, roadmap п.8): Prepare again = Get ready. The Meeting Sheet window in live mode (Quick, its own
    /// window, no modal): goal, sources and preset can change; "Prepare again with the same setup" is its second action.
    static func openSheet() -> String? {
        guard let m = liveModel() else { return L("call.chooseProjectFirst") }
        if PrepRunner.shared.running { return L("liveprep.busy") }
        SheetPrepWindow.show(m, mode: .quick, live: true)
        return nil
    }

    /// Starts the preparation; nil or the reason it cannot start.
    static func start(correction: String = "") async -> String? {
        guard !preparing, !PrepRunner.shared.running else { return L("liveprep.busy") }
        guard let m = liveModel(), let request = m.prepRequest(context: m.context) else { return L("call.chooseProjectFirst") }
        preparing = true
        defer { preparing = false }
        let ce = CallEngine.shared
        let statusPath = ce.statusPath
        let correction = correction.trimmingCharacters(in: .whitespacesAndNewlines)
        let generation = prepGeneration
        let transcriptContext = L("liveprep.context")
        let uiLanguage = StartCallModel.uiLang
        var r = await Task.detached(priority: .userInitiated) {
            prepareRequest(request, statusPath: statusPath, correction: correction, transcriptContext: transcriptContext,
                           uiLanguage: uiLanguage)
        }.value
        guard generation == prepGeneration, !Task.isCancelled, ce.isRunning, ce.currentCallID == m.id else {
            return L("call.chooseProjectFirst")
        }
        guard !PrepRunner.shared.running else { return L("liveprep.busy") }
        r.callID = m.id
        if !correction.isEmpty {
            // the newest correction replaces an older one in the call context (no pile of contradicting lines)
            let marker = "Latest correction for this call: "
            let rest = m.context.split(separator: "\n", omittingEmptySubsequences: false).filter { !$0.hasPrefix(marker) }.joined(separator: "\n")
            m.context = marker + correction + (rest.isEmpty ? "" : "\n" + rest)
            CallEngine.shared.callContext = m.context
            CallEngine.shared.callRequest["context"] = m.context
        }
        if PrepRunner.shared.running { return L("liveprep.busy") }
        let error = PrepRunner.shared.start(r)
        pendingCorrection = error == nil && !correction.isEmpty ? m.id : nil
        return error
    }

    private static var preparing = false
    private static var prepGeneration = 0

    private nonisolated static func prepareRequest(_ request: PrepRunner.Request, statusPath: String,
                                                   correction: String, transcriptContext: String, uiLanguage: String) -> PrepRunner.Request {
        var r = request
        let dirs = Set(r.folders.filter { StartCallModel.isDir($0) })
        r.context = StartCallModel.cleanContext(r.context, folders: r.folders, dirs: dirs, uiLanguage: uiLanguage)
        let st = EngineStatus.load(path: statusPath)
        if let f = st.file, FileManager.default.fileExists(atPath: f) {
            r.folders.append(f)
            r.context += (r.context.isEmpty ? "" : "\n\n") + transcriptContext.replacingOccurrences(of: "{file}", with: (f as NSString).lastPathComponent)
        }
        if !correction.isEmpty {
            r.context = "Latest explicit correction from the PM for THIS call (overrides conflicting earlier prep):\n" + correction + "\n\nEarlier context:\n" + r.context
        }
        // 0.10.0 (round 2): a sheet refresh keeps agenda ids by the sheet's own labels; the old brief needed them here
        if correction.isEmpty, !SheetRunner.handles(callType: r.callType), let path = st.tipsFile,
           let data = try? String(contentsOfFile: path, encoding: .utf8) {
            let agendas = data.split(separator: "\n").compactMap { line -> [[String: Any]]? in
                guard let d = line.data(using: .utf8),
                      let obj = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
                      obj["kind"] as? String == "agenda" else { return nil }
                return obj["items"] as? [[String: Any]]
            }
            if let items = agendas.last, !items.isEmpty {
                let lines = items.compactMap { item -> String? in
                    guard let id = item["id"] as? String, let text = (item["full"] ?? item["text"]) as? String else { return nil }
                    return "- [ ] " + text + " <!-- agenda:" + id + " -->"
                }
                r.context += "\n\nCURRENT CALL AGENDA IDENTITIES:\n" + lines.joined(separator: "\n")
                r.context += "\nRetain each agenda ID only for the same question, subject, owner and time scope, even when reworded or reordered. Put its <!-- agenda:ID --> marker at the end of the checklist line. New, split, merged or substantively changed questions get no old ID. Do not copy completion states from earlier calls."
            }
        }
        return r
    }

    /// The call whose correction is waiting for its new prep (restore the agenda if that prep does not land).
    static var pendingCorrection: UUID?

    /// PrepRunner finished a preparation: after a correction, a failed or cancelled one brings the old agenda back.
    static func prepFinished(id: UUID?, ok: Bool) {
        guard let p = pendingCorrection, p == id else { return }
        pendingCorrection = nil
        if !ok, let inbox = EngineStatus.load(path: CallEngine.shared.statusPath).inboxFile, let h = FileHandle(forWritingAtPath: inbox) {
            let f = DateFormatter(); f.dateFormat = "HH:mm:ss"
            h.seekToEndOfFile(); h.write(Data(("{\"t\": \"" + f.string(from: Date()) + "\", \"kind\": \"context_restore_agenda\"}\n").utf8)); try? h.close()
        }
    }

    static func cancel() {
        prepGeneration += 1
        if PrepRunner.shared.running && PrepRunner.shared.joinsCurrentCall { PrepRunner.shared.cancel() }
    }
}
