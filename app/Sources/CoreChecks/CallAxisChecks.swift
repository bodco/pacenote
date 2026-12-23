import Foundation
import LiveTipsCore

/// The page of a past call: the notes, the conversation and the recording share one line of time.
func callAxisChecks() {
    typealias Part = CallAxis.Part
    func same(_ a: CallAxis, _ want: [Double?]) -> Bool { a.lines == want }
    func place(_ a: CallAxis, _ x: Double, _ part: Int, _ seconds: Double) -> Bool {
        guard let p = a.place(x) else { return false }
        return p.part == part && p.seconds == seconds
    }
    let said: [String] = ["10:00:05", "10:04:10", "10:12:02", "10:12:15"]
    let a = CallAxis(lines: said)
    expect(same(a, [0, 245, 717, 730]) && a.length == 0 && a.place(5) == nil, "Call axis: without a recording the first line is 0:00")
    expect(a.at("10:12:02") == 717, "Call axis: a time of the notes")
    expect(a.at("10:12") == 715 && a.at("later") == nil, "Call axis: a time without seconds, a word")
    expect(a.line(from: 717) == 2 && a.line(from: 715) == 2, "Call axis: a note opens the line at its time or the next one")
    expect(a.line(from: 9999) == 3, "Call axis: a note after the last line opens the last line")
    expect(a.line(during: 716) == 1 && a.line(during: 717) == 2, "Call axis: the line being said changes at its start")
    expect(a.line(during: 720) == 2 && a.line(during: 9999) == 3, "Call axis: the line being said")
    let crossed = CallAxis(lines: ["10:00:05", "10:00:09", "10:00:07"])
    expect(crossed.line(during: 10) == 1, "Call axis: lines of two sides out of order: the latest begun")

    let early = CallAxis(lines: said, parts: [(clock: 36000, seconds: 1930)])       // the recording began 5 s before the first words
    expect(same(early, [5, 250, 722, 735]) && early.parts == [Part(start: 0, length: 1930)], "Call axis: the recording starts first")
    expect(early.at("10:12:02") == 722, "Call axis: a note's time counts from the recording's start")
    let late = CallAxis(lines: said, parts: [(clock: 36065, seconds: 600), (clock: 36700, seconds: 100)])
    expect(late.parts == [Part(start: 60, length: 600), Part(start: 695, length: 100)], "Call axis: the recording started a minute into the call")
    expect(place(late, 0, 0, 0) && place(late, 70, 0, 10), "Call axis: places before and inside the first part")
    expect(place(late, 670, 1, 0) && place(late, 700, 1, 5), "Call axis: places between the parts and in the second")
    expect(late.length == 795 && late.place(795) == nil, "Call axis: after the end there is nothing to play")

    let night = CallAxis(lines: ["23:58:00", "00:03:00"], parts: [(clock: 86280, seconds: 900)])
    expect(same(night, [0, 300]) && night.at("00:01") == 180, "Call axis: a call over midnight")
    let moved = CallAxis(lines: said, parts: [(clock: 28800, seconds: 1930)])       // recorded in another time zone
    expect(moved.parts == [Part(start: 0, length: 1930)] && same(moved, [0, 245, 717, 730]), "Call axis: clocks that do not meet start together")
    expect(CallAxis(lines: []).line(from: 3) == nil && CallAxis(lines: ["x"]).line(from: 0) == nil, "Call axis: nothing to point to")
    expect(CallAxis.text(494) == "8:14" && CallAxis.text(3723) == "1:02:03", "Call axis: how a time reads")
    expect(CallAxis.text(-2) == "0:00", "Call axis: no time before the start")

    // the player of a past call is silent while a call is recorded
    var hold = RecordingPlayback.Hold()
    expect(hold.allows(callRunning: false) && !hold.allows(callRunning: true), "Past call player: plays only when no call runs")
    hold.starting()
    expect(!hold.allows(callRunning: false), "Past call player: silent from the start of a call, before the recorder runs")
    hold.settle(callRunning: true)
    expect(hold.on, "Past call player: silent through the call")
    hold.settle(callRunning: false)
    expect(hold.allows(callRunning: false), "Past call player: plays again after the call, or when it could not start")
    let sources = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let engine = (try? String(contentsOf: sources.appendingPathComponent("LiveTips/CallEngine.swift"), encoding: .utf8)) ?? ""
    let told = engine.range(of: "post(name: CallEngine.callStarting"), runs = engine.range(of: "recorder = p\n")
    expect(engine.components(separatedBy: "recorder = p\n").count == 2, "Past call player: a call's recorder starts in one place")
    expect(told != nil && runs != nil && told!.lowerBound < runs!.lowerBound, "Past call player: told before the recorder starts")

    let live: [[String: Any]] = [["kind": "situation", "risks": [["what": "The release slips", "t": "10:31:10"], ["what": "No owner"]]]]
    let lists = CallLists.resolve(situations: live, notes: nil)
    expect(lists.risks == ["The release slips", "No owner"] && lists.riskTimes == ["The release slips": "10:31:10"], "Call lists: a live risk keeps its time")
}
