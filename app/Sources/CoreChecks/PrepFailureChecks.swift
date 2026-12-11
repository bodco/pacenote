import Foundation
import LiveTipsCore

// PB-192: the preparation error names the real cause for the route used, and the spend ledger row carries it.
func prepFailurePB192() {
    // the API route with no key and no Claude Code: the key is the cause, never "Claude Code is not installed"
    expect(PrepFailure.setup(route: "api", hasKey: false, cliInstalled: false, signedIn: nil) == .noKey, "api, no key, no CLI")
    expect(PrepFailure.setup(route: "api", hasKey: false, cliInstalled: true, signedIn: true) == .noKey)
    expect(PrepFailure.setup(route: "api", hasKey: true, cliInstalled: false, signedIn: nil) == nil, "a key needs no Claude Code")
    // the Claude Code route
    expect(PrepFailure.setup(route: "code", hasKey: true, cliInstalled: false, signedIn: nil) == .noClaudeCode)
    expect(PrepFailure.setup(route: "code", hasKey: false, cliInstalled: true, signedIn: false) == .notSignedIn)
    expect(PrepFailure.setup(route: "code", hasKey: false, cliInstalled: true, signedIn: nil) == nil)
    expect(PrepFailure.setup(route: "openai", hasKey: false, cliInstalled: true, signedIn: true) == .noOpenAIKey)
    expect(PrepFailure.setup(route: "gemini", hasKey: false, cliInstalled: true, signedIn: true) == .noGeminiKey)
    expect(PrepFailure.setup(route: "codex", hasKey: true, cliInstalled: false, signedIn: nil) == .noCodex)
    expect(PrepFailure.setup(route: "local", hasKey: false, cliInstalled: false, signedIn: nil) == nil)
    // every cause has its own i18n key, and the one for a missing API key is not the Claude Code one
    expect(PrepFailure.i18nKey(.noKey) == "prep.err.noKey")
    expect(PrepFailure.i18nKey(.noClaudeCode) == "prep.err.noClaude")
    let keys = PrepFailure.Cause.allCases.map(PrepFailure.i18nKey)
    expect(Set(keys).count == keys.count, "one i18n key per cause")
    // at run time, from the error text
    expect(PrepFailure.runtime(route: "api", text: "HTTP 401 invalid x-api-key") == .badKey)
    expect(PrepFailure.runtime(route: "api", text: "Your credit balance is too low") == .quota)
    expect(PrepFailure.runtime(route: "api", text: "rate limit reached, 429") == .quota)
    expect(PrepFailure.runtime(route: "code", text: "Claude usage limit reached") == .quota)
    expect(PrepFailure.runtime(route: "api", text: "The Internet connection appears to be offline") == .network)
    expect(PrepFailure.runtime(route: "code", text: "request timed out") == .network)
    expect(PrepFailure.runtime(route: "code", text: "Please run /login") == .notSignedIn)
    expect(PrepFailure.runtime(route: "api", text: "Please run /login") == .badKey, "the API route never says Claude Code is not signed in")
    expect(PrepFailure.runtime(route: "api", text: "something odd") == .other)
    expect(PrepFailure.runtime(route: "code", text: "the brief covers the network plan and a quota for the team") == .other, "log prose is not a cause")
    // wiring: the hint asks about the route the runners use, and the ledger writers pass the reason
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: app.appendingPathComponent(f), encoding: .utf8)) ?? "" }
    expect(src("Sources/LiveTips/MeetingSheetService.swift").contains("AIRoute.effective(SettingsWindow.model.config).ai.prep"), "PB-192: preferred = the route in use")
    expect(src("Sources/LiveTips/SheetRunner.swift").contains("reason: PrepFailure.runtime"), "PB-192: the sheet ledger rows carry the reason")
    expect(src("Sources/LiveTips/PrepRunner.swift").contains("reason: failCause"), "PB-192: the prep ledger row carries the reason")
    // the ledger row: error true plus the reason code, never the error text
    expect(PrepFailure.ledgerReason(ok: false, cause: .noKey) == "no_key")
    expect(PrepFailure.ledgerReason(ok: true, cause: .noKey) == nil)
    expect(PrepFailure.ledgerReason(ok: false, cause: nil) == "other")
    var row: [String: Any] = ["error": true]
    PrepFailure.addReason(to: &row, ok: false, cause: .network)
    expect(row["reason"] as? String == "network" && row["error"] as? Bool == true)
    var okRow: [String: Any] = ["error": false]
    PrepFailure.addReason(to: &okRow, ok: true, cause: nil)
    expect(okRow["reason"] == nil)
}
