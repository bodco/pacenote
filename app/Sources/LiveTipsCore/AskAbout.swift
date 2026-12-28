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
        /// PB-193: what the engine judged. Unknown or missing on an old line: derived (see `parse`).
        public var verdict: Verdict = .unavailable
        public var type = ""
        /// PB-193: the answer as blocks. An older engine or a card (no `blocks`): built from what, how, where, limits.
        public var blocks: [Block] = []
        /// PB-193: what the docs do not say (a partial answer), one short phrase each.
        public var missing: [String] = []
        /// PB-193: "uk" or "en" (empty on a line without it: the caller falls back to the interface language, `linkLang`).
        public var docsLang = ""
        public var settingIDs: [String] = []
        public var docs: [DocLink] = []
        public var gap = false
        public var topic: String?
        public var qhash: String?          // the engine's hash of the question (16 hex), the same as in its local gaps file
        /// PB-430: the components (the engine and its built-in help) are not installed, so nothing could answer.
        public var componentsMissing = false
        /// PB-430 (part 2): no AI is signed in (the engine's reason no_ai): the window says so with Settings > AI, under
        /// the built-in card when one matched, instead of "not available right now".
        public var noAI = false

        public init() {}
        /// A card from the built-in help (no AI answered).
        public var isCard: Bool { source == "card" }
        /// Something to show: at least one block with text.
        public var hasText: Bool { !blocks.isEmpty }
        /// The support button: every state but a full answer and an off-topic line.
        public var showsSupport: Bool { verdict != .full && verdict != .offtopic }
        /// The blocks as plain text, for the history of the next question (not what+how+where+limits).
        public var plainText: String { blocks.map(\.plainText).joined(separator: "\n") }
    }

    /// PB-193 (spec 5.2): the engine's judgement of an answer. `unavailable` is set by the engine when no model read
    /// happened, and by the app for an engine that did not run, timed out, failed or printed nothing parsable.
    public enum Verdict: Equatable, Sendable { case full, partial, notCovered, offtopic, unavailable }

    /// PB-193: three block kinds, no markdown.
    public enum Block: Equatable, Sendable {
        case paragraph(String)
        case steps(title: String?, items: [String])
        case list(title: String?, items: [String])

        /// One block as plain text: a title line ending with a colon, steps numbered, list items with a hyphen.
        public var plainText: String {
            switch self {
            case .paragraph(let t): return t
            case .steps(let title, let items):
                return ((title.map { [$0 + ":"] } ?? []) + items.enumerated().map { "\($0.offset + 1). \($0.element)" }).joined(separator: "\n")
            case .list(let title, let items):
                return ((title.map { [$0 + ":"] } ?? []) + items.map { "- " + $0 }).joined(separator: "\n")
            }
        }
    }

    /// The engine one-shot is stopped at this many seconds (the engine keeps its own 110 second deadline, spec 9.3).
    public static let runnerTimeout: TimeInterval = 150

    /// The language of the docs page to link: the answer's own (`docs_lang`), else the interface language.
    public static func linkLang(answer: Answer, interface: String) -> String {
        answer.docsLang.isEmpty ? (interface == "uk" ? "uk" : "en") : answer.docsLang
    }

    /// The engine did not run or printed no JSON line: not answered, so the support button shows.
    public static let unavailable: Answer = {
        Answer()      // not answered and no gap: an engine that did not run says nothing about the docs
    }()

    /// PB-430: the components are not installed. The built-in help cards come with them, so the window says the shared
    /// components sentence with Install components, never "try again in a moment".
    public static let componentsMissing: Answer = {
        var a = Answer()
        a.componentsMissing = true
        return a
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
        func clean(_ v: Any?) -> String? {
            guard let t = (v as? String)?.trimmingCharacters(in: .whitespacesAndNewlines), !t.isEmpty else { return nil }
            return t
        }
        var a = Answer()
        a.answered = (o["answered"] as? Bool) ?? false
        a.source = (o["source"] as? String) == "ai" ? "ai" : "card"
        a.what = s("what"); a.how = s("how"); a.whereIs = s("where"); a.limits = s("limits")
        a.type = s("type")
        a.docsLang = (o["docs_lang"] as? String).map { $0 == "uk" ? "uk" : "en" } ?? ""
        a.missing = ((o["missing"] as? [Any]) ?? []).compactMap(clean)
        // blocks: an unknown kind and empty text are dropped; no blocks at all: built from the four parts
        a.blocks = ((o["blocks"] as? [Any]) ?? []).compactMap { b -> Block? in
            guard let m = b as? [String: Any], let kind = m["kind"] as? String else { return nil }
            let title = clean(m["title"])
            let items = ((m["items"] as? [Any]) ?? []).compactMap(clean)
            switch kind {
            case "p": return clean(m["text"]).map { .paragraph($0) }
            case "steps": return items.isEmpty ? nil : .steps(title: title, items: items)
            case "list": return items.isEmpty ? nil : .list(title: title, items: items)
            default: return nil
            }
        }
        if a.blocks.isEmpty { a.blocks = [a.what, a.how, a.whereIs, a.limits].compactMap(clean).map { .paragraph($0) } }
        a.settingIDs = ((o["setting_ids"] as? [Any]) ?? []).compactMap { $0 as? String }.filter { !$0.isEmpty }
        a.docs = ((o["docs"] as? [Any]) ?? []).compactMap { d -> DocLink? in
            guard let m = d as? [String: Any], let anchor = m["anchor"] as? String, !anchor.isEmpty else { return nil }
            return DocLink(anchor: anchor, title: (m["title"] as? String) ?? "")
        }
        a.gap = (o["gap"] as? Bool) ?? false
        if let t = o["topic"] as? String, !t.isEmpty { a.topic = t }
        if let h = o["qhash"] as? String, isHash(h) { a.qhash = h }
        a.noAI = (o["reason"] as? String) == NoAIGate.code
        // the verdict; none on an old line: derived from answered and gap
        switch o["verdict"] as? String {
        case "full"?: a.verdict = .full
        case "partial"?: a.verdict = .partial
        case "not_covered"?: a.verdict = .notCovered
        case "offtopic"?: a.verdict = .offtopic
        case nil: a.verdict = a.answered ? .full : (a.gap ? .notCovered : .unavailable)
        default: a.verdict = .unavailable          // an unknown value
        }
        // the verdict and the content agree: an answer with nothing to show is unavailable, never an empty card
        if (a.verdict == .full || a.verdict == .partial) && !a.hasText { a.verdict = .unavailable }
        a.answered = a.verdict == .full || a.verdict == .partial
        // no model judged the question (unavailable) or it is off-topic: never a docs gap
        if a.verdict == .unavailable || a.verdict == .offtopic { a.gap = false }
        return a
    }

    /// Runs the engine process and returns what it printed on a zero exit; nil when it cannot start, exits non-zero, or
    /// is still running after `timeout` seconds (then it is terminated, and killed after a short grace). A child that
    /// inherited the pipe and keeps it open cannot hold the caller: after the timeout the output is not waited for.
    public static func runEngine(_ p: Process, timeout: TimeInterval) -> Data? {
        let out = Pipe()
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        do { try p.run() } catch { return nil }
        let box = DataBox()
        let read = DispatchSemaphore(value: 0)
        DispatchQueue.global().async { box.set(out.fileHandleForReading.readDataToEndOfFile()); read.signal() }
        let exited = DispatchSemaphore(value: 0)
        DispatchQueue.global().async { p.waitUntilExit(); exited.signal() }
        if exited.wait(timeout: .now() + timeout) == .timedOut {
            if p.isRunning { p.terminate() }
            let pid = p.processIdentifier
            DispatchQueue.global().asyncAfter(deadline: .now() + 2) { if p.isRunning { kill(pid, SIGKILL) } }
            return nil
        }
        // the process is gone; its output is complete once the pipe closes (a leftover child may hold it a little longer)
        guard read.wait(timeout: .now() + 5) == .success, p.terminationStatus == 0 else { return nil }
        return box.get()
    }

    private final class DataBox: @unchecked Sendable {
        private let lock = NSLock()
        private var data = Data()
        func set(_ d: Data) { lock.lock(); data = d; lock.unlock() }
        func get() -> Data { lock.lock(); defer { lock.unlock() }; return data }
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
