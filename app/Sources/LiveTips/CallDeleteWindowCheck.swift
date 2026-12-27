import AppKit
import LiveTipsCore
import SwiftUI

// PB-428: `LiveTips --check-delete-window` (hidden developer flag, run by QA and the Mac gate; prints one line per check
// and exits 1 when one fails). It measures the fitting size of the real hosting view of the "Delete call…" window,
// the one the window itself takes, for the loading line, the list, a long list and the result, and when the same
// view grows after its phase changes. The offscreen shots draw a fixed 540 x 640, so they cannot see a window that is
// too short. Fixed demo facts only (Mike Carter, Emily Parker); nothing is read from disk, nothing runs.
@MainActor
enum CallDeleteWindowCheck {
    static func run() -> Int32 {
        var failed = false
        func check(_ ok: Bool, _ what: String) {
            print((ok ? "ok   " : "FAIL ") + what)
            if !ok { failed = true }
        }
        func fit(_ flow: CallDeleteFlow) -> NSSize {
            let host = NSHostingView(rootView: Localized { CallDeleteView(flow: flow) })
            return host.fittingSize
        }
        /// What the window may shrink to: a ScrollView with only a maximum shrinks to nothing here, and the window with it.
        func squeezed(_ flow: CallDeleteFlow) -> NSSize {
            NSHostingController(rootView: Localized { CallDeleteView(flow: flow) }).sizeThatFits(in: NSSize(width: 540, height: 1))
        }

        var facts = DeleteFacts()
        facts.recordExists = true; facts.localFiles = 9
        facts.notionURL = "https://www.notion.so/Weekly-sync-0123456789abcdef0123456789abcdef"
        facts.notionKind = .ownPage; facts.notionConnected = true
        facts.hubspotCallID = "901"; facts.hubspotConnected = true; facts.hubspotPortalOK = true; facts.hubspotPortal = "500"
        var st = CallSync.State(); st.callID = "demo-call"
        facts.serverState = st
        facts.me = PacenoteServer.Me(email: "mike@example.com", name: "Mike Carter", orgs: [], userID: "demo-user")
        let title = "Weekly sync with Emily Parker"
        let sheet = CallDeleteSheet(title: title, facts: facts, localBytes: 214_500_000)

        var many = facts
        many.notionExtras = (1...40).map {
            DeleteExtra(system: .notion, type: "decisions", id: "d\($0)", name: "decision \($0) with Emily Parker", url: "https://www.notion.so/d\($0)")
        }
        var long = CallDeleteSheet(title: title, facts: many, localBytes: 214_500_000)
        long.toggleExtras(.notion, on: true)
        long.expand(.notion)        // every one of the 40 items is a line, not folded behind "more"

        var e = DeleteJournalEntry(callKey: "demo", project: "Northwind Sales", title: title,
                                   plan: [.hubspot, .notion, .server, .local, .pacenote], ids: DeleteIDs(), extras: [])
        e.results = ["hubspot": .deleted, "notion": .deleted, "server": .deleted, "local": .deleted, "pacenote": .deleted]
        let result = CallDeleteResult(e)

        let file = "/Users/Shared/LiveTipsDemo/demo.app.md"
        let loading = fit(CallDeleteFlow(file: file, shot: .loading))
        let list = fit(CallDeleteFlow(file: file, shot: .sheet(sheet)))
        let big = fit(CallDeleteFlow(file: file, shot: .sheet(long)))
        let done = fit(CallDeleteFlow(file: file, shot: .result(result, running: false)))
        print("fitting sizes: loading \(loading), list \(list), long list \(big), result \(done)")

        check(loading.width == 540 && list.width == 540 && big.width == 540 && done.width == 540, "the window is 540 wide in every state")
        // the faulty window was 540 x 199: its lists shrank to nothing when squeezed, so the squeezed height is the test
        for (name, flow, fitted) in [("loading", CallDeleteFlow(file: file, shot: .loading), loading),
                                     ("list", CallDeleteFlow(file: file, shot: .sheet(sheet)), list),
                                     ("long list", CallDeleteFlow(file: file, shot: .sheet(long)), big),
                                     ("result", CallDeleteFlow(file: file, shot: .result(result, running: false)), done)] {
            let s = squeezed(flow)
            check(abs(s.height - fitted.height) < 1, "\(name): squeezed to 0 pt the window stays \(fitted.height) pt, was \(s.height) pt")
        }
        check(list.height > loading.height + 100, "list: taller than loading by the rows (\(loading.height) to \(list.height) pt)")
        check(done.height > loading.height + 100, "result: taller than loading by the lines (\(done.height) pt)")
        check(big.height > list.height, "long list: taller than the five-place list, up to the cap (\(big.height) pt)")
        check(big.height < list.height + 520, "long list: the 520 pt cap holds, the rest scrolls (\(big.height) pt)")

        // one view, the phase changes: the loading window becomes the list, then the result
        let flow = CallDeleteFlow(file: file, shot: .loading)
        let hc = NSHostingController(rootView: Localized { CallDeleteView(flow: flow) })
        let tight = NSSize(width: 540, height: 1)      // the window may not shrink below what it shows
        let before = hc.sizeThatFits(in: tight)
        flow.phase = .sheet(sheet)
        let afterList = hc.sizeThatFits(in: tight)
        flow.phase = .result(result, running: false)
        let afterResult = hc.sizeThatFits(in: tight)
        check(afterList.height > before.height + 100, "the loading window grows when the list arrives (\(before.height) to \(afterList.height) pt)")
        check(afterResult.height > before.height + 100, "the window follows the phase into the result (\(afterResult.height) pt)")
        return failed ? 1 : 0
    }
}
