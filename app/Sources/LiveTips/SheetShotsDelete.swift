import AppKit
import LiveTipsCore
import SwiftUI

// PB-6 T10a: the "Delete call…" window in the states the task asks the gate's appshots for (`--render-sheet-shots`,
// prefix `delete-call`; `LT_SHEETSHOTS_ONLY=delete-call` draws only these): the defaults, unreachable rows, the "Made
// from this call" lists, a result with a failed row and Retry, and (T10b, design B3) a long call title, the refusal
// message and a result where every place went through. EN and UK, light and dark (`SheetShots.ukDark`). Fixed view models from demo facts: nothing is read
// from disk, nothing runs. Demo data only (Northwind Sales, Mike Carter, Emily Parker); the ids are made up.
extension SheetShots {
    func deleteCallScenes() -> [Scene] {
        let t0 = ShotDemo.now.addingTimeInterval(-26 * 3600)
        let page = "0123456789abcdef0123456789abcdef"     // the anonymization checker's placeholder id
        func line(_ o: String, _ id: String, _ s: TimeInterval, label: String = "", portal: String = "500") -> CRMSyncEntry {
            CRMSyncEntry(at: t0.addingTimeInterval(s), object: o, action: "create", source: "click", hubspotId: id, ok: true,
                         revision: "r", portal: portal, label: label)
        }
        var all = DeleteFacts()
        all.recordExists = true; all.localFiles = 9
        all.notionURL = "https://www.notion.so/Weekly-sync-" + page; all.notionKind = .ownPage; all.notionConnected = true
        all.hubspotCallID = "901"; all.hubspotConnected = true; all.hubspotPortalOK = true; all.hubspotPortal = "500"
        var st = CallSync.State(); st.callID = "demo-call"
        all.serverState = st
        all.me = PacenoteServer.Me(email: "mike@example.com", name: "Mike Carter", orgs: [], userID: "demo-user")

        var extras = all
        extras.notionExtras = [
            DeleteExtra(system: .notion, type: "decisions", id: "demo-d1", name: "ship the pilot on friday", url: "https://www.notion.so/demo-d1"),
            DeleteExtra(system: .notion, type: "decisions", id: "demo-d2", name: "keep the monthly report format", url: "https://www.notion.so/demo-d2"),
            DeleteExtra(system: .notion, type: "risks", id: "demo-r1", name: "the export API may slip", url: "https://www.notion.so/demo-r1"),
        ]
        extras.hubspotLog = [line("calls", "901", 0), line("tasks", "T1", 1, label: "Send the pilot plan to Emily Parker"),
                             line("notes", "N1", 2), line("meetings", "M1", 3, label: "Weekly sync"),
                             line("contacts", "P1", 4, label: "Emily Parker"), line("contacts", "P2", 5, label: "Mike Brown", portal: "777")]

        var off = all
        off.notionKind = nil; off.hubspotConnected = false; off.me = nil

        func scene(_ name: String, height: CGFloat = 640, _ phase: @escaping () -> CallDeleteFlow.Phase) -> Scene {
            Scene(name: "delete-call-" + name, size: NSSize(width: 540, height: height), make: { [unowned self] in
                let flow = CallDeleteFlow(file: "/Users/Shared/LiveTipsDemo/demo.app.md", shot: phase())
                keep.append(flow)
                return AnyView(CallDeleteView(flow: flow))
            }, still: true)
        }
        var s: [Scene] = []
        s.append(scene("defaults") { .sheet(CallDeleteSheet(title: "Weekly sync with Emily Parker", facts: all, localBytes: 214_500_000)) })
        s.append(scene("unreachable") { .sheet(CallDeleteSheet(title: "Weekly sync with Emily Parker", facts: off, localBytes: 214_500_000)) })
        s.append(scene("extras", height: 900) {
            var sh = CallDeleteSheet(title: "Weekly sync with Emily Parker", facts: extras, localBytes: 214_500_000)
            sh.toggleExtras(.hubspot, on: true)
            return .sheet(sh)
        })
        s.append(scene("result", height: 700) {
            var ids = DeleteIDs(); ids.notionPageID = page; ids.notionKind = .ownPage
            ids.extras = CallDelete.hubspotExtras(extras.hubspotLog ?? []).filter { $0.type == "tasks" || $0.type == "notes" }
            var e = DeleteJournalEntry(callKey: "demo", project: "Northwind Sales", title: "Weekly sync with Emily Parker",
                                       plan: [.hubspot, .notion, .server, .local, .pacenote], ids: ids, extras: [.hubspot])
            e.results = ["hubspot": .deleted, "notion": .failed(CallDeleteNotion.noAccess), "server": .alreadyGone,
                         "local": .deleted, "pacenote": .deleted]
            e.extraResults = ["hubspot/tasks/T1": .deleted, "hubspot/notes/N1": .failed(CallDeleteExtrasRun.changed)]
            return .result(CallDeleteResult(e), running: false)
        })
        // PB-6 T10b (design B3): a long call title with the extras lists, the refusal message while a CRM write runs,
        // and a result where every place went through (Done only, no Retry). The window is a fixed 540 wide, so no narrow scene.
        let long = "Quarterly planning review with Emily Parker and the Northwind Sales leadership team: budget, hiring and the pilot rollout"
        s.append(scene("long-title", height: 900) {
            var sh = CallDeleteSheet(title: long, facts: extras, localBytes: 1_214_500_000)
            sh.toggleExtras(.hubspot, on: true)
            return .sheet(sh)
        })
        s.append(scene("refused", height: 240) {
            .refused(L("call.delete.busy", ["what": L("call.delete.busy.crm")]))
        })
        s.append(scene("result-done", height: 600) {
            var ids = DeleteIDs(); ids.notionPageID = page; ids.notionKind = .ownPage
            var e = DeleteJournalEntry(callKey: "demo", project: "Northwind Sales", title: long,
                                       plan: [.hubspot, .notion, .server, .local, .pacenote], ids: ids, extras: [])
            e.results = ["hubspot": .deleted, "notion": .deleted, "server": .deleted, "local": .deleted, "pacenote": .deleted]
            return .result(CallDeleteResult(e), running: false)
        })
        return s
    }
}
