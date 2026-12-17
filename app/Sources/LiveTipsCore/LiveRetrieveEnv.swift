import Foundation

// PB-280 (SX3 F2, spec 5.3): what the app hands the call's tips engine (`livetips_m0.live`) so that a question the prepared material does not
// cover can ask the server (`retrieve`, mode `live`, 800 ms, `engine` side in `sx3/live_retrieve.py`).
//
// The values go by environment to the tips engine child only (the NOTION_TOKEN way): never in `start.json` (the recorder
// ignores `*_url` keys there on purpose), never in a file, never in a log. NOTE: the integration spec (section 4) says no secret
// in the environment; the token here is short lived and stops at its expiry, a refreshable channel is a follow-up. Without all of them the engine builds no
// object and makes no request, so this is also the switch: flag off, M1, signed out, an unknown server project or an
// expired token all give an empty environment and the call runs on the local material as before.

public enum LiveRetrieveEnv {
    public static let base = "PACENOTE_LIVE_BASE", org = "PACENOTE_LIVE_ORG", project = "PACENOTE_LIVE_PROJECT"
    public static let token = "PACENOTE_LIVE_TOKEN", expires = "PACENOTE_LIVE_EXPIRES", log = "PACENOTE_LIVE_LOG"
    public static let all = [base, org, project, token, expires, log]

    /// The environment for one call; `[:]` when the live fallback does not apply.
    public static func make(project p: Project?, flagOn: Bool, base b: URL, orgID: String, serverProjectID: String?,
                            token t: String?, tokenExpires: Date?, logDir: String = "", now: Date = Date()) -> [String: String] {
        guard ServerPrep.applies(p, flagOn: flagOn, duringCall: false),
              let sid = serverProjectID.flatMap({ UUID(uuidString: $0)?.uuidString.lowercased() }),
              let org = UUID(uuidString: orgID)?.uuidString.lowercased(),
              let tok = t, !tok.isEmpty, let exp = tokenExpires, exp > now.addingTimeInterval(30),
              let scheme = b.scheme, let host = b.host, !host.isEmpty,
              scheme == "https" || (scheme == "http" && (host == "127.0.0.1" || host == "localhost")) else { return [:] }
        var out = [Self.base: b.absoluteString, Self.org: org, Self.project: sid, Self.token: tok,
                   Self.expires: String(Int(exp.timeIntervalSince1970))]
        if !logDir.isEmpty { out[Self.log] = logDir }        // where the engine writes its timing rows (no question text)
        return out
    }

    /// Takes the six variables out of an environment (a call that must not use the server).
    public static func scrub(_ env: [String: String]) -> [String: String] {
        var e = env
        for k in all { e.removeValue(forKey: k) }
        return e
    }
}
