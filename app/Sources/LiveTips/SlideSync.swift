import AppKit
import LiveTipsCore

// Pacenote 0.8.5 (rules/presentation.yaml > slide_sync A, app only): while the tips window presents, the current slide
// number is read from a running Keynote or PowerPoint slide show (Automation permission, asked by macOS the first time).
// Nothing is changed in the deck. When neither runs a show, access is refused or the deck is a PDF, the window stays on
// sync B (the recorder follows the PM's speech and asks before moving). Stop following turns A off for this call.

@MainActor
final class SlideSync {
    var stopped = false
    var denied = false
    var last: Int?
    var app: String?
    var map: [Int: Int] = [:]      // 0.9.7: show slide number -> deck slide number (hidden slides left out)
    var mapFor = ""
    var mapLoading = false          // PB-164 (fix round 3): deck.json is being read on ioQueue
    var mapRetry = Date.distantPast

    private static let keynote = "com.apple.iWork.Keynote", powerpoint = "com.microsoft.Powerpoint"

    /// The slide shown now, or nil (no show running, no access, stopped).
    func poll() -> (app: String, n: Int)? {
        guard !stopped, !denied else { return nil }
        for (bid, name, src) in [(Self.keynote, "Keynote", """
            tell application id "com.apple.iWork.Keynote"
              if playing then return slide number of current slide of front document
            end tell
            return 0
            """), (Self.powerpoint, "PowerPoint", """
            tell application id "com.microsoft.Powerpoint"
              if (count of slide show windows) > 0 then return slide index of slide of slide show view of slide show window 1
            end tell
            return 0
            """)] where !NSRunningApplication.runningApplications(withBundleIdentifier: bid).isEmpty {
            var err: NSDictionary?
            let r = NSAppleScript(source: src)?.executeAndReturnError(&err)
            if let e = err, (e[NSAppleScript.errorNumber] as? Int) == -1743 { denied = true; return nil }   // not allowed
            if let n = r.map({ Int($0.int32Value) }), n > 0 { return (name, n) }
        }
        return nil
    }
}

extension PrompterController {
    func pollSlides() {
        guard let r = slideSync.poll() else {
            if slideSync.app != nil { slideSync.app = nil; push("window.LiveTips && LiveTips.setFollow(null)") }
            return
        }
        // 0.9.7: Keynote and PowerPoint count hidden slides, the deck leaves them out (deck.json `src`); a hidden one is ignored.
        guard let n = deckNumber(r.n) else { return }
        guard n != slideSync.last || slideSync.app != r.app else { return }
        slideSync.last = n; slideSync.app = r.app
        // The page moves and tells the recorder (inbox slide = "<n>|keynote" / "<n>|powerpoint").
        push("window.LiveTips && LiveTips.setFollow({app: '\(r.app)', n: \(n)})")
    }

    /// The deck's slide number for the show's slide number: deck.json `src` when the deck has hidden slides.
    /// PB-164 (fix round 3): deck.json is read on ioQueue (at most once per 2 s while it has no map, as the deck may
    /// come during the call); until it is read the show's number is used as is, as for a deck without hidden slides.
    func deckNumber(_ show: Int) -> Int? {
        if slideSync.mapFor != stem || (slideSync.map.isEmpty && !slideSync.mapLoading && Date() >= slideSync.mapRetry) {
            if slideSync.mapFor != stem { slideSync.mapFor = stem; slideSync.map = [:] }
            slideSync.mapLoading = true
            slideSync.mapRetry = Date().addingTimeInterval(2)
            let st = stem, path = CallLayout.sidecar(stem, ".deck.json")
            ioQueue.async { [weak self] in
                var map: [Int: Int] = [:]
                if let d = FileManager.default.contents(atPath: path),
                   let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let slides = o["slides"] as? [[String: Any]] {
                    for s in slides { if let n = TalkMerge.num(s) { map[(s["src"] as? Int) ?? n] = n } }
                }
                DispatchQueue.main.async {
                    MainActor.assumeIsolated {
                        guard let self else { return }
                        self.slideSync.mapLoading = false
                        if self.slideSync.mapFor == st { self.slideSync.map = map }
                    }
                }
            }
        }
        if slideSync.map.isEmpty { return show }
        return slideSync.map[show]
    }

    /// The slide thumbnails of the deck read for this call (<stem>.deck.json, the PNGs next to it), once per call.
    func pushThumbs() {
        guard !transcriptPath.isEmpty, thumbsFor != stem else { return }
        guard let d = FileManager.default.contents(atPath: CallLayout.sidecar(stem, ".deck.json")),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let dir = o["dir"] as? String,
              let slides = o["slides"] as? [[String: Any]] else { return }
        thumbsFor = stem
        var map: [String: String] = [:]
        for s in slides {
            guard let n = TalkMerge.num(s) else { continue }
            let p = (dir as NSString).appendingPathComponent(String(format: "%02d.png", n))
            if let png = FileManager.default.contents(atPath: p) { map["\(n)"] = "data:image/png;base64," + png.base64EncodedString() }
        }
        if !map.isEmpty, let j = try? JSONSerialization.data(withJSONObject: map), let js = String(data: j, encoding: .utf8) {
            push("window.LiveTips && LiveTips.setThumbs(" + js + ")")
        }
    }

    /// P5 empty state, Attach presentation during the call: the deck is read and a plain talk (titles, the deck text,
    /// even budgets over the minutes left) is written as <stem>.slides.json; the recorder picks it up by itself.
    /// A full talk needs Prepare (before the next call or with Prepare again).
    func attachDeckLive() {
        guard !transcriptPath.isEmpty else { return }
        let p = NSOpenPanel()
        p.allowedContentTypes = DeckReader.types
        p.message = L("deck.formats")
        guard p.runModal() == .OK, let u = p.url else { return }
        let stem = self.stem
        let left = Self.minutesLeft() ?? 25
        Task { @MainActor in
            do {
                let info = try await DeckReader.read(u.path) { _, _ in }
                let sec = max(30, (left * 60) / max(1, info.slides.count))
                let slides: [[String: Any]] = info.slides.map { s in
                    ["n": s.n, "title": s.title, "who": "me", "sec": sec,
                     "body": s.text.split(separator: "\n").prefix(3).map { ["k": "p", "t": String($0)] }]
                }
                TalkFiles.save(["title": (u.lastPathComponent as NSString).deletingPathExtension, "slides": slides], CallLayout.sidecar(stem, ".slides.json"))
                try? FileManager.default.removeItem(atPath: CallLayout.sidecar(stem, ".deck.json"))
                try? FileManager.default.copyItem(atPath: info.jsonPath, toPath: CallLayout.sidecar(stem, ".deck.json"))
                self.thumbsFor = ""
                self.pushThumbs()
            } catch {
                let js = (try? JSONSerialization.data(withJSONObject: [L("deck.err.generic")])).flatMap { String(data: $0, encoding: .utf8) } ?? "[\"\"]"
                self.push("window.toastMsg && window.toastMsg(" + js + "[0])")
            }
        }
    }
}
