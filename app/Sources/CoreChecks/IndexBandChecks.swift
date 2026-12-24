import Foundation
import LiveTipsCore

/// PB-340: an index request never runs at interactive priority. The app lifts the built-in embedding server to the
/// interactive band for a call, a preparation or a Meeting Sheet build (PB-166); `lt index` must be stopped before the
/// lift and may continue or start only after the background band request was answered (or timed out, then each tick
/// sends it again while lt index runs).
/// These are source-order checks of IndexService.swift (a LiveTips type CoreChecks cannot run), not runtime checks.
func indexBandPB340() {
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let idx = (try? String(contentsOf: src.appendingPathComponent("LiveTips/IndexService.swift"), encoding: .utf8)) ?? ""
    func body(_ start: String, _ end: String) -> String {
        guard let a = idx.range(of: start), let b = idx.range(of: end, range: a.upperBound..<idx.endIndex) else { return "" }
        return String(idx[a.lowerBound..<b.lowerBound])
    }
    func before(_ x: String, _ y: String, in s: String) -> Bool {
        guard let a = s.range(of: x), let b = s.range(of: y) else { return false }
        return a.lowerBound < b.lowerBound
    }

    // the rule this leans on: every reason that lifts the band also stops the indexer
    for r in IndexGentle.interactiveWhen {
        expect(IndexGentle.stopsIndexer([r]), "PB-340: \(r.rawValue) lifts the band and also stops lt index")
    }

    let hold = body("func applyHold() {", "private func holdReleased()")
    expect(!hold.isEmpty, "PB-340: applyHold is there")
    expect(before("kill(p.processIdentifier, SIGSTOP)", "if IndexGentle.interactive(now) { LocalAIService.shared.setInteractive(true) }", in: hold),
           "PB-340: lt index is stopped before the server's band lifts")
    expect(before("Self.backgroundBand()", "kill(pid, SIGCONT)", in: hold),
           "PB-340: lt index continues only after the background band request was answered or timed out")
    expect(hold.contains("else if c.interactive == false || isIndexing { LocalAIService.shared.setInteractive(false) }"),
           "PB-340: while lt index runs unheld each tick sends the background band again (a lost request)")
    expect(before("LocalAIService.startQueue.async {", "Self.backgroundBand()", in: hold),
           "PB-340: the band request that waits for its answer runs on the engine's start queue, off the main thread")

    let tick = body("private func tick() {", "private var launching = false")
    expect(tick.contains("LocalAIService.startQueue.sync { LocalAIService.shared.ensure(); Self.backgroundBand() }")
           && before("Self.backgroundBand()", "self?.launch(root:", in: tick),
           "PB-340: a new lt index starts only after the background band request")

    let band = body("private static func backgroundBand() {", "\n    }\n")
    expect(band.contains("/api/priority?mode=background") && band.contains("LocalAIService.get("),
           "PB-340: backgroundBand waits for the server's answer")
}
