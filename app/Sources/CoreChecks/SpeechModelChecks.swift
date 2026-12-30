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
    // fix round 2: an updated Mac with the model already here measures its speed once after the update (the refresh),
    // and the row stays OK, so a call never waits for it; a model not installed at all is still Setup's
    typealias A = ComponentRefresh.Action
    expect(ComponentRefresh.order.last == "whisper", "PB-263 r2: the refresh measures the speech model last")
    expect(ComponentRefresh.action("OK mlx-community/whisper-large-v3-turbo " + SpeechModel.measureMark) == A.update,
           "PB-263 r2: speed to measure runs install:whisper in the refresh")
    expect(ComponentRefresh.action("OK mlx-community/whisper-large-v3-turbo") == A.ok, "PB-263 r2: measured, nothing to do")
    expect(ComponentRefresh.action("MISSING not installed, about 1.6 GB") == A.skip, "PB-263 r2: never a first 1.6 GB download in the background")
    expect(SetupPlan.callBlocking.contains("whisper") && ("OK x " + SpeechModel.measureMark).hasPrefix("OK"), "PB-263 r2: the marked row is OK, no call is blocked")
    let t0 = Date(timeIntervalSince1970: 1_800_000_000)
    expect(ComponentRefresh.speechDue(afterCall: false, last: nil, now: t0), "PB-263 r2: never checked, due")
    expect(!ComponentRefresh.speechDue(afterCall: false, last: t0.addingTimeInterval(-3600), now: t0), "PB-263 r2: not every tick")
    expect(ComponentRefresh.speechDue(afterCall: true, last: t0.addingTimeInterval(-60), now: t0), "PB-263 r2: after a call it is checked again")
    expect(ComponentRefresh.speechDue(afterCall: false, last: t0.addingTimeInterval(-86_400), now: t0), "PB-263 r2: and once a day")
    expect(ComponentRefresh.yieldsToCall("whisper") && !ComponentRefresh.yieldsToCall("recorder") && !ComponentRefresh.yieldsToCall(nil),
           "PB-263 r2: only the speed measure yields to a call; a package install still holds it")
    expect(SpeechModel.summary(s) == "auto power=whisper-small-mlx battery=whisper-small-mlx", "PB-263 r2: the logs name the picked model")
    expect(SpeechModel.summary(back) == "whisper-large-v3-turbo (chosen)" && SpeechModel.summary(SpeechModel.State()) == "auto power=whisper-large-v3-turbo battery=whisper-large-v3-turbo",
           "PB-263 r2: a chosen model and an unmeasured Mac in the logs")
}

/// PB-271: the quantized turbo models are known but listed only once verified, Settings says why the model was picked
/// (from asr_model.json > why), and call_ended carries the call's RTF and queue peak as buckets.
func speechModelPB271() {
    let turbo = "mlx-community/whisper-large-v3-turbo", q4 = "mlx-community/whisper-large-v3-turbo-q4"
    expect(SpeechModel.models.map(\.repo) == [turbo, q4, "mlx-community/whisper-small-mlx"],
           "PB-271: the quantized turbo model follows the default (PB-342: q8 does not exist, it is not listed)")
    expect(SpeechModel.listed.map(\.repo) == SpeechModel.models.map(\.repo) && SpeechModel.listed.first?.repo == turbo,
           "PB-342: every measured model is listed in Settings")
    expect(SpeechModel.listed.allSatisfy(\.verified), "PB-271: only a verified model is listed in Settings")
    let file = """
    {"measured": {"\(turbo)": {"power": 1.39}}, "why": {"power": {"reason": "faster", "rtf": 0.72, "max_rtf": 0.6, "model": "\(q4)"},
     "battery": {"reason": "no_offer", "rtf": 0.72, "max_rtf": 0.4, "model": "\(turbo)"}}}
    """.data(using: .utf8)
    let s = SpeechModel.parse(file)
    expect(s.whyPower == SpeechModel.Why(reason: "faster", rtf: 0.72, maxRtf: 0.6, model: q4), "PB-271: the reason is read")
    let t = SpeechModel.whyText(s.whyPower)
    expect(t?.key == "cmp.speech.why.faster" && t?.values["rtf"] == "0.72" && t?.values["max"] == "0.6"
           && t?.values["name"] == "Large v3 Turbo q4", "PB-271: Settings says the RTF, the limit and the faster model")
    expect(SpeechModel.whyText(s.whyBattery)?.key == "cmp.speech.why.noOffer", "PB-271: nothing as accurate: it says so")
    expect(SpeechModel.whyText(SpeechModel.Why(reason: "not_measured", rtf: nil, maxRtf: 0.6, model: turbo)) == nil,
           "PB-271: nothing measured, no reason line")
    expect(SpeechModel.parse(nil).whyPower == nil, "PB-271: an old file has no reason")
    // PB-465: the server's bucket_rtf and bucket_queue (the app's own edges were dropped by the server)
    expect(SpeechModel.rtfBucket(0.2) == "0-0.5" && SpeechModel.rtfBucket(0.5) == "0.5-1" && SpeechModel.rtfBucket(1.0) == "1-2"
           && SpeechModel.rtfBucket(2.0) == "2+" && SpeechModel.rtfBucket(nil) == nil, "PB-465: asr_rtf buckets")
    expect(SpeechModel.queueBucket(0) == "0" && SpeechModel.queueBucket(5) == "2-5" && SpeechModel.queueBucket(20) == "6-20"
           && SpeechModel.queueBucket(21) == "21+" && SpeechModel.queueBucket(nil) == nil, "PB-465: queue_peak buckets")
    expect(UsageLog.line("call_ended", ["minutes": 30, "asr_rtf": "0.5-1", "queue_peak": "21+"]) != nil,
           "PB-271: the usage log takes asr_rtf and queue_peak")
    let types = Analytics.catalog.types
    for r in stride(from: 0.0, through: 5.0, by: 0.05) {
        expect((types["bucket_rtf"]?["values"] as? [String])?.contains(SpeechModel.rtfBucket(r) ?? "") == true, "PB-465: rtf \(r) is a catalog word")
    }
    for n in 0...200 {
        expect((types["bucket_queue"]?["values"] as? [String])?.contains(SpeechModel.queueBucket(n) ?? "") == true, "PB-465: queue \(n) is a catalog word")
    }
}
