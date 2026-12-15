import Foundation
import LiveTipsCore

/// PB-268: the recorder writes how long the PM spoke in standby (`standby_me_s`); at 30 s the floating controls ask
/// "You are speaking, start recording?". Only in standby: a live call has nothing to ask.
func standbyPMSpeechPB268() {
    let fm = FileManager.default
    let dir = fm.temporaryDirectory.appendingPathComponent("pb268-" + UUID().uuidString, isDirectory: true)
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: dir) }
    let path = dir.appendingPathComponent("status.json").path
    func load(_ o: [String: Any]) -> EngineStatus {
        try? JSONSerialization.data(withJSONObject: o).write(to: URL(fileURLWithPath: path))
        return EngineStatus.load(path: path)
    }
    let quiet = load(["state": "standby", "standby_me_s": 12.5])
    expect(quiet.standbyMeS == 12.5 && !quiet.pmSpeakingInStandby, "PB-268: 12 s of the PM's speech does not ask yet")
    expect(load(["state": "standby", "standby_me_s": 31]).pmSpeakingInStandby, "PB-268: 30 s of the PM's speech in standby asks")
    expect(!load(["state": "recording", "standby_me_s": 31]).pmSpeakingInStandby, "PB-268: a live call never asks")
    expect(load(["state": "standby"]).standbyMeS == 0, "PB-268: an older recorder without the field reads 0")
}
