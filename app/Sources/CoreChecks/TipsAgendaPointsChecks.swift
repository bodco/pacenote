import Foundation
import LiveTipsCore

/// PB-253-D: the tips window's agenda points and time budget. The logic is tested in app/WebTests/feed.test.js (node);
/// these checks read the sources so the pieces cannot be dropped: the engine's budget beats the calendar end in feed.js,
/// the brief checklist parse knows sub-lines, and the new texts exist in both languages.
func tipsAgendaPointsPB253D() {
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    func read(_ rel: String) -> String { (try? String(contentsOf: repo.appendingPathComponent(rel), encoding: .utf8)) ?? "" }
    let feed = read("app/Resources/tips/feed.js"), tips = read("app/Resources/tips/tips.js")
    expect(!feed.isEmpty && !tips.isEmpty, "PB-253-D: feed.js and tips.js are readable from the source tree")

    // the engine's minutes_left (situation record) is used first; the status value (calendar end) is the fallback
    expect(feed.contains("this.engineLeft") && feed.contains("minutesLeft: this.minutesLeft(s)"),
           "PB-253-D: the window takes minutes_left from the engine budget before the calendar end")
    expect(feed.contains("const BETTER_THAN_CALENDAR = { sheet: true, said: true }") && feed.contains("return cal;"),
           "PB-253-D: only a sheet plan or a said time beats the calendar end, which stays the fallback")
    // the checklist parse: an indented check line is a point; point markers (agenda:ID.k) are stripped
    expect(feed.contains("ind > base") && feed.contains("[a-zA-Z0-9_.-]{1,90}"),
           "PB-253-D: the brief checklist parse reads indented sub-lines as points and strips their markers")

    // EN and UK together: both blocks of tips.js hold the new texts
    func count(_ s: String) -> Int { tips.components(separatedBy: s).count - 1 }
    expect(count("agPoints: (k, n) =>") == 2 && count("agPointState: (c) =>") == 2,
           "PB-253-D: the points texts exist in English and Ukrainian")
    expect(tips.contains("`${k} of ${n}`") && tips.contains("`${k} з ${n}`"), "PB-253-D: k of n in both languages")
}
