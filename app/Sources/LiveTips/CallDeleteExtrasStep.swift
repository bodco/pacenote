import Foundation
import LiveTipsCore

/// PB-6 T9: the extras step of "Delete call…" (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 Extras): the pages
/// and activities made from the call, when the PM ticked the system's box. The executor of the sheet (T10a) calls it
/// from `runExtras`, on `DeleteStore.queue`, with the journal's items. The logic is `CallDeleteExtrasRun` (LiveTipsCore,
/// CoreChecks 16); this file gives it a fresh Notion token or the connector of the HubSpot key, then, for each item that
/// is deleted or already gone and only while the call's sidecars are still there:
/// - Notion: the entry leaves `.notion.json` (no later run reuses a dead page, the "In register" marks go), and the
///   project's decision snapshot is refreshed;
/// - HubSpot: the log lines of the object are marked undone, and a Meeting or contact leaves the call's link in the
///   portal it was written to, as Undo does (`CRMCallLogger.undo`).
/// Tokens and keys are never logged.
enum CallDeleteExtrasStep {
    /// The whole HubSpot list waits at most this long; the late rest sends nothing (`abandoned`).
    static let wait: TimeInterval = 180

    static func run(system: ExtraSystem, items: [DeleteExtra], callKey: String) -> [DeleteStepResult] {
        if Thread.isMainThread { return items.map { _ in .failed("main thread") } }
        let ctx = Context()
        DispatchQueue.main.sync {
            MainActor.assumeIsolated {
                ctx.files = CallHistory.shared.records.map(\.file).filter { CallDeleteLocal.key($0) == callKey }
                ctx.projects = ctx.files.compactMap { PyTool.project(of: $0).project }
                if system == .hubspot { ctx.hs = CRMService.shared.connector() as? HubSpotConnector }
            }
        }
        switch system {
        case .notion: return notion(items, ctx)
        case .hubspot: return hubspot(items, ctx)
        }
    }

    static func notion(_ items: [DeleteExtra], _ ctx: Context) -> [DeleteStepResult] {
        guard let token = CallDeleteNotionStep.freshToken() else { return items.map { _ in .failed(CallDeleteNotion.notConnected) } }
        let t = NotionLiveTransport(token: token)
        let rs = items.map { CallDeleteExtrasRun.notion($0, transport: t) }
        for (x, r) in zip(items, rs) where r.isDone {
            for f in ctx.files { CallDeleteExtrasRun.dropNotionLink(path: CallLayout.sidecar(of: f, ".notion.json"), type: x.type, id: x.id) }
        }
        if rs.contains(where: \.isDone) {
            let projects = ctx.projects
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    NotionLinksVersion.shared.bump()
                    for p in projects { NotionAutoAdd.snapshotOffMain(p) }
                }
            }
        }
        return rs
    }

    static func hubspot(_ items: [DeleteExtra], _ ctx: Context) -> [DeleteStepResult] {
        guard ctx.hs != nil else { return items.map { _ in .failed(CallDeleteHubSpot.notConnected) } }
        let stop = Flag(), slot = Slot()
        let sem = DispatchSemaphore(value: 0)
        Task.detached(priority: .userInitiated) {
            guard let hs = ctx.hs else { slot.set(items.map { _ in .failed(CallDeleteHubSpot.notConnected) }); sem.signal(); return }
            slot.set(await CallDeleteExtrasRun.hubspot(items, connector: hs, abandoned: { stop.isSet }))
            sem.signal()
        }
        guard sem.wait(timeout: .now() + wait) == .success, let rs = slot.get(), rs.count == items.count else {
            stop.set()
            return items.map { _ in .failed(CallDeleteHubSpot.timedOut) }
        }
        let bases = ctx.files.map { $0.hasSuffix(".md") ? String($0.dropLast(3)) : $0 }
        for (x, r) in zip(items, rs) where r.isDone {
            for b in bases {
                CRMSyncLog.recordGone(object: x.type, hubspotId: x.id, stem: b)
                if x.type == "meetings" { CRMTimelineLogger.forget(type: "meetings", id: x.id, portal: x.portal, base: b) }
                if x.type == "contacts", let d = CRMLink.load(base: b), d.portalId == x.portal {
                    CRMPeopleFlow.forget(type: "contacts", id: x.id, in: d).save(base: b)
                }
            }
        }
        return rs
    }

    /// What the main hop reads: the record files of the call, their projects and the HubSpot connector.
    final class Context: @unchecked Sendable {
        var files: [String] = []
        var projects: [Project] = []
        var hs: HubSpotConnector?
    }

    final class Flag: @unchecked Sendable {
        private let lock = NSLock()
        private var value = false
        func set() { lock.lock(); value = true; lock.unlock() }
        var isSet: Bool { lock.lock(); defer { lock.unlock() }; return value }
    }

    final class Slot: @unchecked Sendable {
        private let lock = NSLock()
        private var value: [DeleteStepResult]?
        func set(_ v: [DeleteStepResult]) { lock.lock(); value = v; lock.unlock() }
        func get() -> [DeleteStepResult]? { lock.lock(); defer { lock.unlock() }; return value }
    }
}
