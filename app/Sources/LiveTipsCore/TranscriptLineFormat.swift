import Foundation

/// One transcript line: "[10:00:24] Other [S2] (en): text". PB-429: the language tag is optional, because the sample
/// call written by versions up to 0.36.2 has lines like "[00:00:05] Mike: text" and its page said "no lines yet".
/// A line with a language is read first, exactly as before; only a line it does not match is tried without one
/// (so "[10:00:24] Dr: Smith (en): hi" keeps the label "Dr: Smith"). lang is "" on such a line.
public struct TranscriptLineParts: Equatable {
    public var time: String
    public var label: String
    public var speaker: String
    public var lang: String
    public var text: String
}

public enum TranscriptLineFormat {
    private static let withLang = try! NSRegularExpression(pattern: "^\\[(\\d\\d:\\d\\d:\\d\\d)\\]\\s+(.+?)(?:\\s+\\[(S\\d+)\\])?\\s+\\((\\w{2,})\\):\\s?(.*)$")
    private static let noLang = try! NSRegularExpression(pattern: "^\\[(\\d\\d:\\d\\d:\\d\\d)\\]\\s+(.+?)(?:\\s+\\[(S\\d+)\\])?:\\s?(.*)$")

    public static func parse(_ line: String) -> TranscriptLineParts? {
        let r = NSRange(line.startIndex..., in: line)
        func g(_ m: NSTextCheckingResult, _ i: Int) -> String { Range(m.range(at: i), in: line).map { String(line[$0]) } ?? "" }
        if let m = withLang.firstMatch(in: line, range: r) {
            return TranscriptLineParts(time: g(m, 1), label: g(m, 2).trimmingCharacters(in: .whitespaces), speaker: g(m, 3), lang: g(m, 4), text: g(m, 5))
        }
        guard let m = noLang.firstMatch(in: line, range: r) else { return nil }
        return TranscriptLineParts(time: g(m, 1), label: g(m, 2).trimmingCharacters(in: .whitespaces), speaker: g(m, 3), lang: "", text: g(m, 4))
    }
}
