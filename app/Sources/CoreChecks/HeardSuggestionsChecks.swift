import Foundation
import LiveTipsCore

/// PB-255: the suggested "heard as" variants enter the dictionary only on Add; Dismiss keeps them out for good.
func heardSuggestionsPB255() {
    let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb255-\(UUID().uuidString)")
    try? FileManager.default.createDirectory(at: tmp, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: tmp) }
    let url = HeardSuggestions.url(appRoot: tmp.path)
    expect(HeardSuggestions.load(url).isEmpty, "PB-255: no file, no suggestions")
    let file = #"{"schema": "pacenote.heard-suggestions/1", "dismissed": [], "suggestions": ["#
        + #"{"project": "northpoint", "word": "Moov", "heard": ["Move", "Mu"], "count": 4},"#
        + #"{"project": "northpoint", "word": "Plaid", "heard": ["plate"], "count": 2},"#
        + #"{"project": "other", "word": "DRB", "heard": ["ERD"], "count": 2}]}"#
    try? Data(file.utf8).write(to: url)
    let dict = [DictionaryEntry(word: "moov", heard: ["Mu"])]
    let rows = HeardSuggestions.load(url, dictionary: dict)
    expect(rows.map { $0.word + ">" + $0.heard } == ["Moov>Move", "Plaid>plate", "DRB>ERD"],
           "PB-255: one row per variant, a variant the dictionary has is left out (got \(rows.map { $0.heard }))")

    // Add: the variant joins the row of the same word; a new word gets its own row
    var d = HeardSuggestions.accept(rows[0], into: dict)
    expect(d.count == 1 && d[0].heard == ["Mu", "Move"], "PB-255: Add joins the existing word's variants")
    d = HeardSuggestions.accept(rows[1], into: d)
    expect(d.count == 2 && d[1].word == "Plaid" && d[1].heard == ["plate"], "PB-255: Add makes a new dictionary row")
    expect(HeardSuggestions.accept(rows[0], into: d) == d, "PB-255: adding the same variant twice changes nothing")
    expect(HeardSuggestions.remove(rows[0], from: url, dismiss: false), "PB-255: the added row leaves the file")
    expect(HeardSuggestions.load(url).map { $0.heard } == ["Mu", "plate", "ERD"], "PB-255: only that variant is gone")

    // Dismiss: off the file and remembered, the dictionary untouched
    expect(HeardSuggestions.remove(rows[1], from: url, dismiss: true), "PB-255: dismiss writes the file")
    let o = (try? JSONSerialization.jsonObject(with: Data(contentsOf: url))) as? [String: Any]
    let gone = (o?["dismissed"] as? [[String: String]]) ?? []
    expect(gone == [["word": "Plaid", "heard": "plate"]], "PB-255: a dismissed pair is remembered")
    expect(HeardSuggestions.load(url).map { $0.word } == ["Moov", "DRB"], "PB-255: the Plaid row is gone, others stay")
    expect(o?["schema"] as? String == HeardSuggestions.schema, "PB-255: the file keeps its schema")
    expect(!HeardSuggestions.remove(rows[0], from: tmp.appendingPathComponent("none.json"), dismiss: true),
           "PB-255: a missing file is not created by a dismiss")
}
