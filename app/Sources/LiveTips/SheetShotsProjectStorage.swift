import AppKit
import LiveTipsCore
import SwiftUI

// PB-122 app-T5b (SX3, spec 1A.5, 1A.6): the per-project Storage page for the gate's appshots (`--render-sheet-shots`,
// prefix `storage-project-`; `LT_SHEETSHOTS_ONLY=storage-` draws these too), EN and UK. A fixed demo project (Orbit) with
// fixed counts; nothing is read from disk, nothing is saved. The confirmation scene draws the text the alert shows when
// a new exclusion matches files already on the server.
extension SheetShots {
    func projectStorageScenes() -> [Scene] {
        let base = ProjectStoragePageData(slug: "orbit", name: "Orbit", root: "/Users/you/Projects/Orbit", mode: .serverCopy,
                                          exclusions: SyncExclusions.defaults.adding(pattern: "aws-logs/").adding(pattern: "presentments/*.csv"),
                                          count: ExclusionCount(files: 214, bytes: 1_380_000_000),
                                          uploadedMatches: { _, _ in 3 })
        var demo = base
        demo.copy = OwnFilesModel()      // PB-285: in M3 the page has the copy row (nothing removed here)
        var noLocal = base
        noLocal.policy.allowLocalOnly = false
        noLocal.mode = .server; noLocal.pending = .serverCopy
        let confirm = ExclusionConfirmation(previous: demo.exclusions, proposed: demo.exclusions.adding(pattern: "exports/"), uploadedMatches: 3)
        var s: [Scene] = []
        s.append(Scene(name: "storage-project-page", size: NSSize(width: 560, height: 720), make: {
            AnyView(ProjectStoragePage(data: demo, preview: true) {}.background(Color(nsColor: .windowBackgroundColor)))
        }, still: true))
        // PB-285: own files removed from the M3 folder wait for Delete from server or Keep (the button opens the copy page)
        var removed = base
        removed.copy = OwnFilesModel(removed: ["contracts/orbit-pilot-terms.pdf", "notes/pricing-questions-for-mike.md"])
        s.append(Scene(name: "storage-project-copy-removed", size: NSSize(width: 560, height: 720), make: {
            AnyView(ProjectStoragePage(data: removed, preview: true) {}.background(Color(nsColor: .windowBackgroundColor)))
        }, still: true))
        // the organization keeps its projects on the server: no This Mac only, a switch to M3 requested
        s.append(Scene(name: "storage-project-org", size: NSSize(width: 560, height: 720), make: {
            AnyView(ProjectStoragePage(data: noLocal, preview: true) {}.background(Color(nsColor: .windowBackgroundColor)))
        }, still: true))
        // PB-282: still in M1 while the organization forbids it: the banner with the days left, This Mac only disabled with the reason
        var grace = base
        grace.policy = OrgStoragePolicy(["allow_local_only": false, "org_local_grace_days": 14])
        grace.mode = .local; grace.pending = nil; grace.graceEnds = Calendar.current.date(byAdding: .day, value: 9, to: Calendar.current.startOfDay(for: Date()))
        s.append(Scene(name: "storage-project-org-grace", size: NSSize(width: 560, height: 720), make: {
            AnyView(ProjectStoragePage(data: grace, preview: true) {}.background(Color(nsColor: .windowBackgroundColor)))
        }, still: true))
        // the question before removing uploaded files (the alert's text, as the all-projects dialog scene of app-T5a)
        s.append(Scene(name: "storage-project-confirm", size: NSSize(width: 520, height: 150), make: {
            AnyView(VStack(alignment: .leading, spacing: 8) {
                Text(L("excl.title")).font(PN.sys(13, .semibold))
                Text(ExclusionEditor.removeMessage(template: L("excl.removeUploaded.m"), confirmation: confirm))
                    .font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
            }.padding(20).background(Color(nsColor: .windowBackgroundColor)))
        }, still: true))
        return s
    }
}
