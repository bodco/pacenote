import Foundation
import LiveTipsCore

/// PB-263: Settings > Components shows the speech model the recorder measured and picked (asr_model.json) and writes the
/// person's choice without losing the measures; a model that is not on this Mac is never the one in use.
func speechModelPB263() {
    let turbo = "mlx-community/whisper-large-v3-turbo", small = "mlx-community/whisper-small-mlx"
    expect(SpeechModel.defaultRepo == turbo && SpeechModel.models.count >= 2, "PB-263: the default is Large v3 Turbo, a lighter one follows")
    let file = """
    {"measured": {"\(turbo)": {"battery": 0.93, "power": 1.4, "how": "call"}}, "pick": {"power": "\(small)", "battery": "\(small)"}}
    """.data(using: .utf8)
    let s = SpeechModel.parse(file)
    expect(s.choice == "auto" && s.battery[turbo] == 0.93 && s.pickBattery == small, "PB-263: the measures and the picks are read")
    expect(SpeechModel.speed(s, repo: turbo, onBattery: false) == 1.4, "PB-263: the speed of this power state is shown")
    let both: (String) -> Bool = { _ in true }, onlyTurbo: (String) -> Bool = { $0 == turbo }
    let auto = SpeechModel.inUse(s, onBattery: true, installed: both)
    expect(auto.repo == small && auto.missing == nil, "PB-263: auto uses the pick")
    let missing = SpeechModel.inUse(s, onBattery: true, installed: onlyTurbo)
    expect(missing.repo == turbo && missing.missing == small, "PB-263: a model not on this Mac is not used, it is named for Download")
    let written = SpeechModel.writing(choice: turbo, into: file)
    let back = SpeechModel.parse(written)
    expect(back.choice == turbo && back.battery[turbo] == 0.93, "PB-263: the person's choice is written and the measures stay")
    expect(SpeechModel.inUse(back, onBattery: true, installed: both).repo == turbo, "PB-263: the person's choice wins over the pick")
    expect(SpeechModel.parse(SpeechModel.writing(choice: "some/other", into: nil)).choice == "auto", "PB-263: an unknown model is never written")
    expect(SpeechModel.parse("{bad".data(using: .utf8)) == SpeechModel.State(), "PB-263: a broken file reads as automatic, nothing measured")
    expect(SpeechModel.onBattery(pmset: "Now drawing from 'Battery Power'") == true
           && SpeechModel.onBattery(pmset: "Now drawing from 'AC Power'") == false, "PB-263: the power source is read")
    let tree = ["/H/.cache/huggingface/hub/models--mlx-community--whisper-small-mlx/snapshots": ["abc"],
                "/H/.cache/huggingface/hub/models--mlx-community--whisper-small-mlx/snapshots/abc": ["weights.npz"]]
    expect(SpeechModel.installed(small, home: "/H", list: { tree[$0] ?? [] }), "PB-263: a snapshot with weights is installed")
    expect(!SpeechModel.installed(turbo, home: "/H", list: { tree[$0] ?? [] }), "PB-263: no snapshot, not installed")
}
