import AppKit
import Combine
import Foundation
import LiveTipsCore

/// PB-122-int-M (D9, docs/specs/PB-122-int-integration.md): the host of every M3 copy on this Mac. At app start and at
/// the end of each start or switch (`state done/failed`), it keeps one `M3CopyService` per project the read-back registry
/// calls M3 (D4; a `mode` event out of M3 only drops early) (`M3Registry`, CoreChecks IntM), its ports bound to the worker ops `mirror_check` and `mirror_sweep`, the folder watcher on, and the first pass
/// run. A restore is told twice: a user notification (`storage.m3.restored.notice`) and a line on the project's copy page
/// (`OwnFilesModel`). The preparation asks for one more pass first (`beforePreparation`).
///
/// No file IO on the main thread: a service reads its choices file when it is built, so the build runs detached. The
/// worker starts only when an M3 project needs a pass (SX3Service starts it lazily).
@MainActor
final class M3Host {
    static let shared = M3Host()

    private let registry = M3Registry()
    private var models: [String: OwnFilesModel] = [:]
    private var modeWatch: AnyCancellable?
    private var registryWatch: AnyCancellable?
    /// D4: a service is built only from the registry the app wrote and read back (projects.json), never from the wire
    /// word. A `mode` event that leaves M3 may stop the copy early (the safe side); this set holds those slugs until the
    /// registry changes again.
    private var leaving: Set<String> = []
    private var lastPass: Task<Void, Never>?

    /// One start line in `applicationDidFinishLaunching`.
    func start() {
        guard modeWatch == nil else { return }
        modeWatch = SX3Service.shared.updates.sink { [weak self] e in
            MainActor.assumeIsolated {
                if case let .mode(project, word) = e, let m = SX3Engine.mode(wire: word) {
                    self?.modeChanged(serverID: project, mode: m)
                } else if case let .state(s, _, _) = e, s == "done" || s == "failed" {
                    // a start or a switch ended (the copy adopted or not): the registry now says what is true, also
                    // for a switch away that failed (its early drop is undone)
                    self?.leaving = []
                    self?.refresh(build: true)
                }
            }
        }
        // the registry write of a `mode_ack` (or any edit): drops only; a new copy waits for the end of the switch
        registryWatch = SettingsWindow.model.$registry.dropFirst().receive(on: DispatchQueue.main).sink { [weak self] _ in
            MainActor.assumeIsolated {
                self?.leaving = []
                self?.refresh(build: false)
            }
        }
        refresh(build: true)
    }

    /// The view state of one project's copy (the same object the services' ports feed).
    func model(slug: String) -> OwnFilesModel {
        if let m = models[slug] { return m }
        let m = OwnFilesModel()
        models[slug] = m
        if let s = registry.service(slug: slug) { m.attach(s) }
        return m
    }

    func hasCopy(slug: String) -> Bool { registry.service(slug: slug) != nil }

    /// Spec 1A.4: one pass before a preparation of an M3 project. Nothing for any other project.
    func beforePreparation(slug: String) async {
        guard let s = registry.service(slug: slug) else { return }
        // the pass saves the person's choices: off the main thread
        await Task.detached(priority: .userInitiated) { _ = await s.beforePreparation() }.value
    }

    private func modeChanged(serverID: String, mode: StorageMode) {
        guard mode != .serverCopy else { return }    // into M3: built after the switch ends, from the registry
        let slug = SX3ProjectIDs.shared.slug(id: serverID)
            ?? SettingsWindow.model.registry.projects.first { ServerPrep.serverProjectID($0) == serverID }?.slug
        guard let slug, registry.service(slug: slug) != nil else { return }
        leaving.insert(slug)
        refresh(build: false)
    }

    /// Builds the services of new M3 projects (only when `build`) and drops the ones that left M3 (or the flag went
    /// off). The projects come from the registry the app read back, never from a wire word (D4).
    func refresh(build: Bool) {
        let all = SettingsWindow.model.registry.projects, leaving = self.leaving
        let flag = SX3Flag.on(SettingsWindow.model.config)
        for p in all where flag && p.storageMode == .serverCopy && !leaving.contains(p.slug) && models[p.slug] == nil {
            models[p.slug] = OwnFilesModel()
        }
        let feeds = models
        let registry = self.registry
        let prev = lastPass
        // the passes run one after another: a drop-only pass never sees the registry before an earlier build landed
        lastPass = Task.detached(priority: .utility) {
            await prev?.value
            let projects = M3Registry.readBack(registry.candidates(all, leaving: leaving, build: build),
                                               disk: ProjectRegistry.load(from: AppPaths.projects))
            let support = AppPaths.support
            let overwritten = StorageLocalStores.overwritten(in: support).path       // PB-122-int-I: <support>/sx3/overwritten
            let change = registry.reconcile(projects, flagOn: flag) { p in
                M3Host.makeService(p, model: feeds[p.slug], overwritten: overwritten, support: support)
            }
            if !change.added.isEmpty || !change.dropped.isEmpty {
                await MainActor.run { M3Host.shared.attached(change) }
            }
            guard !change.added.isEmpty else { return }
            // the first passes go to the server: they do not hold up the next reconcile
            let added = change.added
            Task.detached(priority: .utility) {
                for s in added {
                    s.startWatching()
                    _ = await s.appStarted()
                }
            }
        }
    }

    private func attached(_ change: M3Registry.Change) {
        for slug in change.dropped where registry.service(slug: slug) == nil { models[slug] = nil }
        for s in change.added {
            guard let slug = registry.slugs.first(where: { registry.service(slug: $0) === s }) else { continue }
            model(slug: slug).attach(s)
        }
    }

    /// One service: the ports over the worker, the notices to the user and to the copy page.
    nonisolated private static func makeService(_ p: Project, model: OwnFilesModel?, overwritten: String, support: URL) -> M3CopyService {
        let ports = M3Copy.workerPorts(
            projectID: { @MainActor in try await SX3Service.shared.serverProjectID(for: p) },
            root: p.root,
            request: { @MainActor c in try await SX3Service.shared.request(c) },
            newID: { UUID().uuidString.lowercased() },
            notify: { n in
                model?.notify(n)
                Self.post(n, project: p.name, overwritten: overwritten)
            },
            removedChanged: { list in model?.removedChanged(list) })
        let choices = support.appendingPathComponent("sx3", isDirectory: true).appendingPathComponent("copy-choices", isDirectory: true)
            .appendingPathComponent(WorkspaceService.projectID(p) + ".json")
        return M3CopyService(projectID: WorkspaceService.projectID(p), root: p.root, mode: p.storageMode, flagOn: true,
                             overwrittenFolder: overwritten, choicesFile: choices, ports: ports)
    }

    private final class Batches: @unchecked Sendable {
        private let lock = NSLock()
        private var map: [String: [M3Copy.Notice]] = [:]
        /// Adds a notice; true when it is the first of its project's batch (the caller then schedules the flush).
        func add(_ n: M3Copy.Notice, project: String) -> Bool {
            lock.lock(); defer { lock.unlock() }
            let first = map[project] == nil
            map[project, default: []].append(n)
            return first
        }
        func take(_ project: String) -> [M3Copy.Notice] {
            lock.lock(); defer { lock.unlock() }
            return map.removeValue(forKey: project) ?? []
        }
    }
    private static let batches = Batches()

    /// PB-122-int-I (BUG O): the notice of a restore is the app's own (NoticeCenter: a banner in an open window, else the dot
    /// on the menu bar icon), with an Open action on the kept version. The system notification this replaced never showed
    /// on a build without notification permission. One notice per restore; the restores of a few seconds (a pass, or the
    /// watcher's next one) are one notice that names the count. Nothing but the file name goes into the text.
    nonisolated private static func post(_ n: M3Copy.Notice, project: String, overwritten: String) {
        guard M3Copy.restoredNoticeArgs(n) != nil else { return }
        guard batches.add(n, project: project) else { return }
        DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + 1.5) {
            guard let s = M3Copy.restoredSummary(batches.take(project), overwritten: overwritten) else { return }
            // the kept version is named "<file>.<hash>", which no app opens: one file is shown in Finder, the folder is opened
            NoticeCenter.post(project + ". " + L(s.key, s.args), level: .info, action: s.openPath == overwritten ? .open(s.openPath) : .finder(s.openPath))
        }
    }
}
