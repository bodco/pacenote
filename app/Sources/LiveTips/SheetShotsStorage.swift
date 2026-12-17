import AppKit
import LiveTipsCore
import SwiftUI

// PB-122 app-T4 (SX3, spec 8.0, 1A.2): the storage first-start screen, the new project wizard's storage choice and the
// grace banner for the gate's appshots (`--render-sheet-shots`, prefix `storage-`; `LT_SHEETSHOTS_ONLY=storage-` draws
// only these), EN and UK. The flag `sx3` is given to the wizard model here, never written to the config, so no other
// scene changes. Fixed demo projects (Orbit, Northwind Sales); nothing is read from disk, nothing is saved or moved.
extension SheetShots {
    func storageScenes() -> [Scene] {
        let demo = [StorageFirstRunProject(slug: "orbit", mode: .local), StorageFirstRunProject(slug: "northwind-sales", mode: .local)]
        let forbids = OrgStoragePolicy(["allow_local_only": false, "org_local_grace_days": 14])
        func piece(_ v: some View) -> AnyView { AnyView(v.padding(20).background(Color(nsColor: .windowBackgroundColor))) }
        var s: [Scene] = []
        // an existing user: M3 preselected, "Use this for all my projects" shown because there are projects
        s.append(Scene(name: "storage-first-run-existing", size: NSSize(width: 520, height: 430), make: {
            AnyView(StorageFirstRunView(audience: .existing, projects: demo, onConfirm: { _ in }, onClose: {}))
        }, still: true))
        // a new account: M2 preselected, no projects yet
        s.append(Scene(name: "storage-first-run-new", size: NSSize(width: 520, height: 430), make: {
            AnyView(StorageFirstRunView(audience: .newAccount, projects: [], onConfirm: { _ in }, onClose: {}))
        }, still: true))
        // the wizard's folder step with the flag on (a new folder, so the storage choice shows)
        s.append(Scene(name: "storage-wizard-folder", size: NSSize(width: 520, height: 640), make: {
            let m = ProjectWizardModel(settings: SettingsWindow.model, sx3: true, storagePolicy: OrgStoragePolicy())
            m.name = "Northwind Sales"; m.step = .folder; m.folderMode = .new
            m.storageMode = StorageWizardDefault.mode(accountDefault: nil)    // fixed: not the default saved on this Mac
            return AnyView(ProjectWizardView(model: m, done: { _ in }).background(Color(nsColor: .windowBackgroundColor)))
        }, still: true))
        // the same step for an organization that forbids M1: M1 is shown disabled with the reason and the grace days
        s.append(Scene(name: "storage-wizard-org-forbids", size: NSSize(width: 520, height: 640), make: {
            let m = ProjectWizardModel(settings: SettingsWindow.model, sx3: true, storagePolicy: forbids)
            m.name = "Northwind Sales"; m.step = .folder; m.folderMode = .new
            m.storageMode = StorageWizardDefault.mode(accountDefault: nil, policy: forbids)
            return AnyView(ProjectWizardView(model: m, done: { _ in }).background(Color(nsColor: .windowBackgroundColor)))
        }, still: true))
        // the banner on a project in M1 under that policy: days left, then the ask after the period
        s.append(Scene(name: "storage-banner-grace", size: NSSize(width: 520, height: 110), make: {
            piece(OrgNoLocalBanner(project: "Northwind Sales", state: .banner(daysLeft: 9)))
        }, still: true))
        s.append(Scene(name: "storage-banner-ask", size: NSSize(width: 520, height: 110), make: {
            piece(OrgNoLocalBanner(project: "Northwind Sales", state: .mustChoose))
        }, still: true))
        return s
    }
}
