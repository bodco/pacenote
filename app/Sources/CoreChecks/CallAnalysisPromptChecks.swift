import Foundation
import LiveTipsCore

/// PB-15 A10 (spec docs/specs/PB-15-call-analysis-presets.md, 9, task A10): the call analysis prompt is byte for byte the
/// one the quality replay sends. The same table as pytest test_call_analysis_replay_pb15
/// (Fixtures/call_analysis_prompt_cases.json): criteria order with the Sales method first, the flag line, the `na` line
/// only with a stated condition, "evidence is" only when it differs from "good looks like", the call's language (most
/// lines, the alphabetically first on a tie, "en" when none says), the system text.
func callAnalysisPromptPB15() {
    typealias J = CallAnalysisJob
    let url = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("Fixtures/call_analysis_prompt_cases.json")
    guard let data = try? Data(contentsOf: url), let root = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
          let rulesText = root["rules"] as? String, let cases = root["cases"] as? [[String: Any]] else {
        expect(false, "PB-15 A10: prompt table not found"); return
    }
    let rules = CallAnalysisPresets.parse(rulesText)
    expect(cases.count >= 4, "PB-15 A10: the prompt table is read")
    for c in cases {
        let n = (c["name"] as? String) ?? "", e = (c["expect"] as? [String: Any]) ?? [:]
        guard let preset = rules.preset((c["preset"] as? String) ?? "") else { expect(false, "PB-15 A10 \(n): preset"); continue }
        let lines = ((c["lines"] as? [[String: Any]]) ?? []).map {
            J.Transcript.Line(t: ($0["t"] as? String) ?? "", text: ($0["text"] as? String) ?? "", me: ($0["me"] as? Bool) ?? false,
                              lang: ($0["lang"] as? String) ?? "")
        }
        let method = ((c["method"] as? [[String: Any]]) ?? []).map {
            J.MethodCriterion(key: ($0["key"] as? String) ?? "", name: ($0["name"] as? String) ?? "", explain: ($0["explain"] as? String) ?? "")
        }
        let tr = J.Transcript(lines: lines)
        expect(tr.lang == (e["lang"] as? String), "PB-15 A10 \(n): the call's language (\(tr.lang))")
        guard let items = J.items(preset, methodKey: (c["method_key"] as? String) ?? "", method: method, lang: tr.lang) else {
            expect(false, "PB-15 A10 \(n): items"); continue
        }
        expect(items.map(\.key) == ((e["keys"] as? [String]) ?? []), "PB-15 A10 \(n): criteria keys in order")
        let p = J.prompt(preset: preset, items: items, transcript: tr)
        expect(p.system == (e["system"] as? String), "PB-15 A10 \(n): the system text is the replay's")
        expect(p.user == (e["user"] as? String), "PB-15 A10 \(n): the user text is the replay's")
        expect(p.sent == (e["sent"] as? Int), "PB-15 A10 \(n): lines sent")
    }
}
