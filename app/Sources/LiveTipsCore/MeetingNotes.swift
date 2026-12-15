import Foundation

/// Pacenote 0.9.5.2 (rules/notes.yaml, schema 2): the readable "## Meeting notes" section at the top of
/// <stem>.notes.md. The model writes fixed English headings (### TL;DR, ### Decisions, ### Action items,
/// ### Open questions, ### Topics with "#### Title [HH:MM:SS]", ### Unclear); the text under them is in the call's
/// language. The same reading as livetips_m0.callnotes.parse_meeting.
public enum MeetingNotes {
    public struct Item: Equatable { public var t: String; public var text: String
        /// Theme pass stage 2: who made the decision ("Emily Clark", "" when nobody is named). Set by CallLists for
        /// decisions only; MeetingNotes.parse keeps the raw line ("**Emily Clark**: ...") in `text`.
        public var by: String = ""
        public init(t: String = "", text: String, by: String = "") { self.t = t; self.text = text; self.by = by }
        /// "10:06" of "10:06:29".
        public var hhmm: String { String(t.prefix(5)) }
    }
    public struct Topic: Equatable { public var title: String; public var t: String; public var outcome = ""; public var points: [Item] = [] }
    public struct Notes: Equatable {
        public var tldr = ""
        /// 0.26.1 (owner: "what happened on the call?"): "### Recap", numbered points told as to a colleague, and the
        /// closing line without a number.
        public var recap: [String] = []
        public var recapNote = ""
        /// PB-259 (PB-256): "### Client recap", an internal call's lines for the client, in English (as callnotes reads it)
        public var clientRecap: [String] = []
        public var decisions: [Item] = []
        public var actions: [Item] = []
        public var open: [Item] = []
        public var topics: [Topic] = []
        public var unclear: [Item] = []
        /// Ask threads B4: "### Questions during the call", the PM's questions with the thread's final answer (code-written)
        public var threads: [Item] = []
        public var risks: [Item] = []      // 0.12.2 (L1): "### Risks", written from notes schema 3 (L3)
        /// PB-55 G5: "### What changed", written only with the flag evidence_store on (this call against the project memory)
        public var changed: [Item] = []
        /// PB-132: the AI route that made the notes (madeVia), "" when they do not say
        public var madeVia = ""
        public init() {}
        public var isEmpty: Bool { tldr.isEmpty && decisions.isEmpty && actions.isEmpty && open.isEmpty && topics.isEmpty && risks.isEmpty }
    }

    public static let heading = "## Meeting notes"

    /// PB-132: the AI route that made the notes, from their coverage line ("Made 2026-11-26 10:20 by gemini-3.5-flash via
    /// gemini."; livetips_m0.callnotes.made_line); nil for notes written before PB-132 or by hand. The last match: the
    /// coverage line closes the notes, so a note line such as "Made the fix via code." never wins (fix round 1).
    public static func madeVia(_ text: String) -> String? {
        guard let rx = try? NSRegularExpression(pattern: #"Made \d{4}-\d{2}-\d{2} \d{2}:\d{2} by [^\n]* via (api|code|openai|codex|gemini|local)\."#),
              let m = rx.matches(in: text, range: NSRange(text.startIndex..., in: text)).last,
              let r = Range(m.range(at: 1), in: text) else { return nil }
        return String(text[r])
    }

    /// 0.17.0 (smoke 16.11, "No notes yet." with notes there): the one sentence a Home card shows. A summary section
    /// ("Summary", "Підсумок", "Коротко") first, as before; else the TL;DR of "## Meeting notes", which is what the app's
    /// own notes have. nil when neither has a sentence (or it only says there is nothing).
    public static func homeLine(_ text: String) -> String? {
        func first(_ l: String) -> String? {
            var s = l.replacingOccurrences(of: "^[-*\u{2022}]\\s*", with: "", options: .regularExpression).trimmingCharacters(in: .whitespaces)
            if let r = s.range(of: "(?<=[.!?])\\s", options: .regularExpression) { s = String(s[..<r.lowerBound]) }
            return s.isEmpty || isNothing(s) ? nil : s
        }
        var inSummary = false
        for raw in text.split(separator: "\n", omittingEmptySubsequences: false) {
            let l = raw.trimmingCharacters(in: .whitespaces)
            if l.hasPrefix("#") {
                let h = l.lowercased()
                inSummary = h.contains("summary") || h.contains("підсумок") || h.contains("коротко"); continue
            }
            guard inSummary, !l.isEmpty else { continue }
            if let x = first(l) { return x }
            break
        }
        return parse(text).flatMap { $0.tldr.isEmpty ? nil : first($0.tldr) }
    }

    /// 0.12.1: a line that only says there is nothing ("Немає.", "Жодних рішень не приймалося.", "None", "No decisions
    /// were made"). The notes model writes one under an empty heading; it is not a decision or a task, so the call page
    /// and the server sync both leave it out.
    public static func isNothing(_ s: String) -> Bool {
        var l = s.replacingOccurrences(of: "*", with: "").trimmingCharacters(in: .whitespaces).lowercased()
        while let c = l.last, ".!:;-–".contains(c) { l.removeLast() }
        l = l.trimmingCharacters(in: .whitespaces)
        guard !l.isEmpty else { return true }
        guard l.count <= 80 else { return false }
        let exact: Set<String> = ["немає", "нема", "нічого", "відсутні", "відсутнє", "-", "n/a", "na", "none", "nothing", "no", "нет"]
        if exact.contains(l) { return true }
        let prefixes = ["жодних ", "жодного ", "жодної ", "рішень не ", "задач не ", "завдань не ", "немає рішень", "немає задач",
                        "немає завдань", "no decisions", "no action items", "no tasks", "none were ", "nothing was "]
        return prefixes.contains { l.hasPrefix($0) }
    }

    /// The section's lines (without its heading), nil when the notes have none.
    public static func section(_ notes: String) -> [String]? {
        let lines = notes.components(separatedBy: "\n")
        guard let start = lines.firstIndex(where: { $0.trimmingCharacters(in: .whitespaces) == heading }) else { return nil }
        var out: [String] = []
        for l in lines[(start + 1)...] {
            if l.hasPrefix("## ") || l.hasPrefix("Coverage: ") { break }
            out.append(l)
        }
        return out
    }

    static func item(_ s: String) -> Item {
        guard let r = s.range(of: "^\\[([0-9]{1,2}:[0-9]{2}(:[0-9]{2})?)\\]\\s*", options: .regularExpression) else {
            return Item(text: s.trimmingCharacters(in: .whitespaces))
        }
        let t = s[r].trimmingCharacters(in: CharacterSet(charactersIn: "[] "))
        return Item(t: t, text: String(s[r.upperBound...]).trimmingCharacters(in: .whitespaces))
    }

    public static func parse(_ notes: String) -> Notes? {
        guard let lines = section(notes) else { return nil }
        var n = Notes()
        n.madeVia = madeVia(notes) ?? ""
        var cur = ""
        let keys = ["tl;dr": "tldr", "recap": "recap", "client recap": "clientRecap", "decisions": "decisions", "action items": "actions", "open questions": "open",
                    "topics": "topics", "unclear": "unclear", "risks": "risks", "ризики": "risks", "what changed": "changed",
                    "questions during the call": "threads", "питання під час дзвінка": "threads"]
        for raw in lines {
            let l = raw.trimmingCharacters(in: .whitespaces)
            if l.isEmpty { continue }
            if l.hasPrefix("### ") {
                var k = l.dropFirst(4).trimmingCharacters(in: .whitespaces).lowercased()
                if k.hasSuffix(":") { k = String(k.dropLast()) }
                cur = keys[k] ?? ""
                continue
            }
            if l.hasPrefix("#### "), cur == "topics" {
                var title = String(l.dropFirst(5)).trimmingCharacters(in: .whitespaces), t = ""
                if let r = title.range(of: "\\s*\\[([0-9]{1,2}:[0-9]{2}(:[0-9]{2})?)\\]\\s*$", options: .regularExpression) {
                    t = title[r].trimmingCharacters(in: CharacterSet(charactersIn: "[] "))
                    title = String(title[..<r.lowerBound])
                }
                n.topics.append(Topic(title: title, t: t))
                continue
            }
            let body = l.replacingOccurrences(of: "^[-*\u{2022}]\\s+", with: "", options: .regularExpression)
            let bullet = body != l
            switch cur {
            case "tldr": n.tldr = (n.tldr + " " + body).trimmingCharacters(in: .whitespaces)
            case "recap":
                if let r = body.range(of: "^[0-9]{1,2}[.)]\\s+", options: .regularExpression) {
                    n.recap.append(String(body[r.upperBound...]).trimmingCharacters(in: .whitespaces))
                } else if bullet { n.recap.append(body) }
                else { n.recapNote = (n.recapNote + " " + body).trimmingCharacters(in: .whitespaces) }
            case "topics":
                guard !n.topics.isEmpty else { continue }
                if !bullet, let r = body.range(of: "^(\\*\\*)?(Outcome|Підсумок|Результат)(\\*\\*)?:\\s*(\\*\\*)?\\s*", options: [.regularExpression, .caseInsensitive]) {
                    n.topics[n.topics.count - 1].outcome = String(body[r.upperBound...]).trimmingCharacters(in: .whitespaces)
                } else {
                    n.topics[n.topics.count - 1].points.append(item(body))
                }
            case "decisions": n.decisions.append(item(body))
            case "actions": n.actions.append(item(body))
            case "open": n.open.append(item(body))
            case "unclear": n.unclear.append(item(body))
            case "threads": n.threads.append(item(body))
            case "risks": n.risks.append(item(body))
            case "changed": n.changed.append(item(body))
            case "clientRecap": n.clientRecap.append(body)
            default: continue
            }
        }
        return n
    }

    /// The headings of the copied and exported text, in the interface language.
    public struct Labels {
        public var title, tldr, decisions, actions, open, topics, unclear: String
        public var risks = ""      // 0.12.2 (L3): "### Risks" is written only when this label is set
        public var recap = ""      // 0.26.1: the Recap is written only when this label is set
        public var threads = ""    // ask threads B4: "Questions during the call" is written only when this label is set
        public init(title: String, tldr: String, decisions: String, actions: String, open: String, topics: String, unclear: String) {
            self.title = title; self.tldr = tldr; self.decisions = decisions; self.actions = actions; self.open = open
            self.topics = topics; self.unclear = unclear
        }
        public func withRisks(_ r: String) -> Labels { var l = self; l.risks = r; return l }
        public func withRecap(_ r: String) -> Labels { var l = self; l.recap = r; return l }
        public func withThreads(_ r: String) -> Labels { var l = self; l.threads = r; return l }
    }

    /// Markdown for Copy and Export: "#" title (when given), "##" sections, "###" topics, "- " items with their time.
    public static func markdown(_ n: Notes, _ L: Labels, when: String = "", level: Int = 2) -> String {
        let h = String(repeating: "#", count: level) + " ", h3 = String(repeating: "#", count: level + 1) + " "
        func line(_ i: Item) -> String { "- " + (i.t.isEmpty ? "" : "[" + i.hhmm + "] ") + (i.by.isEmpty ? "" : i.by + ": ") + i.text }
        var md = L.title.isEmpty ? "" : String(repeating: "#", count: level - 1) + " " + L.title + "\n"
        if !when.isEmpty { md += "\n" + when + "\n" }
        if !n.tldr.isEmpty { md += "\n" + h + L.tldr + "\n\n" + n.tldr + "\n" }
        if !L.recap.isEmpty && !n.recap.isEmpty {
            md += "\n" + h + L.recap + "\n\n" + n.recap.enumerated().map { "\($0.offset + 1). " + $0.element }.joined(separator: "\n") + "\n"
            if !n.recapNote.isEmpty { md += "\n" + n.recapNote + "\n" }
        }
        for (title, items) in [(L.decisions, n.decisions), (L.actions, n.actions), (L.open, n.open), (L.threads, n.threads), (L.risks, n.risks)]
            where !items.isEmpty && !title.isEmpty {
            md += "\n" + h + title + "\n\n" + items.map(line).joined(separator: "\n") + "\n"
        }
        if !n.topics.isEmpty {
            md += "\n" + h + L.topics + "\n"
            for tp in n.topics {
                md += "\n" + h3 + tp.title + (tp.t.isEmpty ? "" : " [" + String(tp.t.prefix(5)) + "]") + "\n\n"
                if !tp.outcome.isEmpty { md += "*" + tp.outcome.replacingOccurrences(of: "*", with: "") + "*\n\n" }
                md += tp.points.map(line).joined(separator: "\n") + (tp.points.isEmpty ? "" : "\n")
            }
        }
        if !n.unclear.isEmpty { md += "\n" + h + L.unclear + "\n\n" + n.unclear.map { "- " + $0.text }.joined(separator: "\n") + "\n" }
        return md
    }
}
