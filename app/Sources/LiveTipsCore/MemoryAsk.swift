import Foundation

/// PB-436: the state of Call memory (Search my calls). The window is made once per app run, so every opening hands
/// its project here: Ask about this call names the call's project, the side bar and Command F name none and keep the
/// last one. A project change clears the question, the answer and the error, and an answer that comes back for the
/// project before is dropped (its token is old), so passages of one client never show under another.
public struct MemoryAsk {
    public private(set) var target = ""       // the folder of the project or workspace, "" = none chosen
    public var q = ""
    public private(set) var answer: [String: Any] = [:]
    public private(set) var error = ""
    public private(set) var busy = false
    private var token = 0

    public init() {}

    public var hasAnswer: Bool { !answer.isEmpty }

    static func norm(_ p: String) -> String {
        var s = p
        while s.count > 1 && s.hasSuffix("/") { s.removeLast() }
        return s
    }

    /// An opening. `project` nil: keep the last chosen project, or take `fallback` (the last call's) when none is
    /// chosen yet. A project not among `choices` chooses none: the person picks one, nothing searches another project.
    public mutating func open(project: String?, choices: [String], fallback: String? = nil) {
        guard let p = project else {
            if target.isEmpty, let f = fallback, !f.isEmpty { choose(f) }
            return
        }
        let want = Self.norm(p)
        choose(choices.first { !want.isEmpty && Self.norm($0) == want } ?? "")
    }

    /// The Project field or an opening: a different project clears what the one before showed.
    public mutating func choose(_ t: String) {
        guard t != target else { return }
        target = t; q = ""; answer = [:]; error = ""; busy = false
        token += 1
    }

    /// Starts a question; nil without a project or a question. The token goes back with the answer to `finish`.
    public mutating func begin() -> Int? {
        guard !target.isEmpty, !q.trimmingCharacters(in: .whitespaces).isEmpty else { return nil }
        token += 1
        busy = true; error = ""; answer = [:]
        return token
    }

    /// The answer of the question `tok`. False (and nothing changes) when the project or the question changed since.
    @discardableResult
    public mutating func finish(_ tok: Int, ok: Bool, result: [String: Any], error err: String = "") -> Bool {
        guard tok == token, busy else { return false }
        busy = false
        if ok { answer = result } else { error = err }
        return true
    }
}
