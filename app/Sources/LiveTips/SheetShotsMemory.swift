import AppKit
import LiveTipsCore
import SwiftUI

// PB-158 (design review, round 3): Settings > AI > Project memory in every state the design review asked for, for the
// shot harness (`--render-sheet-shots`, prefix `settings-memory`; `LT_SHEETSHOTS_ONLY=settings-memory` draws only
// these). EvidenceService gets a fixed demo state (EvidenceService.shotState): no engine runs, no store is read.
// Demo data only (Northwind Studio, Orbit, Lumenfield).
extension SheetShots {
    /// A demo project with its memory uid.
    private func memProject(_ name: String, _ slug: String) -> Project {
        var p = Project(name: name, slug: slug, root: work + "/projects/Northwind Studio/" + name)
        p.evidenceUid = "shot-" + slug
        return p
    }

    private var memLongName: String { "Northwind Studio quarterly reporting automation and customer onboarding pilot for Lumenfield" }

    func memoryScenes() -> [Scene] {
        let sales = memProject("Northwind Sales", "northwind-sales"), orbit = memProject("Orbit SaaS Launch", "orbit-saas-launch")
        let lumen = memProject("Lumenfield Discovery", "lumenfield-discovery"), long = memProject(memLongName, "long-name")
        let iso = ISO8601DateFormatter()
        let yesterday = iso.string(from: ShotDemo.now.addingTimeInterval(-20 * 3600))      // PB-2: drawn as a date
        let today: [String: Any] = ["pct": 1.0, "share": 0.4]
        func ready(_ p: Project) -> (String, [String: Any]) { ("shot-" + p.slug, ["last_pass": yesterday, "today": today]) }
        let engine = NSHomeDirectory() + "/code/Tools/Pacenote/engine/venv/bin/python3"

        /// One scene: the flag, the projects and their state, then the section in the AI pane's form.
        func mem(_ name: String, width: CGFloat = 720, height: CGFloat = 1100, on: Bool = true, open: Bool = true,
                 deleting: Project? = nil, set: @escaping () -> Void) -> Scene {
            Scene(name: "settings-memory-" + name, size: NSSize(width: width, height: height), make: { [unowned self] in
                set()
                ProjectMemorySection.shotOpen = open
                ProjectMemorySection.shotDeleting = deleting
                let lang = L10n.lang                 // saving the config sets the language from it: keep the pass's language
                let m = SettingsModel()
                var c = m.config
                c.uiLanguage = lang
                EvidenceFlag.set(&c, on: on)
                m.config = c
                L10n.set(lang)
                keep.append(m)
                let section = ProjectMemorySection(model: m)      // its @State takes the shot values here, at init
                let v = AnyView(Form { section }.formStyle(.grouped).toggleStyle(.pnSwitch))
                ProjectMemorySection.shotOpen = false
                ProjectMemorySection.shotDeleting = nil
                return v
            }, still: true)
        }

        let svc = EvidenceService.shared
        var s: [Scene] = []
        // Three projects: one up to date, one updating (progress), one whose last update failed (plain words).
        s.append(mem("on") {
            svc.shotState(projects: [sales, orbit, lumen], status: Dictionary(uniqueKeysWithValues: [ready(sales), ready(orbit), ready(lumen)]),
                          running: ["shot-orbit-saas-launch"], progress: ["shot-orbit-saas-launch": 0.4], failed: ["shot-lumenfield-discovery"])
        })
        s.append(mem("collapsed", open: false) {
            svc.shotState(projects: [sales, orbit], status: Dictionary(uniqueKeysWithValues: [ready(sales), ready(orbit)]))
        })
        s.append(mem("off", on: false) { svc.shotState(projects: [sales, orbit]) })
        s.append(mem("empty") { svc.shotState(projects: []) })
        s.append(mem("long-name") {
            svc.shotState(projects: [long, sales], status: Dictionary(uniqueKeysWithValues: [ready(long), ready(sales)]),
                          largeStores: ["shot-long-name": 2_400_000_000])
        })
        s.append(mem("delete-confirm", deleting: sales) {
            svc.shotState(projects: [sales, orbit], status: Dictionary(uniqueKeysWithValues: [ready(sales), ready(orbit)]))
        })
        s.append(mem("engine-missing") {
            svc.shotState(projects: [sales, orbit], status: Dictionary(uniqueKeysWithValues: [ready(sales), ready(orbit)]), engineMissing: engine)
        })
        s.append(mem("large-store") {
            svc.shotState(projects: [sales, orbit], status: Dictionary(uniqueKeysWithValues: [ready(sales), ready(orbit)]),
                          largeStores: ["shot-northwind-sales": 2_400_000_000])
        })
        // The narrowest pane the Settings window allows (900 pt window, 200 pt sidebar): every long line at once.
        s.append(mem("narrow", width: 700, height: 1300, deleting: long) {
            svc.shotState(projects: [long, sales, lumen], status: Dictionary(uniqueKeysWithValues: [ready(long), ready(sales), ready(lumen)]),
                          failed: ["shot-lumenfield-discovery"], engineMissing: engine, largeStores: ["shot-long-name": 2_400_000_000])
        })
        return s
    }
}
