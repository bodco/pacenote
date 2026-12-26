import Foundation
import LiveTipsCore

/// PB-6 T10b, test 13 of docs/specs/PB-6-delete-call-everywhere.md: every `call.delete.*` key the app can show is in en
/// and uk (the literal keys in the app's sources and the keys it builds from a prefix), the two catalogs have the same
/// `call.delete.*` keys, no text has a long dash, the keys the feature reuses exist, and the person-facing texts that go
/// with the feature are there: the PRIVACY line in EN and UK, the user docs in EN and UK (named by the menu and group
/// texts of each catalog) and the CHANGELOG entry under Unreleased.
func callDeleteStringsDocsPB6() {
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let repo = app.deletingLastPathComponent()
    func catalog(_ lang: String) -> [String: String] {
        let d = (try? Data(contentsOf: app.appendingPathComponent("Resources/i18n/\(lang).json"))) ?? Data()
        return ((try? JSONSerialization.jsonObject(with: d)) as? [String: String]) ?? [:]
    }
    func text(_ path: String) -> String { (try? String(contentsOf: repo.appendingPathComponent(path), encoding: .utf8)) ?? "" }
    let en = catalog("en"), uk = catalog("uk")
    expect(!en.isEmpty && !uk.isEmpty, "PB-6 T10b: the en and uk catalogs load")

    // MARK: keys: the two catalogs agree on call.delete.*, no long dash, no empty text
    let enKeys = Set(en.keys.filter { $0.hasPrefix("call.delete.") }), ukKeys = Set(uk.keys.filter { $0.hasPrefix("call.delete.") })
    expect(enKeys == ukKeys, "PB-6 T10b: en and uk have the same call.delete keys: \(enKeys.symmetricDifference(ukKeys).sorted())")
    for k in enKeys.union(ukKeys).sorted() {
        let e = en[k] ?? "", u = uk[k] ?? ""
        expect(!e.isEmpty && !u.isEmpty, "PB-6 T10b: \(k) has a text in en and uk")
        expect(!e.contains("\u{2014}") && !u.contains("\u{2014}"), "PB-6 T10b: \(k) has no long dash")
    }

    // MARK: every key literal in the app's sources (not the checks) is in both catalogs
    let sources = app.appendingPathComponent("Sources")
    var used = Set<String>(), prefixes = Set<String>()
    let keyRx = try! NSRegularExpression(pattern: "\"(call\\.delete\\.[A-Za-z0-9_.]*)\"")
    if let walk = FileManager.default.enumerator(at: sources, includingPropertiesForKeys: nil) {
        for case let url as URL in walk where url.pathExtension == "swift" && !url.path.contains("/CoreChecks/") && !url.path.contains("\\CoreChecks\\") {
            let s = (try? String(contentsOf: url, encoding: .utf8)) ?? ""
            for m in keyRx.matches(in: s, range: NSRange(s.startIndex..., in: s)) {
                guard let r = Range(m.range(at: 1), in: s) else { continue }
                let k = String(s[r])
                if k.hasSuffix(".") { prefixes.insert(k) } else { used.insert(k) }
            }
        }
    }
    expect(used.count >= 40, "PB-6 T10b: the scan finds the sheet's keys in the sources (\(used.count))")
    let missing = used.filter { en[$0] == nil || uk[$0] == nil }.sorted()
    expect(missing.isEmpty, "PB-6 T10b: every call.delete key the app uses is in en and uk: missing \(missing)")

    // MARK: the keys built from a prefix: each prefix is known and every key it can build exists
    // The busy keys come from CallDeleteSheet.busy itself, one flag at a time, so a new kind there is checked here too.
    let busyFlags: [(Bool, Bool, Bool, Bool, Bool)] = [
        (true, false, false, false, false), (false, true, false, false, false), (false, false, true, false, false),
        (false, false, false, true, false), (false, false, false, false, true),
    ]
    let busyKeys = busyFlags.compactMap { f in
        CallDeleteSheet.busy(live: f.0, notes: f.1, notion: f.2, sync: f.3, crm: f.4)?.args["what"]
    }
    expect(busyKeys.count == busyFlags.count && Set(busyKeys).count == busyKeys.count && busyKeys.allSatisfy { $0.hasPrefix("call.delete.busy.") },
           "PB-6 T10b: each busy flag gives its own call.delete.busy key: \(busyKeys)")
    expect(Set(CallDeleteSheet.keys.filter { $0.hasPrefix("call.delete.busy.") }) == Set(busyKeys),
           "PB-6 T10b: the sheet's key list has exactly the busy keys busy() builds")
    let built: [String: [String]] = [
        "call.delete.": DeletePlace.allCases.map(\.rawValue),   // the result's place rows
        "call.delete.extras.": ExtraSystem.allCases.map(\.rawValue),
        "call.delete.type.": ["decision", "risk", "task", "note", "meeting", "contact"],
        "call.delete.busy.": busyKeys.map { String($0.dropFirst("call.delete.busy.".count)) },
    ]
    expect(prefixes.isSubset(of: Set(built.keys)), "PB-6 T10b: no unknown built key prefix: \(prefixes.subtracting(built.keys).sorted())")
    for (p, suffixes) in built {
        for s in suffixes { expect(en[p + s] != nil && uk[p + s] != nil, "PB-6 T10b: the built key \(p + s) is in en and uk") }
    }
    for t in ["decisions", "risks", "tasks", "notes", "meetings", "contacts"] {
        expect(!CallDeleteSheet.typeText(t).isRaw, "PB-6 T10b: the extra type \(t) has a catalog text")
    }

    // MARK: the texts the feature reuses (spec section 6)
    for k in ["callEdit.err.noAccess", "htask.open", "home.recent.notion", "home.hide", "sync.call.delete"] {
        expect(en[k] != nil && uk[k] != nil, "PB-6 T10b: the reused key \(k) is in en and uk")
    }

    // MARK: PRIVACY EN and UK: one line on deleting a call's copies in Notion and HubSpot
    let privacyEN = text("PRIVACY.md").components(separatedBy: "\n")
    let privacyUK = text("PRIVACY.uk.md").components(separatedBy: "\n")
    expect(privacyEN.contains { $0.contains("Delete call") && $0.contains("Notion") && $0.contains("HubSpot") && $0.contains("Trash") },
           "PB-6 T10b: PRIVACY.md says Delete call removes the call's copies in Notion and HubSpot and moves the files to the Trash")
    expect(privacyUK.contains { $0.contains("Видалити дзвінок") && $0.contains("Notion") && $0.contains("HubSpot") && $0.contains("Кошик") },
           "PB-6 T10b: PRIVACY.uk.md has the same line")

    // MARK: user docs EN and UK name the feature by each catalog's own texts
    let docsEN = text("docs/en/live-tips.md"), docsUK = text("docs/uk/live-tips.md")
    for k in ["call.delete.menu", "call.delete.extras.title", "call.delete.cancelRetry", "call.delete.sendAgainYes"] {
        expect(docsEN.contains(en[k] ?? "\u{0}"), "PB-6 T10b: docs/en/live-tips.md names \(k) (\(en[k] ?? ""))")
        expect(docsUK.contains(uk[k] ?? "\u{0}"), "PB-6 T10b: docs/uk/live-tips.md names \(k) (\(uk[k] ?? ""))")
    }
    expect(docsEN.contains("### 14.1z20 Delete a call everywhere") && docsUK.contains("### 14.1z20 Видалити дзвінок звідусіль"), "PB-6 T10b: the docs have the Delete call section in EN and UK")

    // MARK: the spec describes the confirm button the code has (PB-398: square danger style, red, Cancel the default)
    let spec = text("docs/specs/PB-6-delete-call-everywhere.md")
    expect(!spec.contains("not red") && !spec.contains("square Pacenote primary style")
           && spec.contains("square Pacenote danger style (red fill") && spec.contains("Cancel is the default for Return")
           && spec.contains("Delete everywhere in the second form of the window is red too"),
           "PB-398: the spec's Delete and Delete everywhere buttons are the red danger style and Cancel is the default for Return")

    // MARK: PRIVACY says which places are ticked by default (the server copy on, Notion and HubSpot only when ticked)
    expect(privacyEN.contains { $0.contains("Delete call") && $0.contains("ticked by default") && $0.contains("only when you tick them") },
           "PB-6 T10b: PRIVACY.md says the server copy is ticked by default and Notion and HubSpot only when ticked")
    expect(privacyUK.contains { $0.contains("Видалити дзвінок") && $0.contains("позначено типово") && $0.contains("лише коли ви їх позначите") },
           "PB-6 T10b: PRIVACY.uk.md says the same")

    // MARK: CHANGELOG: the entry (written under Unreleased; the whole file is read so a release keeps this green)
    let log = text("CHANGELOG.md")
    expect(log.contains("**Delete a call everywhere (PB-6).**") && log.contains("callDeleteStringsDocsPB6"),
           "PB-6 T10b: CHANGELOG has the Delete call entry")
}
