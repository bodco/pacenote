import AppKit
import Combine
import LiveTipsCore

// PB-372 (owner's word 24.12): the projects ticked in the one window (StorageMoveListWindow) move one after another in
// the background, with no question per project. Each project goes through its StorageSwitchHost with no window: the
// same dry run, the same `startMove` / `startSwitch` guards, the same end read back from projects.json. The target is
// the one the person confirmed, frozen in the batch (a later default never retargets the rest). A call pauses the queue
// between projects (the worker itself pauses a running move during a call). A failed run records its failure as before
// (Settings > Storage, Try again, Continue). After the last project the question before files are removed from this Mac
// is asked once for all moved projects; Keep or a close removes nothing.
// The batch is saved (`pn.sx3.moveBatch`), so a quit in the middle is shown in Settings > Storage with Continue; it never
// resumes by itself at a start.

@MainActor
final class StorageMoveBatch: ObservableObject {
    static let shared = StorageMoveBatch()
    static let defaultsKey = "pn.sx3.moveBatch"

    /// The batch that runs now; nil when none runs.
    @Published private(set) var batch: StorageMoveList.Batch?
    /// The project on screen and whether the queue waits for a call to end.
    @Published private(set) var currentName: String?
    @Published private(set) var waitingForCall = false
    /// The last batch that ended in this session (its moved and failed projects for Settings > Storage).
    @Published private(set) var last: StorageMoveList.Batch?
    /// A batch saved by a run that Pacenote quit in the middle of: Settings offers Continue.
    @Published private(set) var interrupted: StorageMoveList.Batch?

    private var checked: [String: StorageSwitchHost] = [:]
    private var movedHosts: [String: StorageSwitchHost] = [:]
    private var task: Task<Void, Never>?
    /// The project whose run this batch started and that has not ended yet.
    private var runningSlug: String?

    /// The person pressed the one button: the ticked projects, the confirmed target, the hosts of their checks.
    func start(target: StorageMode, slugs: [String], checked hosts: [String: StorageSwitchHost]) {
        guard batch == nil else { AppLog.app("sx3 move batch: one runs already, nothing added"); return }
        interrupted = nil
        checked = hosts
        movedHosts = [:]
        batch = StorageMoveList.Batch(target: target, slugs: slugs)
        save()
        task = Task { @MainActor in await self.run() }
    }

    /// At a start: a batch Pacenote quit in the middle of is shown, never resumed by itself.
    func loadSaved() {
        guard batch == nil else { return }
        guard let d = UserDefaults.standard.data(forKey: Self.defaultsKey),
              let b = try? JSONDecoder().decode(StorageMoveList.Batch.self, from: d), !b.finished else {
            UserDefaults.standard.removeObject(forKey: Self.defaultsKey); return
        }
        interrupted = b
        AppLog.app("sx3 move batch: \(b.total - b.done) of \(b.total) left from the last session")
    }

    /// Continue in Settings > Storage: the rest of the saved batch, each project checked again first.
    func resumeSaved() {
        guard batch == nil, let b = interrupted else { return }
        interrupted = nil
        checked = [:]; movedHosts = [:]
        batch = b
        save()
        task = Task { @MainActor in await self.run() }
    }

    /// Stop: the projects not started yet are dropped (a running move goes on and ends as usual); a saved one is forgotten.
    func stop(_ why: String) {
        if interrupted != nil { interrupted = nil; UserDefaults.standard.removeObject(forKey: Self.defaultsKey) }
        guard var b = batch else { return }
        let runsNow = b.current != nil && runningSlug == b.current      // started by this batch, not a project's own window
        b.stop(keepingCurrent: runsNow)
        batch = b
        save()
        AppLog.app("sx3 move batch: stopped (\(why))")
        // the loop falls out by itself, asks the delete question for what moved and ends the batch
        if task == nil { finishBatch() }
    }

    private func run() async {
        while let b = batch, let slug = b.current {
            currentName = SettingsWindow.model.registry.project(slug: slug)?.name ?? slug
            // the person's call comes first, and a move the person started in a project's own window (one run at a time
            // on this Mac): the next project waits until they end
            while CallEngine.shared.isRunning || StorageSwitchWindow.running != nil || StorageSwitchWindow.hosts[slug] != nil {
                waitingForCall = CallEngine.shared.isRunning
                try? await Task.sleep(nanoseconds: 15_000_000_000)
                if batch?.current != slug { break }
            }
            waitingForCall = false
            guard batch?.current == slug else { continue }
            guard SX3Flag.on(SettingsWindow.model.config), PacenoteAccount.shared.signedIn else { stop("signed out or flag off"); break }
            let outcome = await moveOne(slug, target: b.target)
            guard var now = batch, now.current == slug else { break }
            now.finish(slug, outcome)
            batch = now
            save()
            AppLog.app("sx3 move batch: \(now.done) of \(now.total) done")
        }
        await askDelete()
        finishBatch()
    }

    private func finishBatch() {
        guard let b = batch else { return }
        last = b
        batch = nil
        currentName = nil
        waitingForCall = false
        checked = [:]
        task = nil
        UserDefaults.standard.removeObject(forKey: Self.defaultsKey)
        AppLog.app("sx3 move batch: ended, \(b.moved.count) moved, \(b.failed.count) not")
    }

    private func save() {
        guard let b = batch, let d = try? JSONEncoder().encode(b) else { return }
        UserDefaults.standard.set(d, forKey: Self.defaultsKey)
    }

    /// One project: its check (kept from the window, or made again), its start with the guards of the window's buttons,
    /// then its end.
    private func moveOne(_ slug: String, target: StorageMode) async -> StorageMoveList.Outcome {
        guard let p = SettingsWindow.model.registry.project(slug: slug) else { return .failed(MigrationText("storage.moveList.gone")) }
        guard StorageSwitchKind.of(from: p.storageMode, to: target) != nil else { return .moved }        // already there
        guard StorageSwitchWindow.hosts[slug] == nil else { return .failed(StorageSwitchRefusal.busy.text) }   // its own window is open
        var host = checked.removeValue(forKey: slug)
        if let h = host, h.target != target || h.project.storageMode != p.storageMode || h.stage == .checking { host = nil }
        let h: StorageSwitchHost
        if let host { h = host } else {
            h = StorageSwitchHost(project: p, target: target, firstRun: true)
            h.load()
            for await st in h.$stage.values where st != .checking { break }
        }
        guard batch?.current == slug else { return .failed(MigrationText("storage.moveList.stopped")) }      // stopped while it was checked
        guard h.startChecked() else { return .failed(Self.text(of: h.stage)) }
        StorageSwitchWindow.hosts[slug] = h          // the project's own window shows this run when opened
        runningSlug = slug
        for await e in h.$runEnded.values where e { break }
        runningSlug = nil
        if case .done? = h.flow?.phase {
            movedHosts[slug] = h
            return .moved
        }
        return .failed(Self.text(of: h.stage))
    }

    static func text(of stage: StorageSwitchHost.Stage) -> MigrationText {
        switch stage {
        case .refused(let t), .result(let t, _): return t
        case .migration(_, let note?): return note
        default: return MigrationText("storage.moveList.nothing")
        }
    }

    /// The one question before files leave this Mac, for every moved project with a delete plan; then each plan as answered.
    private func askDelete() async {
        guard var b = batch else { return }
        var offers: [(StorageSwitchHost, MigrationDeleteOffer)] = []
        for slug in b.moved {
            guard let h = movedHosts[slug], let o = await h.batchDeleteOffer() else { continue }
            offers.append((h, o))
        }
        movedHosts = [:]
        guard let total = StorageMoveList.deleteTotal(offers.map(\.1)) else { return }
        let yes: Bool
        if let a = b.removeLocal { yes = a } else {
            yes = await StorageMoveDeleteWindow.ask(count: total.count, bytes: total.bytes, projects: offers.count)
            b.removeLocal = yes
            batch = b
            save()
        }
        AppLog.app("sx3 move batch: local delete \(yes ? "confirmed" : "kept") for \(offers.count) projects")
        for (h, o) in offers {
            guard yes else { h.keep(); continue }
            h.confirmDelete(o.planId)
            for await st in h.$stage.values {
                if case .result(let t, _) = st, t.key != "storage.migrate.finishing" { break }
            }
        }
    }
}
