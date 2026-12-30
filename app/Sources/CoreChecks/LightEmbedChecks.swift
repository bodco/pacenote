import Foundation
import LiveTipsCore

/// PB-462: a Light call lets the built-in embedding engine go (LightEmbed); Full and an unknown mode keep today's hold.
/// The rule runs here; the wiring in CallEngine.swift and LocalAI.swift (LiveTips types CoreChecks cannot run) is
/// checked by its source text.
func lightEmbedPB462() {
    // 1. the rule: only this call's live status decides, and only an explicit mode
    let f = "/calls/x.md"
    expect(LightEmbed.light(loadMode: "light", state: "recording", file: f) == true
           && LightEmbed.light(loadMode: "light", state: "loading_model", file: f) == true
           && LightEmbed.light(loadMode: "light", state: "standby", file: f) == true, "PB-462: a live Light status releases")
    expect(LightEmbed.light(loadMode: "full", state: "recording", file: f) == false, "PB-462: a live Full status holds")
    expect(LightEmbed.light(loadMode: nil, state: "recording", file: f) == nil
           && LightEmbed.light(loadMode: "", state: "recording", file: f) == nil
           && LightEmbed.light(loadMode: "turbo", state: "recording", file: f) == nil,
           "PB-462: no load_mode (an old recorder, not written yet) or an unknown one changes nothing")
    expect(LightEmbed.light(loadMode: "light", state: "stopped", file: f) == nil
           && LightEmbed.light(loadMode: "light", state: "idle", file: f) == nil,
           "PB-462: a stopped status (the previous call's) changes nothing")
    expect(LightEmbed.light(loadMode: "light", state: "recording", file: nil) == nil
           && LightEmbed.light(loadMode: "light", state: "recording", file: "") == nil, "PB-462: a status without this call's file changes nothing")
    expect(LightEmbed.light(loadMode: "LIGHT", state: "recording", file: f) == true, "PB-462: the mode is read in any case")
    // what the app does: one change per known mode, nothing while it is not known
    expect(LightEmbed.changes(true, releasing: false) && LightEmbed.changes(false, releasing: true), "PB-462: a known new mode changes the hold")
    expect(!LightEmbed.changes(true, releasing: true) && !LightEmbed.changes(false, releasing: false)
           && !LightEmbed.changes(nil, releasing: false) && !LightEmbed.changes(nil, releasing: true),
           "PB-462: the same mode or an unknown one changes nothing (a Full call is as before)")
    expect(LightEmbed.releasePath == "/api/release?after=20" && LightEmbed.holdPath == "/api/hold" && LightEmbed.everyS == 60
           && LightEmbed.afterCallReleasePath == "/api/release?after=40",
           "PB-462: the engine's release and hold routes (embed_server PB-272)")

    // 2. status.json: load_mode is read; an old recorder has none
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent("pb462-\(getpid())")
    try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    let st = dir.appendingPathComponent("status.json")
    try? Data(#"{"state":"recording","file":"/calls/x.md","load_mode":"light","load_reason":"memory"}"#.utf8).write(to: st)
    expect(EngineStatus.load(path: st.path).loadMode == "light", "PB-462: status load_mode is read")
    try? Data(#"{"state":"recording","file":"/calls/x.md"}"#.utf8).write(to: st)
    expect(EngineStatus.load(path: st.path).loadMode == nil, "PB-462: a status without load_mode reads as not known")
    try? FileManager.default.removeItem(at: dir)

    // 3. the wiring (source text)
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func code(_ n: String) -> String { (try? String(contentsOf: src.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    let eng = code("CallEngine.swift")
    func body(_ s: String, _ start: String, _ end: String) -> String {
        guard let a = s.range(of: start), let b = s.range(of: end, range: a.upperBound..<s.endIndex) else { return "" }
        return String(s[a.lowerBound..<b.lowerBound])
    }
    let tick = body(eng, "func pollTick(", "func pollStartSteps(")
    expect(tick.contains("let embedDue = LightEmbed.changes(LightEmbed.light(loadMode: st.loadMode, state: st.state, file: st.file), releasing: p.embedLight)")
           && tick.contains("if firstReady || consentDue || restartDue || embedDue { pollStartSteps(st, p) }"),
           "PB-462: the poll calls its step when this call's mode is known and differs from the hold")
    let steps = body(eng, "func pollStartSteps(", "func pollEnded(")
    expect(steps.contains("p.embedLight = light; LocalAIService.shared.lightForCall(light)"),
           "PB-462: the step switches the engine's hold once per known mode")
    expect(eng.contains("var embedLight = false"), "PB-462: each call part starts holding, as before")
    expect(eng.contains("self.writeQuality(file: file, after: sc, facts: s.quality, light: p.embedLight)")
           && eng.contains("if light { _ = LocalAIService.get(release) }"),
           "PB-462: after a Light call the engine the quality check woke is released once the check ends")
    let lai = code("LocalAI.swift")
    let light = body(lai, "func lightForCall(", "/// Waits until the chosen engine answers")
    expect(light.contains("LightEmbed.releasePath") && light.contains("LightEmbed.holdPath") && light.contains("LightEmbed.everyS"),
           "PB-462: Light releases the engine every minute, Full holds it again")
    expect(!light.contains("ensure"), "PB-462: a release never wakes the engine")
    let hold = body(lai, "func holdForCall(", "private(set) var lightCall")
    expect(hold.contains("lightCall = false") && hold.contains("keepAlive?.invalidate()"),
           "PB-462: a Full call ends a Light call's releases")
    // PB-474: a Full call does not keep the engine up by itself and never restarts it (the recorder's hold gives it
    // the call's quiet time, the core's wake starts it at the next request)
    expect(!hold.contains("/api/keepalive") && !hold.contains("ensure") && !hold.contains("scheduledTimer"),
           "PB-474: no keepalive and no restart in a Full call")
}
