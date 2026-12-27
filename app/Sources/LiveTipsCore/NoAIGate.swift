import Foundation

/// PB-430 (part 2): with the components installed and no AI signed in, Call memory and an answer in the tips window
/// showed the raw "Codex: not logged in with ChatGPT", the notes after End call said "could not be written" with a log
/// path, and Ask about Pacenote said "not available right now". The engine names this state with one code (`no_ai`,
/// livetips_m0.prepfail.no_ai); the app shows one shared sentence with a button to Settings > AI, the raw text stays in
/// the log. A real failure of a signed-in AI (a limit, credit, a rejected key, a timeout) keeps its own sentence.
public enum NoAIGate {
    /// The code a tool run answers with (`output["code"]`), the same as the engine's prepfail.NO_AI_CODE.
    public static let code = "no_ai"
    /// The shared sentence and the button (i18n keys, en and uk).
    public static let textKey = "ai.none"
    public static let buttonKey = "ai.none.open"
    /// The Settings tab the button opens.
    public static let settingsTab = "ai"

    static let accountRoutes: Set<String> = ["code", "codex"]
    /// The words of a signed-out account and of "no AI way", on any route (as prepfail.NO_AI_WORDS).
    public static let words = ["not logged in", "/login", "no ai way", "noroute"]

    /// livetips_m0.prepfail.no_ai: the error text of a failed request means no AI is signed in. Both run on
    /// spikes/m0/tests/fixtures/no_ai_cases_pb430.json.
    public static func matches(_ text: String, route: String = "") -> Bool {
        let e = text.lowercased()
        guard !e.isEmpty else { return false }
        let account = accountRoutes.contains(route)
        let reason = AICredit.outReason(account ? route : "codex", text)
        if let r = reason, r != "auth" { return false }
        return words.contains { e.contains($0) } || (account && reason == "auth")
    }

    /// The failed run of a tool, `{"ok": false, "error": <sentence>, "code": "no_ai", "readable": true}`: an app sentence,
    /// so the windows that read `ComponentsGate.failure` show it as it is.
    public static func output(sentence: String) -> [String: Any] {
        ["ok": false, "error": sentence, "code": code, ComponentsGate.readableKey: true]
    }
    public static func isNoAI(_ output: [String: Any]) -> Bool { (output["code"] as? String) == code }

    /// The engine's last JSON line of a log run: the text after the last `=== ` header (one run of the log; an earlier
    /// run's words never count), then its last line that starts with `{`. Nil when there is none.
    public static func lastResult(logTail: String) -> [String: Any]? {
        let run = logTail.components(separatedBy: "\n=== ").last ?? logTail
        guard let line = run.split(whereSeparator: \.isNewline).last(where: { $0.hasPrefix("{") }) else { return nil }
        return (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any]
    }

    /// The notes of a call failed because no AI is signed in (the engine's `code` on its last line of this run).
    public static func notesNoAI(logTail: String) -> Bool { lastResult(logTail: logTail).map(isNoAI) ?? false }
}
