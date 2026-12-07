import Foundation

/// Ask threads (spec research/spec-pacenote-ask-threads.md, owner 07.12): the line the tips window's question becomes
/// in the engine inbox. The old {"t","text"} line stays for the skill. Pure, for CoreChecks.
public enum ThreadInbox {
    /// The engine's thread events file next to the tips file the window reads (engine.threads_path).
    public static func threadsFile(forTips tips: String) -> String {
        tips.hasSuffix(".tips.jsonl") ? String(tips.dropLast(".tips.jsonl".count)) + ".threads.jsonl" : ""
    }

    /// {"t","kind":"thread","id","text","parent"} on one line; "" without an id or a text.
    public static func line(id: String, text: String, parent: String?, t: String) -> String {
        let i = id.trimmingCharacters(in: .whitespacesAndNewlines), x = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !i.isEmpty, !x.isEmpty else { return "" }
        var d: [String: Any] = ["t": t, "kind": "thread", "id": i, "text": x]
        if let p = parent?.trimmingCharacters(in: .whitespacesAndNewlines), !p.isEmpty { d["parent"] = p }
        guard let data = try? JSONSerialization.data(withJSONObject: d, options: [.sortedKeys]),
              let s = String(data: data, encoding: .utf8) else { return "" }
        return s
    }
}

/// A source the PM clicked in a thread's answer: a file inside the project folders, or a web page (Notion, a ticket,
/// a URL). Anything else, a path that leaves the folders or a missing file, opens nothing.
public enum ThreadSource: Equatable {
    case file(String)
    case web(String)

    public static func resolve(_ ref: String, roots: [String], exists: (String) -> Bool) -> ThreadSource? {
        let r = ref.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !r.isEmpty else { return nil }
        let low = r.lowercased()
        if low.hasPrefix("https://") || low.hasPrefix("http://") {
            return URL(string: r) != nil ? .web(r) : nil
        }
        if r.range(of: "^[a-zA-Z][a-zA-Z0-9+.-]*:", options: .regularExpression) != nil { return nil }   // javascript:, file:, ...
        let clean = roots.map { ($0 as NSString).standardizingPath }.filter { !$0.isEmpty }
        func inside(_ p: String) -> Bool { clean.contains { p == $0 || p.hasPrefix($0.hasSuffix("/") ? $0 : $0 + "/") } }
        if r.hasPrefix("/") || r.hasPrefix("~") {
            let p = (r as NSString).expandingTildeInPath
            let n = (p as NSString).standardizingPath
            return inside(n) && exists(n) ? .file(n) : nil
        }
        for root in clean {
            let n = ((root as NSString).appendingPathComponent(r) as NSString).standardizingPath
            if inside(n) && exists(n) { return .file(n) }
        }
        return nil
    }
}
