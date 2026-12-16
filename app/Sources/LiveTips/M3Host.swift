import AppKit
import Combine
import Foundation
import LiveTipsCore
import UserNotifications

/// PB-122-int-M (D9, docs/specs/PB-122-int-integration.md): the host of every M3 copy on this Mac. At app start and after
/// each mode the worker sets (the `mode` event), it keeps one `M3CopyService` per M3 project (`M3Registry`, CoreChecks
/// IntM), its ports bound to the worker ops `mirror_check` and `mirror_sweep`, the folder watcher on, and the first pass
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
    /// D4: the `mode` event reaches the app before the registry write lands, so the worker's word wins for that slug
    /// until the registry says the same.
    private var reported: [String: StorageMode] = [:]

    /// One start line in `applicationDidFinishLaunching`.
    func start() {
        guard modeWatch == nil else { return }
        modeWatch = SX3Service.shared.updates.sink { [weak self] e in
            guard case let .mode(project, word) = e, let m = SX3Engine.mode(wire: word) else { return }
            MainActor.assumeIsolated { self?.modeChanged(serverID: project, mode: m) }
        }
        refresh()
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
        let slug = SX3ProjectIDs.shared.slug(id: serverID)
            ?? SettingsWindow.model.registry.projects.first { ServerPrep.serverProjectID($0) == serverID }?.slug
        guard let slug else { return }
        reported[slug] = mode
        refresh()
    }

    /// Builds the services of new M3 projects and drops the ones that left M3 (or the flag went off).
    func refresh() {
        var projects = SettingsWindow.model.registry.projects
        for i in projects.indices {
            guard let m = reported[projects[i].slug] else { continue }
            if projects[i].storageMode == m { reported[projects[i].slug] = nil } else { projects[i].storageMode = m }
        }
        let flag = SX3Flag.on(SettingsWindow.model.config)
        for p in projects where flag && p.storageMode == .serverCopy && models[p.slug] == nil { models[p.slug] = OwnFilesModel() }
        let feeds = models
        let registry = self.registry
        Task.detached(priority: .utility) {
            let support = AppPaths.support
            let overwritten = StorageLocalStores.overwritten(in: support).path
            let change = registry.reconcile(projects, flagOn: flag) { p in
                M3Host.makeService(p, model: feeds[p.slug], overwritten: overwritten, support: support)
            }
            for s in change.added {
                s.startWatching()
                _ = await s.appStarted()
            }
            if !change.added.isEmpty || !change.dropped.isEmpty {
                await MainActor.run { M3Host.shared.attached(change) }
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
                Self.post(n, project: p.name)
            },
            removedChanged: { list in model?.removedChanged(list) })
        let choices = support.appendingPathComponent("sx3", isDirectory: true).appendingPathComponent("copy-choices", isDirectory: true)
            .appendingPathComponent(WorkspaceService.projectID(p) + ".json")
        return M3CopyService(projectID: WorkspaceService.projectID(p), root: p.root, mode: p.storageMode, flagOn: true,
                             overwrittenFolder: overwritten, choicesFile: choices, ports: ports)
    }

    /// The user notification of a restore (section 5 text). Nothing else (no path, no content) goes into it.
    nonisolated private static func post(_ n: M3Copy.Notice, project: String) {
        guard let args = M3Copy.restoredNoticeArgs(n) else { return }
        let c = UNMutableNotificationContent()
        c.title = project
        c.body = L(M3Copy.restoredNoticeKey, args)
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "pn-m3-restored-" + UUID().uuidString, content: c, trigger: nil))
    }
}
