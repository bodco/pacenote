import Foundation

/// PB-255 (owner 15.12): suggested "heard as" variants for the PM dictionary. After each call the recorder compares
/// the call's terms with the project's past transcripts and writes <app folder>/heard-suggestions.json
/// (recorder/src/heard_variants.py): "Moov" written as "Move", "Plaid" as "plate". A waiting suggestion only puts the
/// correct word into the recognizer prompt; it never changes transcript text. Settings > Transcription shows them:
/// Add moves the variant into the dictionary (from then on it is replaced in the transcript), Dismiss hides it for good.
public struct HeardSuggestion: Equatable, Identifiable {
    public var project: String
    public var word: String
    public var heard: String
    public var count: Int
    public var id: String { project + "|" + word.lowercased() + "|" + heard.lowercased() }
    public init(project: String, word: String, heard: String, count: Int = 0) {
        self.project = project; self.word = word; self.heard = heard; self.count = count
    }
}

public enum HeardSuggestions {
    public static let fileName = "heard-suggestions.json"
    public static let schema = "pacenote.heard-suggestions/1"

    public static func url(appRoot: String) -> URL {
        URL(fileURLWithPath: (appRoot as NSString).appendingPathComponent(fileName))
    }

    static func read(_ url: URL) -> [String: Any]? {
        guard let d = try? Data(contentsOf: url),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
              o["schema"] as? String == schema else { return nil }
        return o
    }

    /// One row per (term, variant), the file's order; a variant the dictionary already has for that word is left out.
    public static func load(_ url: URL, dictionary: [DictionaryEntry] = []) -> [HeardSuggestion] {
        guard let o = read(url) else { return [] }
        var have = Set<String>()
        for e in dictionary { for h in e.heard { have.insert(e.word.lowercased() + "|" + h.lowercased()) } }
        var out: [HeardSuggestion] = [], seen = Set<String>()
        for r in (o["suggestions"] as? [[String: Any]]) ?? [] {
            guard let w = r["word"] as? String, !w.isEmpty else { continue }
            let p = r["project"] as? String ?? ""
            for h in (r["heard"] as? [String]) ?? [] where !h.isEmpty && h.lowercased() != w.lowercased() {
                let s = HeardSuggestion(project: p, word: w, heard: h, count: r["count"] as? Int ?? 0)
                if !have.contains(w.lowercased() + "|" + h.lowercased()) && seen.insert(s.id).inserted { out.append(s) }
            }
        }
        return out
    }

    /// The dictionary with the suggestion added: the variant joins the row of the same word (any case), else a new row.
    public static func accept(_ s: HeardSuggestion, into dictionary: [DictionaryEntry]) -> [DictionaryEntry] {
        var d = dictionary
        if let i = d.firstIndex(where: { $0.word.trimmingCharacters(in: .whitespaces).lowercased() == s.word.lowercased() }) {
            if !d[i].heard.contains(where: { $0.lowercased() == s.heard.lowercased() }) { d[i].heard.append(s.heard) }
        } else {
            d.append(DictionaryEntry(word: s.word, heard: [s.heard]))
        }
        return d
    }

    /// The suggestion taken off the file (Add or Dismiss); Dismiss also remembers the pair so it is never suggested
    /// again. Other rows, projects and keys stay as they are. False when the file is missing or unreadable.
    @discardableResult
    public static func remove(_ s: HeardSuggestion, from url: URL, dismiss: Bool) -> Bool {
        guard var o = read(url) else { return false }
        var rows: [[String: Any]] = []
        for var r in (o["suggestions"] as? [[String: Any]]) ?? [] {
            if (r["project"] as? String ?? "") == s.project, (r["word"] as? String ?? "").lowercased() == s.word.lowercased() {
                let left = ((r["heard"] as? [String]) ?? []).filter { $0.lowercased() != s.heard.lowercased() }
                if left.isEmpty { continue }
                r["heard"] = left
            }
            rows.append(r)
        }
        o["suggestions"] = rows
        if dismiss {
            var gone = (o["dismissed"] as? [[String: Any]]) ?? []
            gone.append(["word": s.word, "heard": s.heard])
            o["dismissed"] = gone
        }
        guard let data = try? JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted, .sortedKeys]) else { return false }
        return (try? data.write(to: url, options: .atomic)) != nil
    }
}
