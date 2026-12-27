import AppKit
import LiveTipsCore
import SwiftUI

// PB-428: the size check of the "Delete call…" window. `ShotMode` runs it as the first step of `--shots` (alone with
// LT_SHOTS_ONLY=pb428) and ends `--shots` with exit code 2 when a check fails (every line in shots.log, the failed ones on
// stderr). The team gate's appshots step runs `--shots` for a diff with a view, window or sheet file in
// app/Sources/LiveTips and at a release, so this file's own changes bring it in. It measures the fitting size of the real hosting view for the loading
// line, the list, a long list and the result, and the real window (`DeleteCallPanel.makeWindow`, invisible) while its
// phase turns from loading into the list and into the result. The offscreen shots draw a fixed 540 x 640, so they cannot
// see a window that is too short. Fixed demo facts only (Mike Carter, Emily Parker); nothing is read from disk, nothing runs.
@MainActor
enum CallDeleteWindowCheck {
    /// Every line goes to `report`; `finished` gets true when every check passed (about 1.2 s later, on the main queue).
    static func run(report: @escaping @MainActor (String) -> Void, finished: @escaping @MainActor (Bool) -> Void) {
        var failed = false
        func check(_ ok: Bool, _ what: String) {
            report((ok ? "ok   " : "FAIL ") + what)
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
        report("fitting sizes: loading \(loading), list \(list), long list \(big), result \(done)")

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

        // the real window, opened on the loading line as `show` opens it: it grows into the list, then the result. The
        // window follows its phase through a main-queue watch, so each height is read on a later turn of the main queue.
        let winFlow = CallDeleteFlow(file: file, shot: .loading)
        let w = DeleteCallPanel.makeWindow(flow: winFlow)
        w.alphaValue = 0
        w.orderFront(nil)
        func content() -> CGFloat { w.contentRect(forFrameRect: w.frame).height }
        func later(_ f: @escaping @MainActor () -> Void) { DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { f() } }
        later {
            let opened = content()
            winFlow.phase = .sheet(sheet)
            later {
                let asList = content()
                winFlow.phase = .result(result, running: false)
                later {
                    let asResult = content()
                    w.close()
                    report("window heights: loading \(opened), list \(asList), result \(asResult)")
                    check(asList > opened + 100, "the loading window grows when the list arrives (\(opened) to \(asList) pt)")
                    check(abs(asList - list.height) < 2, "window grows into the list: \(asList) pt, fits \(list.height) pt")
                    check(abs(asResult - done.height) < 2, "window follows into the result: \(asResult) pt, fits \(done.height) pt")
                    finished(!failed)
                }
            }
        }
    }
}
