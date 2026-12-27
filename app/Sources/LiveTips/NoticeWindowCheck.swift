import AppKit
import LiveTipsCore
import PacenoteDesign
import SwiftUI

// PB-439: the notice check of Home and Settings. `ShotMode` runs it as a step of `--shots` (alone with LT_SHOTS_ONLY=pb439)
// and ends `--shots` with exit code 2 when a check fails (every line in shots.log; the size lines, the failed ones and a
// closing line on stderr). It runs wherever `--shots` runs, for example the Mac build's appshots step. It opens the real windows
// (`HomeWindow.makeWindow`, `SettingsWindow.makeWindow`, invisible, under a probe-only autosave name), posts the longest
// notice (an error, so it stays) in English and Ukrainian in every style, and compares the window frame before the notice,
// with it and after it is closed. An offscreen shot draws a fixed size and cannot see a window that grows.
// The control: a window of the faulty kind (a light content with the same banner and the hosting controller's default
// sizing) must grow with the same notice; if it does not, the cause named in the card does not hold and the check fails.
// Fixed demo text only; nothing is read from disk and nothing runs.
@MainActor
enum NoticeWindowCheck {
    static let probeKey = "NSWindow Frame PB439ProbeHome"

    /// A notice far longer than any the app posts: about 640 characters in one paragraph.
    static func longest(uk: Bool) -> String {
        let unit = uk
            ? "Нотатки дзвінка з Емілі не вдалося записати в папку проєкту, бо вона не відповідає; спробуйте ще раз після перевірки доступу. "
            : "The notes of the call with Emily could not be written to the project folder because it does not answer; try again after checking access. "
        return String(repeating: unit, count: 5)
    }

    /// Every line goes to `report`; `finished` gets true when every check passed.
    static func run(report: @escaping @MainActor (String) -> Void, finished: @escaping @MainActor (Bool) -> Void) {
        var failed = false
        func check(_ ok: Bool, _ what: String) {
            report((ok ? "ok   " : "FAIL ") + what)
            if !ok { failed = true }
        }
        let center = NoticeCenter.shared
        let style0 = PNThemeModel.shared.style, lang0 = SettingsWindow.model.config.uiLanguage
        func later(_ s: Double = 0.4, _ f: @escaping @MainActor () -> Void) { DispatchQueue.main.asyncAfter(deadline: .now() + s) { f() } }
        func tidy() {
            for n in center.active { center.dismiss(n.id) }
            center.clearRecent()
            UserDefaults.standard.removeObject(forKey: probeKey)
            PNThemeModel.shared.style = style0
            SettingsWindow.model.config.uiLanguage = lang0
        }

        // 1) the pure cut: the reported 2072 pt frame on the 1117 pt screen
        let screen = NSRect(x: 0, y: 0, width: 1728, height: 1050)
        let cut = WindowFit.cut(NSRect(x: 100, y: -900, width: 1280, height: 2072), to: screen)
        check(cut.height == 1050 && cut.width == 1280 && cut.minY == 0 && cut.maxY == 1050, "a frame of 2072 pt is cut to the screen: \(cut)")
        check(WindowFit.cut(NSRect(x: 100, y: 100, width: 800, height: 600), to: screen) == NSRect(x: 100, y: 100, width: 800, height: 600),
              "a frame inside the screen stays as it is")

        // 2) a saved frame taller than the screen: Home opens cut to it (the key is the probe's, never the user's)
        guard let area = NSScreen.main?.visibleFrame else {
            check(false, "no main display"); finished(false); return
        }
        UserDefaults.standard.set("100 0 1280 \(Int(area.height) + 900) \(Int(area.minX)) \(Int(area.minY)) \(Int(area.width)) \(Int(area.height))",
                                  forKey: probeKey)
        let saved = HomeWindow.makeWindow(delegate: AppDelegate(), autosave: "PB439ProbeHome")
        saved.alphaValue = 0
        check(saved.frame.height <= area.height + 0.5, "Home opens cut to the screen: \(saved.frame.height) pt on \(area.height) pt")
        saved.close()
        UserDefaults.standard.removeObject(forKey: probeKey)

        // 3) the control: the faulty kind of window grows with the notice
        let hc = NSHostingController(rootView: Localized { Color.clear.frame(minWidth: 680, minHeight: 560).noticeBanner() })
        let control = NSWindow(contentViewController: hc)
        control.setContentSize(NSSize(width: 1280, height: 860))
        control.alphaValue = 0
        control.orderFront(nil)

        // 4) the real windows, style by style and language by language
        let styles = PNStyle.allCases
        var cases: [(style: PNStyle, uk: Bool)] = []
        for s in styles { cases.append((s, false)); cases.append((s, true)) }

        func sameSize(_ a: NSRect, _ b: NSRect) -> Bool { abs(a.width - b.width) < 1 && abs(a.height - b.height) < 1 }

        func walk(_ name: String, _ w: NSWindow, _ i: Int, _ done: @escaping @MainActor () -> Void) {
            if i >= cases.count { w.close(); done(); return }
            let c = cases[i]
            PNThemeModel.shared.style = c.style
            SettingsWindow.model.config.uiLanguage = c.uk ? "uk" : "en"
            later {
                let before = w.frame
                let id = center.post(longest(uk: c.uk), level: .error, action: .settings("general"))
                later {
                    let with = w.frame
                    // the text wraps inside the window: the banner, while open, at the window's width is a few lines, not a column
                    let banner = NSHostingController(rootView: Localized { NoticeBanner() })
                    let bannerHeight = banner.sizeThatFits(in: NSSize(width: w.contentLayoutRect.width, height: 10_000)).height
                    // the same notice on one line (a width no window has): the wrapped one must be several lines taller
                    let oneLine = banner.sizeThatFits(in: NSSize(width: 40_000, height: 10_000)).height
                    center.dismiss(id)
                    later {
                        let after = w.frame
                        center.clearRecent()
                        let tag = "\(name) \(c.style.rawValue) \(c.uk ? "uk" : "en")"
                        report("banner \(tag): \(bannerHeight) pt at \(w.contentLayoutRect.width) pt wide, \(oneLine) pt on one line")
                        check(oneLine > 10 && bannerHeight >= oneLine + 24 && bannerHeight < 300 && bannerHeight < w.contentLayoutRect.height / 2,
                              "\(tag): the notice wraps inside the window into a few lines (\(bannerHeight) pt, one line \(oneLine) pt)")
                        report("sizes \(tag): before \(before.size), notice \(with.size), closed \(after.size)")
                        check(sameSize(before, with), "\(tag): the notice does not change the window (\(before.height) to \(with.height) pt)")
                        check(sameSize(before, after), "\(tag): closing the notice leaves the window as it was")
                        check(with.height <= area.height + 0.5, "\(tag): the window is not taller than the screen (\(with.height) pt)")
                        walk(name, w, i + 1, done)
                    }
                }
            }
        }

        // the control first, in English at the default style
        later {
            let before = control.frame
            let id = center.post(longest(uk: false), level: .error, action: .settings("general"))
            later {
                let grew = control.frame
                center.dismiss(id); center.clearRecent()
                control.close()
                report("control (default sizing): before \(before.size), notice \(grew.size)")
                check(grew.height > before.height + 100, "control: a window with the default sizing grows with the notice, so the cause holds (\(before.height) to \(grew.height) pt)")

                let home = HomeWindow.makeWindow(delegate: AppDelegate(), autosave: "PB439ProbeHome")
                home.alphaValue = 0
                home.orderFront(nil)
                later(0.6) {
                    walk("home", home, 0) {
                        UserDefaults.standard.removeObject(forKey: probeKey)
                        let settings = SettingsWindow.makeWindow()
                        settings.alphaValue = 0
                        settings.orderFront(nil)
                        later(0.6) {
                            walk("settings", settings, 0) {
                                tidy()
                                finished(!failed)
                            }
                        }
                    }
                }
            }
        }
    }
}
