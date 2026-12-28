import AppKit
import LiveTipsCore
import PacenoteDesign
import SwiftUI

// PB-447: the block menu of the Meeting Sheet near the bottom edge of the window. `ShotMode` runs it alone with
// LT_SHOTS_ONLY=pb447 (step shots-pb447 of the Mac build) and ends `--shots` with exit code 2 when a check fails; every line
// goes to shots.log. It opens the real sheet page (MeetingSheetTab over a temporary sheet file of fixed demo text) in a
// window of the smallest size (900 x 780), in Daybook, scrolls so the lowest block's menu button is the lowest thing in
// the window, presses the button, and prints numbers only: the panel frame, the frame of every row, the window frame and
// the visible frame of the screen (all in screen points, y up). It fails when the menu has not its six rows, when a row is
// outside the panel or when the panel is outside the visible screen. Three cases: the window in the middle of the screen,
// the window standing on the bottom edge of the screen, and the button scrolled partly out of the page.
@MainActor
enum SheetMenuWindowCheck {
    static let expectedRows = 6          // add a fact, regenerate, hide, up, down, delete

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

    /// The anchor views of the menu buttons below `root` (the view each DayMenu keeps behind its button).
    static func anchors(_ root: NSView) -> [NSView] {
        var out: [NSView] = []
        func walk(_ v: NSView) {
            if String(describing: type(of: v)).contains("DayMenuAnchor") { out.append(v) }
            v.subviews.forEach(walk)
        }
        walk(root)
        return out
    }

    static func screenFrame(_ v: NSView) -> NSRect { v.window.map { $0.convertToScreen(v.convert(v.bounds, to: nil)) } ?? .zero }

    static func run(report: @escaping @MainActor (String) -> Void, finished: @escaping @MainActor (Bool) -> Void) {
        var failed = false
        func check(_ ok: Bool, _ what: String) {
            report((ok ? "ok   " : "FAIL ") + what)
            if !ok { failed = true }
        }
        func later(_ s: Double = 0.5, _ f: @escaping @MainActor () -> Void) { DispatchQueue.main.asyncAfter(deadline: .now() + s) { f() } }
        func r(_ f: NSRect) -> String { "x \(Int(f.minX.rounded())) y \(Int(f.minY.rounded())) w \(Int(f.width.rounded())) h \(Int(f.height.rounded()))" }

        let style0 = PNThemeModel.shared.style, lang0 = SettingsWindow.model.config.uiLanguage
        let dir = NSTemporaryDirectory() + "pb447-\(getpid())"
        let path = dir + "/live/prep-pb447.sheet.json"
        try? FileManager.default.createDirectory(atPath: dir + "/live", withIntermediateDirectories: true)
        guard (try? fixture().write(toFile: path, atomically: true, encoding: .utf8)) != nil,
              let screen = NSScreen.main?.visibleFrame else {
            check(false, "the fixture or the display is missing"); finished(false); return
        }
        SheetShots.active = true            // no sidecar, no requests
        PNThemeModel.shared.style = .daybook
        SettingsWindow.model.config.uiLanguage = "en"
        let label = L("sheet.ui.block.menu")
        report("screen visible frame: \(r(screen))")

        func scrollPage(_ w: NSWindow, backBy: CGFloat) {
            var best: NSScrollView?
            func find(_ v: NSView) {
                if let s = v as? NSScrollView, s.documentView != nil, s.bounds.height > (best?.bounds.height ?? 0) { best = s }
                v.subviews.forEach(find)
            }
            if let cv = w.contentView { find(cv) }
            guard let s = best, let doc = s.documentView else { return }
            let clip = s.contentView
            let top = max(0, doc.frame.height - clip.bounds.height)
            let y = doc.isFlipped ? max(0, top - backBy) : backBy
            clip.scroll(to: NSPoint(x: 0, y: y))
            s.reflectScrolledClipView(clip)
        }

        func runCase(_ name: String, onBottomEdge: Bool, backBy: CGFloat, below: CGFloat? = nil, _ done: @escaping @MainActor () -> Void) {
            let doc = SheetDoc(path: path)
            let host = NSHostingController(rootView: Localized {
                ScrollView {
                    MeetingSheetTab(doc: doc, onRefresh: {}, onEditBlocks: {}).padding(20)
                }.background(PN.C.bg)
            })
            let w = NSWindow(contentViewController: host)
            w.styleMask.insert(.resizable)
            w.setContentSize(NSSize(width: 900, height: 780))
            w.alphaValue = 0
            if let below { w.setFrameOrigin(NSPoint(x: screen.minX + 40, y: screen.minY - below)) }
            else if onBottomEdge { w.setFrameOrigin(NSPoint(x: screen.minX + 40, y: screen.minY)) } else { w.center() }
            w.orderFront(nil)
            later(0.9) {
                scrollPage(w, backBy: backBy)
                later(0.5) {
                    guard let cv = w.contentView, let low = anchors(cv).min(by: { screenFrame($0).minY < screenFrame($1).minY }) else {
                        check(false, "\(name): no block menu button found"); w.close(); done(); return
                    }
                    let b = screenFrame(low)
                    report("\(name): window \(r(w.frame)), button \(r(b)), buttons \(anchors(cv).count)")
                    NotificationCenter.default.post(name: .pnShotPress, object: low)
                    later(0.7) {
                        guard let ctl = DayMenuController.opened, let pf = ctl.panelFrame else {
                            check(false, "\(name): the menu panel did not open"); w.close(); done(); return
                        }
                        report("\(name): panel \(r(pf))")
                        let rows = ctl.rowFrames.sorted { $0.minY < $1.minY }
                        // the list's own space: y down from the panel's top edge; the list has 6 pt above and below its rows
                        for (i, f) in rows.enumerated() { report("\(name): row \(i) \(r(f)), bottom \(Int((f.maxY + 6).rounded())) of \(Int(pf.height.rounded()))") }
                        check(rows.count == expectedRows, "\(name): the menu has \(expectedRows) rows (\(rows.count))")
                        let out = rows.filter { $0.minY < -0.5 || $0.maxY + 6 > pf.height + 0.5 }
                        check(out.isEmpty, "\(name): every row is inside the panel (\(out.count) outside)")
                        check(pf.minY >= screen.minY - 0.5 && pf.maxY <= screen.maxY + 0.5 && pf.minX >= screen.minX - 0.5 && pf.maxX <= screen.maxX + 0.5,
                              "\(name): the panel is inside the visible screen")
                        report("\(name): panel above the button: \(pf.minY >= b.maxY - 0.5), panel inside the window: \(w.frame.contains(pf))")
                        w.close()
                        later(0.3) { done() }
                    }
                }
            }
        }

        runCase("middle", onBottomEdge: false, backBy: 0) {
            runCase("bottom-edge", onBottomEdge: true, backBy: 0) {
                runCase("half-scrolled", onBottomEdge: false, backBy: 14) {
                    // the window stands 420 pt below the screen's bottom edge (a window taller than a laptop screen, moved down)
                    runCase("below-screen", onBottomEdge: false, backBy: 0, below: 420) {
                        try? FileManager.default.removeItem(atPath: dir)
                        SheetShots.active = false
                        PNThemeModel.shared.style = style0
                        SettingsWindow.model.config.uiLanguage = lang0
                        finished(!failed)
                    }
                }
            }
        }
    }
}
