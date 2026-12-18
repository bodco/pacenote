import AppKit
import LiveTipsCore
import SwiftUI

// PB-122 app-T5a (SX3, spec 1A.2, 4.4, 7): Settings > Storage for the gate's appshots (`--render-sheet-shots`, prefix
// `storage-settings-`; `LT_SHEETSHOTS_ONLY=storage-` draws these too), EN and UK. Fixed demo projects (Orbit, Northwind
// Sales) and fixed sizes; nothing is read from disk, nothing is saved or moved. The dialog scene draws the text the
// "Use this for all my projects" alert shows, with a skipped project.
extension SheetShots {
    func storageSettingsScenes() -> [Scene] {
        let demo = StorageSettingsData(
            accountDefault: .serverCopy,      // fixed: never the default saved on the machine that renders
            projects: [
                StorageSettingsProject(slug: "orbit", name: "Orbit", mode: .local, localBytes: 480_000_000),
                StorageSettingsProject(slug: "northwind-sales", name: "Northwind Sales", mode: .serverCopy, m1Allowed: false, orgName: "Northwind", serverBytes: 1_200_000_000),
                StorageSettingsProject(slug: "emily-notes", name: "Emily's notes", mode: .server, serverBytes: 90_000_000),
            ],
            copySizes: ["northwind-sales": 1_100_000_000],
            voiceBytes: 3_400_000, overwrittenBytes: 52_000, overwrittenFolder: "~/Library/Application Support/Pacenote/sx3/overwritten",
            flagged: [StorageFlaggedFile(project: "Northwind Sales", name: "live/2026-12-03-kickoff/notes.md")])
        var s: [Scene] = []
        s.append(Scene(name: "storage-settings-pane", size: NSSize(width: 700, height: 900), make: {
            AnyView(StorageSettingsPane(model: SettingsWindow.model, preview: demo, onRetryFlagged: {})
                .background(Color(nsColor: .windowBackgroundColor)))
        }, still: true))
        // the same pane when nothing is flagged and no project is kept in M3
        var plain = demo
        plain.projects = Array(demo.projects.prefix(1)); plain.flagged = []
        s.append(Scene(name: "storage-settings-plain", size: NSSize(width: 700, height: 640), make: {
            AnyView(StorageSettingsPane(model: SettingsWindow.model, preview: plain).background(Color(nsColor: .windowBackgroundColor)))
        }, still: true))
        // the text of the "all my projects" dialog to M1: one project moves down, one is skipped with its organization
        s.append(Scene(name: "storage-settings-all-dialog", size: NSSize(width: 520, height: 150), make: {
            let plan = StorageApplyAllPlan.make(target: .local, projects: demo.projects)
            let text = plan.message(template: L("storage.allSame.m"), modeName: StorageModeText.name(.local), size: StorageSettingsPane.size, partial: "≥ ")
            return AnyView(VStack(alignment: .leading, spacing: 8) {
                Text(L("storage.allSame")).font(PN.sys(13, .semibold))
                Text(text).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
            }.padding(20).background(Color(nsColor: .windowBackgroundColor)))
        }, still: true))
        return s
    }
}
