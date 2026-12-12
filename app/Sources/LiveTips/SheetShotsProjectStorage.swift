import AppKit
import LiveTipsCore
import SwiftUI

// PB-122 app-T5b (SX3, spec 1A.5, 1A.6): the per-project Storage page for the gate's appshots (`--render-sheet-shots`,
// prefix `storage-project-`; `LT_SHEETSHOTS_ONLY=storage-` draws these too), EN and UK. A fixed demo project (Orbit) with
// fixed counts; nothing is read from disk, nothing is saved. The confirmation scene draws the text the alert shows when
// a new exclusion matches files already on the server.
extension SheetShots {
    func projectStorageScenes() -> [Scene] {
        let demo = ProjectStoragePageData(slug: "orbit", name: "Orbit", root: "/Users/mike/Projects/Orbit", mode: .serverCopy,
                                          exclusions: SyncExclusions.defaults.adding(pattern: "aws-logs/").adding(pattern: "presentments/*.csv"),
                                          count: ExclusionCount(files: 214, bytes: 1_380_000_000),
                                          uploadedMatches: { _, _ in 3 })
        var noLocal = demo
        noLocal.policy.allowLocalOnly = false
        noLocal.mode = .server; noLocal.pending = .serverCopy
        let confirm = ExclusionConfirmation(previous: demo.exclusions, proposed: demo.exclusions.adding(pattern: "exports/"), uploadedMatches: 3)
        var s: [Scene] = []
        s.append(Scene(name: "storage-project-page", size: NSSize(width: 560, height: 720), make: {
            AnyView(ProjectStoragePage(data: demo, preview: true) {}.background(Color(nsColor: .windowBackgroundColor)))
        }, still: true))
        // the organization keeps its projects on the server: no This Mac only, a switch to M3 requested
        s.append(Scene(name: "storage-project-org", size: NSSize(width: 560, height: 720), make: {
            AnyView(ProjectStoragePage(data: noLocal, preview: true) {}.background(Color(nsColor: .windowBackgroundColor)))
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
