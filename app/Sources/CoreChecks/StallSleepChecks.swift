import Darwin
import Foundation
import LiveTipsCore

/// PB-470 (owner's Mac, 28.12 to 30.12): stall lines stamped on the second the Mac entered sleep or left a dark wake
/// ("stall: main thread busy 3234 ms" at 21:01:24, the Sleep of 21:01:24 after the DarkWake of 21:01:17). A wait that
/// crossed a sleep, or began just after one, is the Mac asleep, not the main thread busy: the watch leaves it out and
/// writes one "crossed sleep" line instead. The stall line also says the main thread's own CPU in the wait, so a report
/// tells work on the main thread from a main thread that was not run.
func stallSleepPB470() {
    // 1. the shapes of the owner's three lines: a probe posted before the Sleep that ran after the DarkWake (the uptime
    //    clock moved 3.2 s, the continuous clock 413 s), and one posted 2 s after a wake
    expect(StallMeter.asleep(postedUp: 1000, ranUp: 1003.234, postedCont: 5000, ranCont: 5413, lastWake: nil) > 400,
           "PB-470: a wait that crossed a sleep reports the time asleep")
    expect(StallMeter.stall(posted: 1000, ran: 1003.234, postedCont: 5000, ranCont: 5413, lastWake: nil) == nil,
           "PB-470: a wait that crossed a sleep is no stall")
    expect(StallMeter.stall(posted: 1000, ran: 1001.281, postedCont: 5002, ranCont: 5003.281, lastWake: 5000) == nil,
           "PB-470: a wait that began 2 s after a wake (a dark wake) is no stall")
    // 2. an awake Mac: the same numbers as before, a stall is a stall
    expect(StallMeter.stall(posted: 1000, ran: 1013.718, postedCont: 5000, ranCont: 5013.718, lastWake: nil) == 13718,
           "PB-470: a 13.7 s wait while awake is a 13.7 s stall")
    expect(StallMeter.stall(posted: 1000, ran: 1001.3, postedCont: 9000, ranCont: 9001.3, lastWake: 5000) == 1300,
           "PB-470: a wait long after the last wake is a stall")
    expect(StallMeter.stall(posted: 1000, ran: 1000.2, postedCont: 5000, ranCont: 5000.2, lastWake: nil) == nil,
           "PB-470: within 250 ms is still no stall")
    // 3. the wake mark: the continuous clock pulling ahead of the uptime clock between two ticks is a wake
    let mark = WakeMark()
    mark.observe(up: 10, cont: 20)
    mark.observe(up: 10.1, cont: 20.1)
    expect(mark.last == nil, "PB-470: no wake while both clocks move together")
    mark.observe(up: 10.2, cont: 420.2)
    expect(mark.last == 420.2, "PB-470: a jump of the continuous clock marks the wake at its time")
    // 4. the lines
    expect(StallMeter.sleptLine(waitMs: 41000, asleepS: 40) == "watch: a wait of 41000 ms crossed sleep (40 s asleep), not a stall",
           "PB-470: the crossed sleep line")
    expect(StallMeter.line(ms: 1300, screen: "home", action: "tick.index 1200 ms", cpuMs: 1250)
           == "stall: main thread busy 1300 ms (screen home, last action tick.index 1200 ms, main cpu 1250 ms)",
           "PB-470: the stall line ends with the main thread's CPU in the wait")
    expect(StallMeter.line(ms: 1300, screen: "home", action: nil, cpuMs: 20) == "stall: main thread busy 1300 ms (screen home, main cpu 20 ms)",
           "PB-470: the CPU without an action")
    expect(StallMeter.line(ms: 1300, screen: "home", action: nil, cpuMs: nil) == StallMeter.line(ms: 1300, screen: "home"),
           "PB-470: no CPU reading, the old line")
    // 5. the watch uses them, and the stack is deep enough to reach Pacenote's own frame (30.12: 15 frames, all ICU)
    expect(MainStack.frames >= 40, "PB-470: the stack of a 30 s run has room for the caller of a library")
    let dirApp = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    let watch = (try? String(contentsOf: dirApp.appendingPathComponent("Responsiveness.swift"), encoding: .utf8)) ?? ""
    expect(watch.contains("StallMeter.stall(posted: posted, ran: ran, postedCont: postedCont, ranCont: ranCont, lastWake: wake.last)")
           && watch.contains("StallMeter.sleptLine(") && watch.contains("wake.observe(") && watch.contains("cpuMs: cpu"),
           "PB-470: the watch leaves sleep out and writes the main thread's CPU")
}
