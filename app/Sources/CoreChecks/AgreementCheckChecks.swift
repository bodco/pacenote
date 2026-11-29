import Foundation
import LiveTipsCore

/// PB-149 (owner 29.11): Settings > AI > Tips > Agreement check, off by default, sent to the tips engine per call.
func agreementCheckPB149() {
    let old = try? JSONDecoder().decode(AppConfig.self, from: Data("{\"uiLanguage\":\"uk\"}".utf8))
    expect(old?.agreementCheck == false && AppConfig().agreementCheck == false, "PB-149: a config without the key has the agreement check off")
    for on in [true, false] {
        var c = AppConfig(); c.agreementCheck = on
        let back = (try? JSONEncoder().encode(c)).flatMap { try? JSONDecoder().decode(AppConfig.self, from: $0) }
        expect(back?.agreementCheck == on, "PB-149: agreement check \(on) is saved and read back")
    }
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    let dir = repo.appendingPathComponent("app/Sources/LiveTips")
    let call = (try? String(contentsOf: dir.appendingPathComponent("CallEngine.swift"), encoding: .utf8)) ?? ""
    expect(call.contains("sc[\"agreement_check\"] = callAgreementCheck") && call.contains("callAgreementCheck = config.agreementCheck"), "PB-149: the call's sidecar config carries agreement_check")
    let view = (try? String(contentsOf: dir.appendingPathComponent("SettingsView.swift"), encoding: .utf8)) ?? ""
    expect(view.contains("$model.config.agreementCheck") && view.contains("set.agreementCheck.help"),
           "PB-149: Settings > AI > Tips has the Agreement check switch")
    expect(call.contains("c.agreementCheck ? [\"--agreements\"] : []"),
           "PB-153: the after-call notes record agreement terms only with the Agreement check on")
    expect(call.components(separatedBy: "+ Self.agreementArgs(config: c)").count == 4,
           "PB-153: all three after-call notes runs pass the Agreement check flag")
}
