import Foundation
import LiveTipsCore

/// PB-436: Call page > Ask about this call opens Call memory with the project of that call, every time. The window is
/// made once, so the project, the question, the answer and the error live in one state that every opening updates;
/// a project change clears them and an answer of the project before is dropped.
func memoryAskPB436() {
    typealias M = MemoryAsk
    let a = "/Users/Shared/Demo/work/Northwind Studio/Orbit SaaS Launch", b = "/Users/Shared/Demo/work/Northwind Studio/Northwind Sales"
    let choices = [a, b]

    // 1. Open from project A, then from project B (the window stays open): the target is B, A's texts are gone
    var s = M()
    s.open(project: a, choices: choices)
    expect(s.target == a, "PB-436: Ask about this call of project A opens project A")
    s.q = "What did we agree about the export?"
    let tokA = s.begin()
    expect(tokA != nil && s.busy, "PB-436: a question of A runs")
    s.open(project: b, choices: choices)
    expect(s.target == b, "PB-436: opened again from a call of project B, the target is B")
    expect(s.q.isEmpty && s.error.isEmpty && !s.hasAnswer && !s.busy, "PB-436: B shows no question, answer, error or spinner of A")

    // 2. A late answer of A is dropped, never shown under B
    expect(!s.finish(tokA!, ok: true, result: ["ok": true, "found": true, "answer": "A's answer"]), "PB-436: a late answer of A is dropped")
    expect(!s.hasAnswer && s.error.isEmpty && !s.busy, "PB-436: the dropped answer leaves B as it was")
    var e = M(); e.open(project: a, choices: choices); e.q = "x"
    let tokE = e.begin()!
    e.open(project: b, choices: choices)
    expect(!e.finish(tokE, ok: false, result: ["ok": false], error: "A failed") && e.error.isEmpty, "PB-436: a late error of A is dropped too")

    // 3. B's own answer lands; a running question of B is not ended by a late answer of A
    s.q = "Who owns the pricing page?"
    let tokB = s.begin()!
    expect(!s.finish(tokA!, ok: true, result: ["ok": true]) && s.busy, "PB-436: A's answer does not stop B's spinner")
    expect(s.finish(tokB, ok: true, result: ["ok": true, "found": true, "answer": "Emily"]) && s.hasAnswer && !s.busy
           && (s.answer["answer"] as? String) == "Emily", "PB-436: B's answer is shown")
    var f = M(); f.open(project: a, choices: choices); f.q = "x"
    let tokF = f.begin()!
    expect(f.finish(tokF, ok: false, result: ["ok": false], error: "boom") && f.error == "boom" && !f.hasAnswer, "PB-436: the error of the current question is shown")

    // 4. The Project field changes the project the same way
    var p = M(); p.open(project: a, choices: choices); p.q = "x"
    let tokP = p.begin()!
    p.choose(b)
    expect(p.target == b && p.q.isEmpty && !p.busy, "PB-436: a new project in the Project field clears the question")
    expect(!p.finish(tokP, ok: true, result: ["ok": true, "found": true]) && !p.hasAnswer, "PB-436: an answer from before the Project field changed is dropped")

    // 5. The same project again keeps its question and answer
    var k = M(); k.open(project: a, choices: choices); k.q = "x"
    let tokK = k.begin()!
    _ = k.finish(tokK, ok: true, result: ["ok": true, "found": true])
    k.open(project: a, choices: choices)
    expect(k.q == "x" && k.hasAnswer, "PB-436: the same project again keeps the question and the answer")
    k.choose(a)
    expect(k.q == "x" && k.hasAnswer, "PB-436: choosing the same project keeps them")

    // 6. Search without a project (side bar, Command F) keeps the last chosen project
    var n = M(); n.open(project: a, choices: choices); n.choose(b); n.q = "y"
    n.open(project: nil, choices: choices)
    expect(n.target == b && n.q == "y", "PB-436: search without a project keeps the last chosen project and its question")
    var first = M()
    first.open(project: nil, choices: choices, fallback: a)
    expect(first.target == a, "PB-436: the first search without a project takes the project of the last call")
    n.open(project: nil, choices: choices, fallback: a)
    expect(n.target == b, "PB-436: the last call's project never replaces a project chosen before")

    // 7. A call whose folder is not among the choices: no project is chosen, the person picks one
    var u = M(); u.open(project: a, choices: choices); u.q = "x"
    u.open(project: "/Users/Shared/Demo/work/Other Client", choices: choices)
    expect(u.target.isEmpty && u.q.isEmpty, "PB-436: a call of a project not among the choices does not search another project")
    expect(u.begin() == nil, "PB-436: nothing is asked without a project")
    var w = M(); w.open(project: b + "/", choices: choices)
    expect(w.target == b, "PB-436: a trailing slash still finds the project")
    var z = M(); z.open(project: "", choices: choices)
    expect(z.target.isEmpty, "PB-436: an empty project chooses none")

    // 8. Wiring: every opening hands the project to the one state of the window; the view reads only that state
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let src = (try? String(contentsOf: app.appendingPathComponent("Sources/LiveTips/Memory.swift"), encoding: .utf8)) ?? ""
    expect(!src.isEmpty, "PB-436: Memory.swift readable")
    let show = src.components(separatedBy: "static func show(project: String? = nil)").dropFirst().first?.components(separatedBy: "struct MemoryView").first ?? ""
    let made = show.components(separatedBy: "if window == nil").dropFirst().first?.components(separatedBy: "window = w").first ?? ""
    expect(show.contains("model.open(project: project") && !made.contains("model.open("), "PB-436: every Ask about this call passes its project, not only the first")
    expect(!src.contains("MemoryView(initial:") && !src.contains("var initial: String?"), "PB-436: the view has no project of its own that only the first opening sets")
    expect(src.contains("model.s.finish(tok"), "PB-436: the answer goes through the token check")
}
