import CryptoKit
import Foundation

/// PB-178: Help > Ask about Pacenote. The pure part: what the engine one-shot (`python -m livetips_m0.docs_ask`) prints,
/// the docs link, the support mail, and the docs-gap event with its consent gate. The views and the process are in
/// LiveTips/SettingsAskAbout.swift.
public enum AskAbout {
    public struct DocLink: Equatable, Sendable {
        public let anchor: String
        public let title: String
        public init(anchor: String, title: String) { self.anchor = anchor; self.title = title }
    }

    /// The fixed answer shape (what, how to turn on or off, where, limits, docs) from the engine, source "ai" or "card".
    public struct Answer: Equatable, Sendable {
        public var answered = false
        public var source = "card"
        public var what = "", how = "", whereIs = "", limits = ""
        public var settingIDs: [String] = []
        public var docs: [DocLink] = []
        public var gap = false
        public var topic: String?
        public var qhash: String?          // the engine's hash of the question (16 hex), the same as in its local gaps file

        public init() {}
        /// A card from the built-in help (no AI answered).
        public var isCard: Bool { source == "card" }
        /// Something to show: at least one of the four parts.
        public var hasText: Bool { ![what, how, whereIs, limits].allSatisfy { $0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty } }
    }

    /// The engine did not run or printed no JSON line: not answered, so the support button shows.
    public static let unavailable: Answer = {
        Answer()      // not answered and no gap: an engine that did not run says nothing about the docs
    }()

    /// The last output line that starts with `{` (the tool may print other lines before it), parsed. Anything else:
    /// `unavailable`, never a crash and never raw text.
    public static func parse(output: String) -> Answer {
        guard let line = output.split(whereSeparator: \.isNewline).last(where: { $0.hasPrefix("{") }),
              let o = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any] else { return unavailable }
        return parse(object: o)
    }

    public static func parse(object o: [String: Any]) -> Answer {
        func s(_ k: String) -> String { (o[k] as? String) ?? "" }
        var a = Answer()
        a.answered = (o["answered"] as? Bool) ?? false
        a.source = (o["source"] as? String) == "ai" ? "ai" : "card"
        a.what = s("what"); a.how = s("how"); a.whereIs = s("where"); a.limits = s("limits")
        a.settingIDs = ((o["setting_ids"] as? [Any]) ?? []).compactMap { $0 as? String }.filter { !$0.isEmpty }
        a.docs = ((o["docs"] as? [Any]) ?? []).compactMap { d -> DocLink? in
            guard let m = d as? [String: Any], let anchor = m["anchor"] as? String, !anchor.isEmpty else { return nil }
            return DocLink(anchor: anchor, title: (m["title"] as? String) ?? "")
        }
        a.gap = (o["gap"] as? Bool) ?? false
        if let t = o["topic"] as? String, !t.isEmpty { a.topic = t }
        if let h = o["qhash"] as? String, isHash(h) { a.qhash = h }
        // an answer with nothing to show is not an answer
        if a.answered && !a.hasText { a.answered = false }
        return a
    }

    /// One turn of the conversation as the engine's `--history` file takes it.
    public static func historyJSON(_ turns: [(question: String, answer: String)]) -> Data? {
        let arr = turns.map { ["question": $0.question, "answer": $0.answer] }
        return try? JSONSerialization.data(withJSONObject: arr)
    }

    /// GitHub heading anchor of a docs page: <source>/blob/main/docs/<lang>/live-tips.md#<slug>. Nil without an https
    /// source (a variant with no public repository has no docs links). The fragment is set as a fragment, so a
    /// Ukrainian slug is percent-encoded the way GitHub accepts it.
    public static func docsURL(source: String, lang: String, anchor: String) -> URL? {
        guard let base = BuildVariant.link(source), !anchor.isEmpty else { return nil }
        var c = URLComponents(url: base, resolvingAgainstBaseURL: false)
        c?.path = (base.path.hasSuffix("/") ? String(base.path.dropLast()) : base.path) + "/blob/main/docs/\(lang == "uk" ? "uk" : "en")/live-tips.md"
        c?.fragment = anchor
        return c?.url
    }

    /// The support mail: to the variant's address, the question and the app version prefilled. Nil without an address.
    public static func mailto(to address: String, subject: String, question: String, version: String) -> URL? {
        let a = address.trimmingCharacters(in: .whitespaces)
        guard a.contains("@"), !a.contains(where: { $0.isWhitespace || $0 == "?" || $0 == "&" || $0 == "," }) else { return nil }
        // RFC 6068: only unreserved characters stay as they are in a header value (so & + ? # and spaces are encoded)
        let ok = CharacterSet(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
        func enc(_ s: String) -> String { s.addingPercentEncoding(withAllowedCharacters: ok) ?? "" }
        let body = question.trimmingCharacters(in: .whitespacesAndNewlines) + "\n\nPacenote " + version
        return URL(string: "mailto:" + a + "?subject=" + enc(subject) + "&body=" + enc(body))
    }

    static func isHash(_ s: String) -> Bool { s.count == 16 && s.allSatisfy { $0.isHexDigit && !$0.isUppercase } }

    /// A short hash of the question (lower-cased, spaces collapsed; the engine's docs_ask.question_hash: first 16 hex of
    /// the SHA-256): the only thing about the text that may leave.
    public static func questionHash(_ q: String) -> String {
        let norm = q.lowercased().split(whereSeparator: \.isWhitespace).joined(separator: " ")
        return SHA256.hash(data: Data(norm.utf8)).prefix(8).map { String(format: "%02x", $0) }.joined()
    }

    /// The topic as the catalog's `topic_id` takes it ([a-z0-9_], up to 40): a card id, or "none".
    public static func topicParam(_ topic: String?) -> String {
        let t = (topic ?? "").lowercased().map { $0.isASCII && ($0.isLetter || $0.isNumber) ? String($0) : "_" }.joined()
        let cut = String(t.prefix(40))
        return cut.isEmpty ? "none" : cut
    }

    /// The docs-gap event, or nil: it exists only when the answer says gap and Help improve Pacenote
    /// (AppConfig.shareUsage) is on. Topic and hash only, never the words.
    public static func gapEvent(answer: Answer, question: String, shareUsage: Bool) -> (name: String, params: [String: Any])? {
        guard shareUsage, answer.gap, !question.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return nil }
        return ("ask_docs_gap", ["topic": topicParam(answer.topic), "hash": answer.qhash ?? questionHash(question)])
    }
}
