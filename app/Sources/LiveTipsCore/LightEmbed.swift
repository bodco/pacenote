import Foundation

/// PB-462: a Light call (PB-354, the recorder's status `load_mode`) embeds no lines, so the app must not hold the
/// built-in embedding engine (bge-m3, up to 0.94 GB) for the whole call. The app starts the engine at the call start as
/// before (the mode is not known yet); once this call's status says Light it stops the keepalive and releases the
/// engine (GET /api/release?after=20: it quits 20 s after its last use), again every minute, so an engine
/// that something woke on demand (a Company context search, the core's launcher) is let go too. A release never wakes
/// a sleeping engine. Status Full brings the hold back; a status without load_mode (the mode not known yet, a recorder
/// from before PB-354) changes nothing, as before.
public enum LightEmbed {
    /// Seconds without use after which a released engine quits (its idle watch checks every 5 s). 20, not 5: a
    /// preparation in the call that embeds in several requests keeps it between them (the core wakes an engine at most
    /// once in 30 s, semantic.WAKE_EVERY_S), and an occasional tips meaning check alone still lets it go.
    public static let releaseAfterS = 20
    /// After a Light call the quality check wakes the engine; it is released after the check with the recorder's
    /// end-of-call limit (PB-272 embed_release_s).
    public static let afterCallReleasePath = "/api/release?after=40"
    /// How often a Light call releases the engine again.
    public static let everyS: TimeInterval = 60
    public static var releasePath: String { "/api/release?after=\(releaseAfterS)" }
    public static let holdPath = "/api/hold"
    /// The states only this call's running recorder writes (a stopped status may be the previous call's).
    public static let liveStates: Set<String> = ["loading_model", "recording", "standby"]

    /// true: this call is Light (release), false: Full (hold), nil: not known (change nothing).
    public static func light(loadMode: String?, state: String, file: String?) -> Bool? {
        guard liveStates.contains(state), let file, !file.isEmpty else { return nil }
        switch (loadMode ?? "").lowercased() {
        case "light": return true
        case "full": return false
        default: return nil
        }
    }

    /// Whether the app's hold must change: a known mode that differs from what the app does now.
    public static func changes(_ light: Bool?, releasing: Bool) -> Bool {
        guard let light else { return false }
        return light != releasing
    }
}
