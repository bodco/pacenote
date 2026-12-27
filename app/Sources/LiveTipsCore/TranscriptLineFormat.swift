import Foundation

/// One transcript line: "[10:00:24] Other [S2] (en): text". PB-429: the language tag is optional, because the sample
/// call written by versions up to 0.36.2 has lines like "[00:00:05] Mike: text" and its page said "no lines yet".
public struct TranscriptLineParts: Equatable {
    public var time: String
    public var label: String
    public var speaker: String
    public var text: String
}

public enum TranscriptLineFormat {
    private static let rx = try! NSRegularExpression(pattern: "^\\[(\\d\\d:\\d\\d:\\d\\d)\\]\\s+(.+?)(?:\\s+\\[(S\\d+)\\])?(?:\\s+\\((?:yue|haw|\\w{2})\\))?:\\s?(.*)$")

    public static func parse(_ line: String) -> TranscriptLineParts? {
        guard let m = rx.firstMatch(in: line, range: NSRange(line.startIndex..., in: line)) else { return nil }
        func g(_ i: Int) -> String { Range(m.range(at: i), in: line).map { String(line[$0]) } ?? "" }
        return TranscriptLineParts(time: g(1), label: g(2).trimmingCharacters(in: .whitespaces), speaker: g(3), text: g(4))
    }
}
