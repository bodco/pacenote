import AppKit
import LiveTipsCore
import PacenoteDesign
import SwiftUI

// PB-447: the block menu of the Meeting Sheet near the bottom edge of the window. `ShotMode` runs it alone with
// LT_SHOTS_ONLY=pb447 (step shots-pb447 of the Mac build) and ends `--shots` with exit code 2 when a check fails; every line
// goes to shots.log and stderr. It opens the real sheet page (MeetingSheetTab over a temporary sheet file of fixed demo
// text) in a window of the smallest size (900 x 780), in Daybook, scrolls the page so that a block's menu button stands on
// the window's bottom edge, presses the button and prints one line of numbers per case: the screen's visible frame, the
// window, the button, the panel and the rows (all in screen points, y up; rows in the list's own space, y down). Each case
// first proves its own setup ("case not set up" fails it), then fails when the menu has not its six rows, a row is outside
// the panel or the panel is outside the visible screen.
@MainActor
enum SheetMenuWindowCheck {
    static let expectedRows = 6          // add a fact, regenerate, hide, up, down, delete

    /// A window macOS does not pull back onto the screen: the case of a window that stands below the screen's bottom edge.
    final class FreeWindow: NSWindow {
        override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect { frameRect }
    }

    enum Place { case middle, onBottomEdge, belowScreen }

    struct Case {
        let name: String
        let place: Place
        let lang: String
        let clipped: CGFloat        // how much of the button is below the window's bottom edge (0: it stands on the edge)
    }

    static let cases: [Case] = [
        Case(name: "edge", place: .middle, lang: "en", clipped: 0),
        Case(name: "edge-half", place: .middle, lang: "en", clipped: 0.5),
        Case(name: "edge-uk", place: .middle, lang: "uk", clipped: 0),
        Case(name: "screen-edge", place: .onBottomEdge, lang: "en", clipped: 0),
        Case(name: "below-screen", place: .belowScreen, lang: "en", clipped: 0),
    ]

    static func fixture() -> String {
        let blocks = (0..<14).map { i in
            """
            {"id":"b\(i)","type":"company","title":"Block \(i)","visible":true,"only_if_data":false,"order":\(i),"edited_by_user":false,
             "facts":[{"id":"f\(i)a","text":"Mike Carter leads the pilot with Emily Parker.","source_ids":[],"status":"found","origin":"model"},
                      {"id":"f\(i)b","text":"The pilot starts in March.","source_ids":[],"status":"found","origin":"model"}]}
            """
        }.joined(separator: ",")
        return """
        {"schema":"pacenote.sheet/1","id":"pb447","title":"Meeting Sheet: Orbit","meeting_ref":{"start":"2026-11-26T10:00:00Z"},
         "mode":"quick","preset":"blank","language":"en","sources":[],"blocks":[\(blocks)]}
        """
    }

    /// The anchor views of the menu buttons below `root` (the view each DayMenu keeps behind its button), top first.
    static func anchors(_ root: NSView) -> [NSView] {
        var out: [NSView] = []
        func walk(_ v: NSView) {
            if String(describing: type(of: v)).contains("DayMenuAnchor") { out.append(v) }
            v.subviews.forEach(walk)
        }
        walk(root)
        return out.sorted { screenFrame($0).minY > screenFrame($1).minY }
    }

    static func screenFrame(_ v: NSView) -> NSRect { v.window.map { $0.convertToScreen(v.convert(v.bounds, to: nil)) } ?? .zero }

    /// The page's scroll view (the tallest one with a document).
    static func pageScroll(_ w: NSWindow) -> NSScrollView? {
        var best: NSScrollView?
        func find(_ v: NSView) {
            if let s = v as? NSScrollView, s.documentView != nil, s.bounds.height > (best?.bounds.height ?? 0) { best = s }
            v.subviews.forEach(find)
        }
        if let cv = w.contentView { find(cv) }
        return best
    }

    /// Moves the page so that the button's bottom stands `by` points above (negative: below) the scroll view's bottom.
    static func scroll(_ s: NSScrollView, button: NSView, by: CGFloat) {
        guard let doc = s.documentView else { return }
        let clip = s.contentView
        let d = screenFrame(button).minY - screenFrame(s).minY - by          // how far the button has to go down on screen
        var y = clip.bounds.origin.y + (doc.isFlipped ? -d : d)
        y = min(max(0, y), max(0, doc.frame.height - clip.bounds.height))
        clip.scroll(to: NSPoint(x: clip.bounds.origin.x, y: y))
        s.reflectScrolledClipView(clip)
    }

    static func run(report: @escaping @MainActor (String) -> Void, finished: @escaping @MainActor (Bool) -> Void) {
        var failed = false
        func check(_ ok: Bool, _ what: String) {
            report((ok ? "ok   " : "FAIL ") + what)
            if !ok { failed = true }
        }
        func later(_ s: Double = 0.5, _ f: @escaping @MainActor () -> Void) { DispatchQueue.main.asyncAfter(deadline: .now() + s) { f() } }
        func r(_ f: NSRect) -> String { "\(Int(f.minX.rounded())),\(Int(f.minY.rounded())) \(Int(f.width.rounded()))x\(Int(f.height.rounded()))" }

        let style0 = PNThemeModel.shared.style, lang0 = L10n.lang
        let dir = NSTemporaryDirectory() + "pb447-\(getpid())"
        let path = dir + "/live/prep-pb447.sheet.json"
        try? FileManager.default.createDirectory(atPath: dir + "/live", withIntermediateDirectories: true)
        guard (try? fixture().write(toFile: path, atomically: true, encoding: .utf8)) != nil, NSScreen.main != nil else {
            check(false, "the fixture or the display is missing"); finished(false); return
        }
        SheetShots.active = true            // no sidecar, no requests; the check's button press is heard only now
        PNThemeModel.shared.style = .daybook

        func runCase(_ c: Case, _ done: @escaping @MainActor () -> Void) {
            L10n.set(c.lang)
            let doc = SheetDoc(path: path)
            let host = NSHostingController(rootView: Localized {
                ScrollView {
                    MeetingSheetTab(doc: doc, onRefresh: {}, onEditBlocks: {}).padding(20)
                }.background(PN.C.bg)
            })
            let w: NSWindow = c.place == .belowScreen ? FreeWindow(contentViewController: host) : NSWindow(contentViewController: host)
            w.styleMask.insert(.resizable)
            w.setContentSize(NSSize(width: 900, height: 780))
            w.alphaValue = 0
            w.center()
            w.orderFront(nil)
            func close() { w.orderOut(nil); w.close(); later(0.3) { done() } }
            let screen = (w.screen ?? NSScreen.main)?.visibleFrame ?? .zero         // the frame the menu itself takes
            var ticks = 0

            // Every step waits for a state, never for a time: `settle` ticks every 0.1 s (at most `limit` ticks) and calls
            // `then(true)` once `ok` held on `need` ticks in a row; `fix` is run on every tick `ok` does not hold.
            func settle(_ limit: Int, need: Int = 3, fix: @escaping @MainActor () -> Void = {}, _ ok: @escaping @MainActor () -> Bool,
                        _ then: @escaping @MainActor (Bool) -> Void) {
                var left = limit, run = 0
                @MainActor func tick() {
                    ticks += 1
                    w.contentView?.layoutSubtreeIfNeeded()
                    if ok() { run += 1 } else { run = 0; fix() }
                    if run >= need { then(true); return }
                    left -= 1
                    if left <= 0 { then(false); return }
                    later(0.1) { tick() }
                }
                tick()
            }

            // 1. the page is drawn: its height and its number of menu buttons stay the same on 3 ticks
            var last = (h: CGFloat(-1), n: -1)
            settle(60, {
                guard let s = pageScroll(w), let cv = w.contentView else { return false }
                if c.place == .onBottomEdge, abs(w.frame.minY - screen.minY) > 0.5 { w.setFrameOrigin(NSPoint(x: screen.minX + 40, y: screen.minY)) }
                let now = (h: s.documentView?.frame.height ?? 0, n: anchors(cv).count)
                defer { last = now }
                return now.n >= 3 && now == last
            }) { drawn in
                guard drawn, let s = pageScroll(w), let cv = w.contentView else {
                    check(false, "\(c.name): case not set up (the page did not settle: \(last.n) menu buttons, height \(Int(last.h)), \(ticks) ticks)"); close(); return
                }
                let all = anchors(cv)
                let pick = all[all.count / 2]                       // a block in the middle of the page: the scroll is never at an end
                let bh = screenFrame(pick).height
                @MainActor func atEdge() -> Bool { abs(screenFrame(pick).minY - (screenFrame(s).minY - bh * c.clipped)) <= 1.5 }
                @MainActor func placed() -> Bool {
                    let b = screenFrame(pick), wf = w.frame
                    switch c.place {
                    case .middle: return atEdge() && wf.minY >= screen.minY - 0.5
                    case .onBottomEdge: return atEdge() && abs(wf.minY - screen.minY) <= 1
                    case .belowScreen: return atEdge() && b.maxY + 6 < screen.minY
                    }
                }
                @MainActor func head() -> String {
                    let clip = s.contentView
                    let sc = r(screen), wf = r(w.frame), pg = r(screenFrame(s)), bt = r(screenFrame(pick))
                    let y = Int(clip.bounds.origin.y.rounded()), h = Int((s.documentView?.frame.height ?? 0).rounded())
                    return "\(c.name) [\(c.lang)]: screen \(sc), window \(wf), page \(pg), button \(bt), scroll \(y) of \(h), \(ticks) ticks"
                }
                // 2. the button stands on the page's bottom edge (scrolled again while a layout pass moves it), then for the
                // case below the screen the whole window goes down until the button is 40 pt under the screen's bottom edge;
                // the window then stays still: a move after the menu opened would close it
                settle(60, need: 4, fix: {
                    if !atEdge() { scroll(s, button: pick, by: -bh * c.clipped) }
                    else if c.place == .belowScreen {
                        let b = screenFrame(pick)
                        w.setFrameOrigin(NSPoint(x: screen.minX + 40, y: w.frame.minY - (b.maxY - screen.minY) - 40))
                    }
                }, placed) { ready in
                    guard ready else { report(head()); check(false, "\(c.name): case not set up"); close(); return }
                    let b = screenFrame(pick)
                    // 3. one press; pressed again only when no menu is open (a press toggles it), at most twice more
                    var presses = 0, everOpened = false, lastFrame: CGRect?
                    @MainActor func press() { presses += 1; NotificationCenter.default.post(name: .pnShotPress, object: pick) }
                    press()
                    settle(50, need: 2, fix: {
                        let open = DayMenuController.opened?.isOpen == true
                        everOpened = everOpened || open
                        if !open && presses < 3 && ticks % 10 == 0 { press() }
                    }, {
                        guard let ctl = DayMenuController.opened, ctl.isOpen, let pf = ctl.panelFrame, ctl.rowFrames.count == expectedRows else { return false }
                        everOpened = true
                        defer { lastFrame = pf }
                        return pf == lastFrame
                    }) { _ in
                        guard let ctl = DayMenuController.opened, ctl.isOpen, let pf = ctl.panelFrame else {
                            report(head()); check(false, "\(c.name): the menu panel did not open (\(presses) presses, opened before: \(everOpened))"); close(); return
                        }
                        let rows = ctl.rowFrames.sorted { $0.minY < $1.minY }
                        // the list has 6 pt above and below its rows
                        let top = rows.map(\.minY).min() ?? 0, bottom = (rows.map(\.maxY).max() ?? 0) + 6
                        let where_ = pf.minY >= b.maxY - 0.5 ? "above" : pf.maxY <= b.minY + 0.5 ? "below" : "over"
                        report("\(head()), presses \(presses), panel \(r(pf)) \(where_) the button, rows \(rows.count) from \(Int(top.rounded())) to \(Int(bottom.rounded())) of \(Int(pf.height.rounded()))")
                        check(rows.count == expectedRows, "\(c.name): the menu has \(expectedRows) rows (\(rows.count))")
                        let out = rows.filter { $0.minY < -0.5 || $0.maxY + 6 > pf.height + 0.5 }
                        check(out.isEmpty, "\(c.name): every row is inside the panel (\(out.count) outside)")
                        check(pf.minY >= screen.minY - 0.5 && pf.maxY <= screen.maxY + 0.5 && pf.minX >= screen.minX - 0.5 && pf.maxX <= screen.maxX + 0.5,
                              "\(c.name): the panel is inside the visible screen")
                        ctl.close(focus: false)
                        close()
                    }
                }
            }
        }

        func step(_ i: Int) {
            guard i < cases.count else {
                try? FileManager.default.removeItem(atPath: dir)
                SheetShots.active = false
                PNThemeModel.shared.style = style0
                L10n.set(lang0)
                finished(!failed)
                return
            }
            runCase(cases[i]) { step(i + 1) }
        }
        step(0)
    }
}
