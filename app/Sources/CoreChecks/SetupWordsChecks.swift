import Foundation
import LiveTipsCore

/// PB-207 (0.32.0 S3): the install step and the permissions step in plain words. The time left never grows (it grew when
/// a part stalled or its fraction dipped: elapsed / fraction was recomputed every second), the permission states and
/// the exact System Settings panes, and the texts of the install step name no Python.
func setupWordsPB207() {
    let t0 = Date(timeIntervalSince1970: 1_000_000)
    func at(_ s: Double) -> Date { t0.addingTimeInterval(s) }

    // 1. A stalled fraction: the raw estimate (elapsed / fraction) grows every second; the shown one must not.
    var raw: [TimeInterval] = []
    var held = EtaHold()
    var shown: [TimeInterval] = []
    for s in stride(from: 10.0, through: 300.0, by: 10.0) {
        guard let r = SetupPlan.eta(fraction: 0.2, elapsed: s) else { continue }      // the fraction stays at 0.2 while time passes
        raw.append(r)
        if let v = held.feed(raw: r) { shown.append(v) }
    }
    expect((raw.last ?? 0) > (raw.first ?? 0), "PB-207: the raw estimate grows while a part stalls (the bug)")
    expect(shown.count > 5 && zip(shown, shown.dropFirst()).allSatisfy { $1 <= $0 } && shown.last == shown.first, "PB-207: the shown time left never grows while a part stalls")

    // 2. A fraction that dips (a download total grows): the estimate rises, the shown value does not.
    var h2 = EtaHold()
    expect(h2.feed(raw: 400) == 400 && h2.feed(raw: 900) == 400, "PB-207: a higher new estimate is ignored")
    expect(h2.feed(raw: 100) == 100 && h2.feed(raw: nil) == 100, "PB-207: a lower estimate is taken, no estimate keeps the last")
    expect(h2.feed(raw: 150) == 100 && h2.value == 100, "PB-207: it does not go back up after a lower one")
    expect(h2.feed(raw: 0) == 0 && h2.feed(raw: 30) == 0, "PB-207: at zero it stays at zero until the next run")
    var fresh = EtaHold()
    expect(fresh.value == nil && fresh.feed(raw: nil) == nil, "PB-207: nothing shown before the first estimate")

    // 3. The install step: size and time in numbers.
    expect(ComponentCatalog.requiredEstimate() == 2_520_000_000, "PB-207: the required parts add up to the table (\(ComponentCatalog.requiredEstimate()))")
    expect(ComponentCatalog.requiredTotal(sizes: ["whisper": 1_000_000_000]) == 1_920_000_000, "PB-207: a measured size replaces the table's")
    expect(ComponentCatalog.format(ComponentCatalog.requiredEstimate()) == "2.5 GB" && ComponentCatalog.installMinutes == "5-10", "PB-207: about 2.5 GB, 5-10 min")

    // 4. Permissions: live state, the action, the exact pane.
    expect(PermissionState.from(true) == .granted && PermissionState.from(false) == .denied && PermissionState.from(nil) == .notAsked, "PB-207: permission states")
    expect(PermissionPlan.action(.granted) == .none && PermissionPlan.action(.notAsked) == .ask && PermissionPlan.action(.denied) == .openSettings, "PB-207: permission actions")
    let panes = Dictionary(uniqueKeysWithValues: PermissionKind.allCases.map { ($0, PermissionPlan.settingsURL($0)) })
    expect(panes[.microphone]?.hasSuffix("?Privacy_Microphone") == true && panes[.systemAudio]?.hasSuffix("?Privacy_AudioCapture") == true
           && panes[.screen]?.hasSuffix("?Privacy_ScreenCapture") == true && panes[.calendars]?.hasSuffix("?Privacy_Calendars") == true
           && panes.values.allSatisfy { $0.hasPrefix("x-apple.systempreferences:com.apple.preference.security?") },
           "PB-207: every permission has its own Settings pane")
    expect(Set(panes.values).count == 4, "PB-207: the four panes are different")

    // 5. The texts: same keys in en and uk, no long dash, and none of the install step's texts names Python.
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func catalog(_ lang: String) -> [String: String] {
        let d = (try? Data(contentsOf: app.appendingPathComponent("Resources/i18n/\(lang).json"))) ?? Data()
        return ((try? JSONSerialization.jsonObject(with: d)) as? [String: String]) ?? [:]
    }
    let en = catalog("en"), uk = catalog("uk")
    expect(!en.isEmpty && !uk.isEmpty, "PB-207: the en and uk catalogs load")
    let keys = ["cl.req.head2", "cl.req.speech", "cl.req.speech.why", "cl.req.search", "cl.req.search.why", "cl.req.engine", "cl.req.engine.why",
                "cl.note.link", "cl.note.model", "cl.note.agent", "setup.python.missing", "setup.python.own", "setup.loader.now", "setup.loader.eta",
                "cl.time.note", "onb.install.title", "onb.install.body", "setup.interrupted", "setup.blocked"]
    for k in keys {
        for (lang, cat) in [("en", en), ("uk", uk)] {
            let v = cat[k] ?? ""
            expect(!v.isEmpty, "PB-207: \(k) has a text in \(lang)")
            expect(!v.lowercased().contains("python"), "PB-207: \(k) (\(lang)) does not name Python")
        }
    }
    for k in en.keys.filter({ $0.hasPrefix("perm.") || $0.hasPrefix("cl.tech.") || $0.hasPrefix("cl.time.") }) {
        expect(uk[k] != nil && !(en[k] ?? "").contains("\u{2014}") && !(uk[k] ?? "").contains("\u{2014}"), "PB-207: \(k) is in en and uk, with no long dash")
    }
    for k in PermissionKind.allCases.map(\.rawValue) {
        expect(en["perm.pane.\(k)"] != nil && uk["perm.pane.\(k)"] != nil, "PB-207: perm.pane.\(k) is in en and uk")
    }
    for s in [PermissionState.granted, .notAsked, .denied] {
        expect(en[PermissionPlan.statusKey(s)] != nil && uk[PermissionPlan.statusKey(s)] != nil, "PB-207: the status text of \(s) is in en and uk")
    }
    expect(en["cl.req.head2"]?.contains("{size}") == true && en["cl.req.head2"]?.contains("{min}") == true, "PB-207: the header takes the size and the minutes")
}
