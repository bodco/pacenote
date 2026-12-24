import Foundation
import LiveTipsCore

/// PB-343: Settings never says "keeps up" for the PB-342 fallback (too_slow), and a speed over the bar gives a notice
/// with the light model of PB-342's rule; either answer is written as the choice, so the notice is remembered.
func slowSpeechNoticePB343() {
    let turbo = "mlx-community/whisper-large-v3-turbo", small = "mlx-community/whisper-small-mlx"
    func file(reason: String, rtf: Double, model: String, choice: String? = nil) -> Data {
        let c = choice.map { "\"choice\": \"\($0)\"," } ?? ""
        return """
        {\(c) "measured": {"\(turbo)": {"power": \(1 / rtf)}, "\(small)": {"power": 3.0}},
         "why": {"power": {"reason": "\(reason)", "rtf": \(rtf), "max_rtf": 0.6, "model": "\(model)"}}}
        """.data(using: .utf8)!
    }
    let tooSlow = SpeechModel.parse(file(reason: "too_slow", rtf: 1.23, model: small))
    expect(SpeechModel.whyText(tooSlow.whyPower)?.key == "cmp.speech.why.tooSlow", "PB-343: too_slow is not 'keeps up'")
    expect(SpeechModel.whyText(SpeechModel.Why(reason: "keeps_up", rtf: 0.3, maxRtf: 0.6, model: turbo))?.key == "cmp.speech.why.keepsUp",
           "PB-343: a Mac that keeps up still says so")

    let n = SpeechModel.slowNotice(tooSlow, onBattery: false)
    expect(n?.key == "cmp.speech.slow.body.using" && n?.light == small && n?.keep == turbo && n?.values["rtf"] == "1.23",
           "PB-343: too_slow: notice with the PB-342 pick as the light model")
    let behind = SpeechModel.slowNotice(SpeechModel.parse(file(reason: "no_offer", rtf: 1.4, model: turbo)), onBattery: false)
    expect(behind?.key == "cmp.speech.slow.body.behind" && behind?.light == small, "PB-343: over the bar and slower than speech")
    let over = SpeechModel.slowNotice(SpeechModel.parse(file(reason: "no_offer", rtf: 0.8, model: turbo)), onBattery: false)
    expect(over?.key == "cmp.speech.slow.body.over" && over?.light == small, "PB-343: over the bar, still faster than speech")

    expect(SpeechModel.slowNotice(SpeechModel.parse(file(reason: "keeps_up", rtf: 0.3, model: turbo)), onBattery: false) == nil,
           "PB-343: within the bar, no notice")
    expect(SpeechModel.slowNotice(SpeechModel.parse(file(reason: "faster", rtf: 0.7, model: small)), onBattery: false) == nil,
           "PB-343: an accurate faster model already used, no notice")
    expect(SpeechModel.slowNotice(SpeechModel.parse(nil), onBattery: false) == nil, "PB-343: nothing measured, no notice")
    expect(SpeechModel.slowNotice(tooSlow, onBattery: true) == nil, "PB-343: the battery state has its own reason")

    // the start banner: every call that starts shows it, a transcript-only one included; a blocked one does not
    for v in [CallReadiness.Verdict.ready, .transcriptOnly("no_ai"), .transcriptOnly("account_tool"), .transcriptOnly("tips_missing")] {
        expect(SpeechModel.bannerNotice(n, verdict: v) == n, "PB-343: the banner shows the notice before a call (\(v))")
    }
    expect(SpeechModel.bannerNotice(n, verdict: .blocked(["whisper"])) == nil, "PB-343: a blocked call shows only what blocks it")
    expect(SpeechModel.bannerNotice(nil, verdict: .transcriptOnly("no_ai")) == nil, "PB-343: no notice, nothing shown")

    // either button writes the choice and the notice is gone
    let raw = file(reason: "no_offer", rtf: 1.4, model: turbo)
    for repo in [small, turbo] {
        let after = SpeechModel.writing(choice: repo, into: raw)
        expect(SpeechModel.slowNotice(data: after, onBattery: false) == nil && SpeechModel.parse(after).choice == repo
               && SpeechModel.parse(after).whyPower?.reason == "no_offer", "PB-343: the answer \(repo) is remembered, the measures stay")
    }
}
