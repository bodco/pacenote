import Foundation
import LiveTipsCore

/// PB-178: rules/help_cards.yaml, the cards behind Help > Ask about Pacenote. The same rules as
/// tools/tests/test_help_cards_pb178.py: every SettingsSearch entry has a card, every setting id exists, every card has all
/// fields in English and Ukrainian, every anchor is a GitHub heading slug of docs/<lang>/live-tips.md, no em dash.
/// The Swift package has no YAML library, so the file keeps a regular one-line-per-field shape and is read line by line.
private struct HelpCard {
    var id = ""
    var settingIDs: [String] = []
    var anchor: [String: String] = [:]
    var fields: [String: [String: String]] = [:]   // title, what, how, where, limits
    var words: [String: [String]] = [:]
}

/// GitHub's heading anchor: lower case, only letters, digits, marks, spaces, hyphens and underscores, spaces to hyphens.
func helpCardsGitHubSlug(_ heading: String) -> String {
    var out = ""
    for ch in heading.trimmingCharacters(in: .whitespaces).lowercased() where ch != "`" {
        let mark = ch.unicodeScalars.allSatisfy { [.nonspacingMark, .spacingMark, .enclosingMark].contains($0.properties.generalCategory) }
        if ch.isLetter || ch.isNumber || ch == "_" || ch == "-" || mark { out.append(ch) } else if ch == " " { out.append("-") }
    }
    return out
}

private func helpCardsHeadingSlugs(_ text: String) -> [String] {
    var seen: [String: Int] = [:], out: [String] = [], fence = false
    for line in text.split(separator: "\n", omittingEmptySubsequences: false).map(String.init) {
        if line.hasPrefix("```") { fence.toggle() }
        guard !fence, line.hasPrefix("#") else { continue }
        let hashes = line.prefix(while: { $0 == "#" }).count
        guard (1...6).contains(hashes), line.dropFirst(hashes).hasPrefix(" ") else { continue }
        let slug = helpCardsGitHubSlug(String(line.dropFirst(hashes)))
        let n = seen[slug, default: 0]
        seen[slug] = n + 1
        out.append(n == 0 ? slug : "\(slug)-\(n)")
    }
    return out
}

/// The quoted strings of one line, in order.
private func helpCardsQuoted(_ line: String) -> [String] {
    var out: [String] = [], cur = "", inside = false
    for ch in line {
        if ch == "\"" { if inside { out.append(cur); cur = "" }; inside.toggle() } else if inside { cur.append(ch) }
    }
    return out
}

private func helpCardsParse(_ text: String) -> [HelpCard] {
    var cards: [HelpCard] = []
    for raw in text.split(separator: "\n", omittingEmptySubsequences: true).map(String.init) {
        if raw.hasPrefix("#") { continue }
        let q = helpCardsQuoted(raw)
        if raw.hasPrefix("- id:") { cards.append(HelpCard()); cards[cards.count - 1].id = q.first ?? ""; continue }
        guard !cards.isEmpty else { continue }
        let key = raw.drop(while: { $0 == " " }).prefix(while: { $0 != ":" })
        let i = cards.count - 1
        switch key {
        case "setting_ids": cards[i].settingIDs = q
        case "anchor": if q.count == 2 { cards[i].anchor = ["en": q[0], "uk": q[1]] }
        case "title", "what", "how", "where", "limits":
            if q.count == 2 { cards[i].fields[String(key)] = ["en": q[0], "uk": q[1]] }
        case "words":
            // {en: ["a", "b"], uk: ["c"]}: split at the uk key
            if let r = raw.range(of: "uk: [") {
                cards[i].words = ["en": helpCardsQuoted(String(raw[..<r.lowerBound])), "uk": helpCardsQuoted(String(raw[r.lowerBound...]))]
            }
        default: break
        }
    }
    return cards
}

func helpCardsPB178() {
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent()
    func read(_ rel: String) -> String { (try? String(contentsOf: repo.appendingPathComponent(rel), encoding: .utf8)) ?? "" }
    let yaml = read("rules/help_cards.yaml")
    let cards = helpCardsParse(yaml)
    expect(!yaml.isEmpty && cards.count > 30, "PB-178: help_cards.yaml is there and has cards (\(cards.count))")

    // the slug rule, with the fixtures of the pytest (a dotted number, a backtick, an apostrophe, a modifier letter)
    expect(helpCardsGitHubSlug("14.1z13 Notices and questions inside the app (0.26, beta)") == "141z13-notices-and-questions-inside-the-app-026-beta",
           "PB-178: slug of a numbered heading")
    expect(helpCardsGitHubSlug("9. `settings.yaml`") == "9-settingsyaml", "PB-178: slug drops backticks and dots")
    expect(helpCardsGitHubSlug("Pacenote 0.8.6: зобовʼязання") == "pacenote-086-зобовʼязання", "PB-178: slug keeps the modifier letter")
    expect(helpCardsGitHubSlug("Don't stop") == "dont-stop", "PB-178: slug drops an ASCII apostrophe")

    // unique ids
    expect(Set(cards.map(\.id)).count == cards.count && !cards.contains { $0.id.isEmpty }, "PB-178: card ids are unique and not empty")

    // every field, both languages
    for c in cards {
        for f in ["title", "what", "how", "where", "limits"] {
            for lang in ["en", "uk"] {
                expect(!(c.fields[f]?[lang] ?? "").isEmpty, "PB-178: \(c.id).\(f).\(lang) is filled")
            }
        }
        for lang in ["en", "uk"] {
            expect(!(c.words[lang] ?? []).isEmpty, "PB-178: \(c.id).words.\(lang) is filled")
        }
    }

    // setting ids: all exist, all covered
    let known = Set(SettingsSearch.entries.map(\.id))
    var used = Set<String>()
    for c in cards { for s in c.settingIDs { expect(known.contains(s), "PB-178: \(c.id) names a setting id that exists: \(s)"); used.insert(s) } }
    expect(known.subtracting(used).isEmpty, "PB-178: every SettingsSearch entry has a card, missing: \(known.subtracting(used).sorted())")

    // the where line of a settings card: Settings > <pane>, and Advanced exactly when the entries sit under it
    let panes: [String: [String: String]] = ["en": ["Settings": "Settings > "], "uk": ["Settings": "Налаштування > "]]
    for lang in ["en", "uk"] {
        let raw = (try? JSONSerialization.jsonObject(with: Data(contentsOf: repo.appendingPathComponent("app/Resources/i18n/\(lang).json")))) as? [String: Any] ?? [:]
        let d = raw.compactMapValues { $0 as? String }
        let tabs = d.filter { $0.key.hasPrefix("settings.tab.") }.map(\.value)
        let advanced = d["set.advanced"] ?? "Advanced"
        for c in cards where !c.settingIDs.isEmpty {
            let w = c.fields["where"]?[lang] ?? ""
            let prefix = panes[lang]?["Settings"] ?? ""
            expect(w.hasPrefix(prefix) && tabs.contains { w.dropFirst(prefix.count).hasPrefix($0) }, "PB-178: \(c.id).where.\(lang) starts with Settings and a pane: \(w)")
            let entries = SettingsSearch.entries.filter { c.settingIDs.contains($0.id) }
            let allAdvanced = entries.allSatisfy { $0.advanced && !$0.projectPage }
            expect(w.contains(" > " + advanced) == allAdvanced, "PB-178: \(c.id).where.\(lang) says Advanced exactly when its entries sit under it: \(w)")
        }
    }

    // anchors are heading slugs in each docs file
    for lang in ["en", "uk"] {
        let slugs = Set(helpCardsHeadingSlugs(read("docs/\(lang)/live-tips.md")))
        expect(slugs.count > 60, "PB-178: docs/\(lang)/live-tips.md has headings (\(slugs.count))")
        for c in cards { expect(slugs.contains(c.anchor[lang] ?? "?"), "PB-178: \(c.id) \(lang) anchor is a heading: \(c.anchor[lang] ?? "none")") }
    }

    expect(!yaml.contains("\u{2014}"), "PB-178: no em dash in help_cards.yaml")
}
