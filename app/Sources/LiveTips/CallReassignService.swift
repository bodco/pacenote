import AppKit
import LiveTipsCore

/// 0.10.1 (A2, roadmap п.9): "this call belongs to another project". A finished call moves at once (files, history,
/// register items, series, index); the live call changes its target at once (the Notion page and Home use the new
/// project) and its files move after the call, once nothing writes next to the transcript any more.
/// Core and tests: LiveTipsCore/CallReassign.swift. Spec: research/pacenote-reassign-spec-2026-11-14.md.
@MainActor
final class CallReassignService {
    static let shared = CallReassignService()
    static let changed = Notification.Name("PacenoteCallReassigned")

    struct Target { var target: String; var root: String; var name: String; var slug: String; var config: String; var workspace: String }

    private(set) var pending: [CallReassign.Pending] = []
    private var path: URL { AppPaths.support.appendingPathComponent("reassign-pending.json") }

    /// PB-164 (fix round 6): the waiting moves are read on `ioQueue`; a move asked for before the read ends is kept.
    private init() {
        let url = path
        Self.ioQueue.async {
            let dec = JSONDecoder(); dec.dateDecodingStrategy = .iso8601
            guard let d = try? Data(contentsOf: url), let saved = try? dec.decode([CallReassign.Pending].self, from: d) else { return }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    let fresh = CallReassignService.shared.pending
                    CallReassignService.shared.pending = saved.filter { s in !fresh.contains { $0.key == s.key } } + fresh
                }
            }
        }
    }

    /// "project:<slug>" or "workspace:<name>" -> the folder and the names the app writes.
    static func resolve(_ target: String, registry reg: ProjectRegistry = ProjectRegistry.load(from: AppPaths.projects)) -> Target? {
        if target.hasPrefix("project:"), let p = reg.projects.first(where: { "project:" + $0.slug == target }), !p.root.isEmpty {
            let ws = reg.workspaces.first { $0.projects.contains(p.slug) }?.name ?? ""
            return Target(target: target, root: p.root, name: p.name, slug: p.slug, config: p.config, workspace: ws)
        }
        if target.hasPrefix("workspace:"), let w = reg.workspaces.first(where: { "workspace:" + $0.name == target }), !w.root.isEmpty {
            return Target(target: target, root: w.root, name: w.name, slug: w.name.lowercased(), config: "", workspace: w.name)
        }
        return nil
    }

    /// The target ("project:<slug>" / "workspace:<name>") a call's folder belongs to now.
    static func currentTarget(of file: String) -> String? {
        let pw = PyTool.project(of: file)
        if let p = pw.project { return "project:" + p.slug }
        if let w = pw.workspace { return "workspace:" + w.name }
        return nil
    }

    func isLive(_ file: String) -> Bool {
        let ce = CallEngine.shared
        return ce.isRunning && (ce.lastFile == file || CallReassign.key(ce.lastFile ?? "") == CallReassign.key(file))
    }

    /// The project shown for a call whose move is still waiting (the live call).
    func pendingName(for file: String) -> String? { pending.first { $0.key == CallReassign.key(file) && $0.moved == nil }?.toName }

    /// Changes the call's project. Returns nil on success, else the reason for the PM.
    @discardableResult
    func change(file: String, to target: String) -> String? {
        guard let t = Self.resolve(target) else { return L("reassign.err.noFolder") }
        // PB-164 (fix round 6): the tick may be moving this call's files in the background right now; never move
        // them a second time from here at the same moment (they could end up split across two projects)
        if ticking, pending.contains(where: { $0.key == CallReassign.key(file) }) { return L("reassign.err.busy") }
        if isLive(file) {
            CallEngine.shared.retarget(root: t.root, slug: t.slug, workspace: t.workspace, config: t.config)
            pending.removeAll { $0.key == CallReassign.key(file) }
            if CallReassign.root(of: file) != t.root {
                pending.append(CallReassign.Pending(file: file, toRoot: t.root, toTarget: t.target, toName: t.name))
            }
            persist()
            UsageLog.log("call_reassign", ["when": "live"])
            NotificationCenter.default.post(name: Self.changed, object: nil, userInfo: ["file": file])
            return nil
        }
        let plan = CallReassign.plan(file: file, toRoot: t.root)
        if plan.sameProject { return nil }
        do {
            try CallReassign.apply(plan)
        } catch let f as CallReassign.Failure {
            return L("reassign.err.move", ["why": f.description])
        } catch { return error.localizedDescription }
        afterMove(old: file, new: plan.newFile, fromRoot: plan.fromRoot, to: t, live: false)
        UsageLog.log("call_reassign", ["when": "after", "files": plan.moves.count])
        return nil
    }

    /// PB-164 (fix round 6): the tick's file work (the quiet check, the move, the late-file sweep, the pending file)
    /// runs on this serial queue; the main thread only takes the results.
    private static let ioQueue = DispatchQueue(label: "pacenote.reassign.io", qos: .utility)
    private var ticking = false

    /// What one pending call's background step found.
    private enum Step {
        case drop(CallReassign.Pending)
        case failed(CallReassign.Pending, why: String)
        case moved(CallReassign.Pending, new: String, fromRoot: String, to: Target, title: String)
        case lateNotes(file: String)
    }

    /// Every 2 s from the menu bar: moves a waiting call once it is over and quiet; sweeps late files for 30 min.
    /// PB-164 (fix round 6): the registry comes from its store and every file access runs on `ioQueue`.
    func tick() {
        guard !pending.isEmpty, !ticking else { return }
        ticking = true
        let reg = ProjectRegistryStore.shared.registry
        let work = pending.map { p in
            (p: p, t: Self.resolve(p.toTarget, registry: reg), live: isLive(p.file),
             title: CallHistory.shared.records.first { $0.file == p.file }?.title)
        }
        Self.ioQueue.async {
            var steps: [Step] = []
            for w in work {
                let p = w.p
                guard let t = w.t else { steps.append(.drop(p)); continue }
                if p.moved == nil {
                    guard CallReassign.readyToMove(callLive: w.live, lastWrite: CallReassign.lastWrite(file: p.file)) else { continue }
                    let plan = CallReassign.plan(file: p.file, toRoot: t.root)
                    if plan.sameProject || plan.moves.isEmpty { steps.append(.drop(p)); continue }
                    do { try CallReassign.apply(plan) } catch { steps.append(.failed(p, why: "\(error)")); continue }
                    let title = w.title ?? CallHistory.renamedTitle(p.file) ?? ""
                    Self.moveSideFiles(old: p.file, new: plan.newFile, fromRoot: plan.fromRoot, to: t, title: title)
                    steps.append(.moved(p, new: plan.newFile, fromRoot: plan.fromRoot, to: t, title: title))
                } else if CallReassign.sweepDone(p) {
                    steps.append(.drop(p))
                } else {
                    let moved = CallReassign.sweep(key: p.key, fromRoot: p.fromRoot, toRoot: t.root, folder: CallReassign.callFolder(of: p.file))
                    if moved.contains(where: { $0.from.hasSuffix(".notes.md") || $0.from.hasSuffix(".notion.json") }) {
                        steps.append(.lateNotes(file: p.file))
                    }
                }
            }
            DispatchQueue.main.async { MainActor.assumeIsolated { self.finishTick(steps) } }
        }
    }

    /// Takes a tick's results on main. Entries are found again as they were: `change` may have replaced one meanwhile.
    private func finishTick(_ steps: [Step]) {
        ticking = false
        var changedAny = false
        for s in steps {
            switch s {
            case .drop(let p):
                pending.removeAll { $0 == p }
                changedAny = true
            case .failed(let p, let why):
                CallEngine.shared.notify(L("reassign.err.move", ["why": why]), level: .error)
                pending.removeAll { $0 == p }
                changedAny = true
            case .moved(let p, let new, let fromRoot, let t, let title):
                // the files moved: the app follows them even if the PM changed the target meanwhile
                afterMove(old: p.file, new: new, fromRoot: fromRoot, to: t, live: true, title: title, filesDone: true)
                if let i = pending.firstIndex(of: p) { pending[i].moved = Date() }
                changedAny = true
            case .lateNotes(let file):
                NotificationCenter.default.post(name: Self.changed, object: nil, userInfo: ["file": file])
            }
        }
        if changedAny { persist() }
    }

    /// The file side of a move: the register items and the recording's project. Runs on `ioQueue` for the tick.
    nonisolated private static func moveSideFiles(old: String, new: String, fromRoot: String, to t: Target, title: String) {
        CommitmentRegister.moveCall(old, from: (fromRoot as NSString).appendingPathComponent("live"),
                                    to: (t.root as NSString).appendingPathComponent("live"), project: t.slug, title: title)
        let meta = RecordingFiles.metaPath(transcript: new)
        RecordingMeta.updateExisting(meta) { m in m.project = t.name; return true }     // PB-164: under the state's lock
    }

    private func afterMove(old: String, new: String, fromRoot: String, to t: Target, live: Bool, title known: String? = nil, filesDone: Bool = false) {
        let title = known ?? CallHistory.shared.records.first { $0.file == old }?.title ?? CallHistory.renamedTitle(old) ?? ""
        CallHistory.shared.move(file: old, to: new, project: t.name)
        // the skill's transcript of the same call moved too: its record follows
        let twin = (old.hasSuffix(".app.md") ? String(old.dropLast(7)) + ".md" : nil)
        if let tw = twin { CallHistory.shared.move(file: tw, to: (new as NSString).deletingLastPathComponent + "/" + (tw as NSString).lastPathComponent, project: t.name) }
        if !filesDone { Self.moveSideFiles(old: old, new: new, fromRoot: fromRoot, to: t, title: title) }
        if !title.isEmpty { SeriesMemory.shared.retarget(title: title, to: t.target) }
        CallSeriesStore.shared.update { $0.forget(old) }         // PB-109: a moved call leaves its series
        CallEngine.shared.callMoved(from: old, to: new, root: t.root, config: t.config)
        IndexService.shared.reindex(fromRoot)
        IndexService.shared.reindex(t.root)
        NotionCallMove.after(file: new, oldRoot: fromRoot, to: t, live: live)
        NotificationCenter.default.post(name: Self.changed, object: nil, userInfo: ["file": new, "old": old])
    }

    /// PB-164 (fix round 6): written on `ioQueue`, in order with the tick's file work.
    private func persist() {
        let list = pending, url = path
        Self.ioQueue.async {
            let enc = JSONEncoder(); enc.dateEncodingStrategy = .iso8601; enc.outputFormatting = [.prettyPrinted]
            if list.isEmpty { try? FileManager.default.removeItem(at: url); return }
            if let d = try? enc.encode(list) { try? d.write(to: url, options: .atomic) }
        }
    }
}

extension CallHistory {
    /// 0.10.1 (A2): the call's transcript moved to another project.
    func move(file: String, to new: String, project: String) {
        guard let i = records.firstIndex(where: { $0.file == file }) else { return }
        var r = records[i]
        r.file = new; r.project = project
        replace(at: i, with: r)
    }
}

extension SeriesMemory {
    /// 0.10.1 (A2): the next call of this series starts in the new project.
    func retarget(title: String, to target: String) { setTarget(forTitleKey: Self.titleKey(title), target) }
}
