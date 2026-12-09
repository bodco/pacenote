import Foundation
import LiveTipsCore

/// PB-194: the tips window's messages and the Swift switch that receives them. Two `case "ask":` labels in
/// PrompterController.handleAction made Swift run the first one, so the End call button of the confirm strip was dropped.
/// The checks read both sources: no duplicate case label in the switch, and every post('<name>') of tips.js has a case.
func tipsActionNamesPB194() {
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    func read(_ rel: String) -> String { (try? String(contentsOf: repo.appendingPathComponent(rel), encoding: .utf8)) ?? "" }
    let swift = read("app/Sources/LiveTips/Prompter.swift"), js = read("app/Resources/tips/tips.js")
    expect(!swift.isEmpty && !js.isEmpty, "PB-194: Prompter.swift and tips.js are readable from the source tree")

    // handleAction: from its signature to the first closing brace at the method's indent
    var body = ""
    if let start = swift.range(of: "func handleAction(_ d: [String: Any]) {"),
       let end = swift[start.upperBound...].range(of: "\n    }\n") {
        body = String(swift[start.upperBound..<end.lowerBound])
    }
    expect(!body.isEmpty, "PB-194: found the handleAction switch")

    // the switch's own labels sit at 8 spaces: `case "a":` or `case "a", "b":`
    var labels: [String] = []
    let labelLine = try! NSRegularExpression(pattern: "^        case ((?:\"[^\"]*\"\\s*,\\s*)*\"[^\"]*\")\\s*:", options: [.anchorsMatchLines])
    let quoted = try! NSRegularExpression(pattern: "\"([^\"]*)\"")
    let ns = body as NSString
    for m in labelLine.matches(in: body, range: NSRange(location: 0, length: ns.length)) {
        let list = ns.substring(with: m.range(at: 1)) as NSString
        for q in quoted.matches(in: list as String, range: NSRange(location: 0, length: list.length)) {
            labels.append(list.substring(with: q.range(at: 1)))
        }
    }
    expect(labels.count > 20, "PB-194: read the case labels of handleAction (\(labels.count))")
    let dups = Set(labels.filter { l in labels.filter { $0 == l }.count > 1 }).sorted()
    expect(dups.isEmpty, "PB-194: handleAction has a duplicate case label (Swift runs only the first): \(dups)")

    // every message tips.js posts has a case. Only 'ready' is ignored on purpose (the default branch says so);
    // 'pref' and 'usage' fell into the default branch too, so window settings and the usage log were never saved
    let knownUnhandled: Set<String> = ["ready"]
    let post = try! NSRegularExpression(pattern: "\\bpost\\('([^']+)'")
    let jsNS = js as NSString
    var posted = Set<String>()
    for m in post.matches(in: js, range: NSRange(location: 0, length: jsNS.length)) { posted.insert(jsNS.substring(with: m.range(at: 1))) }
    expect(posted.contains("ask-answer") && posted.contains("thread"), "PB-194: read the post() names of tips.js (\(posted.count))")
    let orphans = posted.subtracting(labels).subtracting(knownUnhandled).sorted()
    expect(orphans.isEmpty, "PB-194: tips.js posts a message with no case in handleAction: \(orphans)")

    // the confirm strip's button has its own name and reaches AskCenter; the typed question keeps 'ask'
    expect(posted.contains("ask-answer") && !js.contains("post('ask',"), "PB-194: the strip answers with 'ask-answer', not 'ask'")
    if let r = body.range(of: "case \"ask-answer\":") {
        let rest = body[r.upperBound...]
        let code = rest[..<(rest.range(of: "\n        case \"")?.lowerBound ?? rest.endIndex)]
        expect(code.contains("AskCenter.shared.answer(id, b)"), "PB-194: 'ask-answer' calls AskCenter.answer")
    } else { expect(false, "PB-194: no case \"ask-answer\" in handleAction") }
    expect(labels.contains("ask") && body.contains("handle(\"ask\", t)"), "PB-194: the legacy typed question path stays (the page now types questions through 'thread')")
    expect(body.contains("case \"pref\", \"usage\":") && body.contains("handle(act, d)"), "PB-194: 'pref' and 'usage' reach the old handler")
}
