import Foundation

/// PB-192: why a preparation cannot start or failed, for the route that was actually used. One closed set of causes:
/// the same code goes to the i18n line the person reads and to the spend ledger row (never the raw error text).
public enum PrepFailure {
    public enum Cause: String, CaseIterable {
        case noKey = "no_key"                // the Claude API key is missing
        case badKey = "bad_key"              // the API key was rejected
        case noOpenAIKey = "no_openai_key"
        case noGeminiKey = "no_gemini_key"
        case noClaudeCode = "no_claude_code"
        case noCodex = "no_codex"
        case notSignedIn = "not_signed_in"   // Claude Code is installed but signed out
        case quota
        case network
        case other
    }

    /// Before a run: what is missing on this route (nil = nothing missing). `hasKey` is the key of the route itself;
    /// `cliInstalled` is the tool of the route (Claude Code for code, the Codex CLI for codex). The API route
    /// never asks for Claude Code.
    public static func setup(route: String, hasKey: Bool, cliInstalled: Bool, signedIn: Bool?) -> Cause? {
        switch route {
        case "api": return hasKey ? nil : .noKey
        case "openai": return hasKey ? nil : .noOpenAIKey
        case "gemini": return hasKey ? nil : .noGeminiKey
        case "codex": return cliInstalled ? nil : .noCodex
        case "local": return nil
        default:
            if !cliInstalled { return .noClaudeCode }
            return signedIn == false ? .notSignedIn : nil
        }
    }

    /// After a run: the cause from the error text or the log tail of the route used.
    public static func runtime(route: String, text: String) -> Cause {
        let e = text.lowercased()
        // specific phrases only: the log tail can hold brief prose that says "network" or "quota"
        let net = ["timed out", "internet connection appears to be offline", "could not connect to the server", "network connection was lost",
                   "econnreset", "enotfound"]
        let quota = ["usage limit", "rate limit", "rate_limit", "http 429"]
        let auth = ["authenticate", "oauth", "/login", "invalid api key", "x-api-key", "authentication_error", "http 401", "http 403"]
        if AICredit.outReason(route, text) != nil && AICredit.outReason(route, text) != "auth" { return .quota }   // credit, quota, limit
        if quota.contains(where: { e.contains($0) }) { return .quota }
        if auth.contains(where: { e.contains($0) }) {
            let keyRoute = route == "api" || route == "openai" || route == "gemini"
            return keyRoute ? Cause.badKey : Cause.notSignedIn
        }
        if net.contains(where: { e.contains($0) }) { return .network }
        return .other
    }

    /// The Localizable key of the line the person reads.
    public static func i18nKey(_ c: Cause) -> String {
        switch c {
        case .noKey: return "prep.err.noKey"
        case .badKey: return "prep.err.badKey"
        case .noOpenAIKey: return "prep.err.noOpenAIKey"
        case .noGeminiKey: return "prep.err.noGeminiKey"
        case .noClaudeCode: return "prep.err.noClaude"
        case .noCodex: return "ai.codex.missing"
        case .notSignedIn: return "prep.err.notSigned"
        case .quota: return "prep.err.quota"
        case .network: return "prep.err.network"
        case .other: return "prep.err.other"
        }
    }

    /// The reason code of a spend ledger row: only a failed row has one, "other" when the cause is unknown.
    public static func ledgerReason(ok: Bool, cause: Cause?) -> String? {
        ok ? nil : (cause ?? .other).rawValue
    }

    public static func addReason(to row: inout [String: Any], ok: Bool, cause: Cause?) {
        if let r = ledgerReason(ok: ok, cause: cause) { row["reason"] = r }
    }
}
