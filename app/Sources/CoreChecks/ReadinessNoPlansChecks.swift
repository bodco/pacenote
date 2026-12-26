import Foundation

/// PB-396: the Readiness tab shows only what works today. No "built later" card, no key for it, in either language.
func readinessNoPlansPB396() {
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: app.appendingPathComponent(f), encoding: .utf8)) ?? "" }
    let view = src("Sources/LiveTips/MeetingSheetView.swift")
    expect(!view.isEmpty && !view.contains("sheet.ui.ready.teamLater") && !view.contains("sheet.ui.ready.team\""),
           "PB-396: the Readiness tab has no team-later card")
    for lang in ["en", "uk"] {
        let raw = src("Resources/i18n/\(lang).json")
        let t = (try? JSONSerialization.jsonObject(with: Data(raw.utf8)) as? [String: String]) ?? [:]
        expect(!t.isEmpty && t["sheet.ui.ready.teamLater"] == nil && t["sheet.ui.ready.team"] == nil, "PB-396: the team-later keys are gone in \(lang)")
        let promises = t.filter { $0.key.hasPrefix("sheet.ui.ready") }.filter { kv in
            let v = kv.value.lowercased()
            return v.contains("built later") || v.contains("designed now") || v.contains("· later") || v.contains("зробимо пізніше") || v.contains("· пізніше")
        }
        expect(promises.isEmpty, "PB-396: no Readiness text promises a later version in \(lang)")
    }
}
