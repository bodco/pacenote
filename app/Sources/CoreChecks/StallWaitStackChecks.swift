import Darwin
import Foundation
import LiveTipsCore

/// PB-472 (owner's Mac, 31.12, 0.36.4 build 5022): 40 stalls of 1 s or longer in 10 hours, all outside calls with no
/// window open, all "waiting" (main cpu 0 to 337 ms in waits of 1.0 to 18.5 s), and no stack: it was written only for a
/// run of 30 s. Now a wait of 1 s or longer writes the main thread's top frames once, rate limited, with the main
/// thread's state, the watch's own lateness, the page-ins and the load, so the next log tells the app's own wait (a
/// lock, a read, a child process) from a Mac that did not run it, and names the place. And the cause the code showed:
/// the components tick ran `ps` and waited for it on the main thread every 10 minutes.
func stallWaitStackPB472() {
    // 1. the gate: once per wait, from 1 s on
    var g = WaitStackGate()
    expect(!g.observe(now: 100.9, postedAt: 100), "PB-472: a wait under 1 s writes no stack")
    expect(g.observe(now: 101.0, postedAt: 100), "PB-472: a wait that reaches 1 s writes its stack")
    expect(!g.observe(now: 105, postedAt: 100) && !g.observe(now: 200, postedAt: 100), "PB-472: at most once per wait")
    expect(!g.observe(now: 300, postedAt: nil), "PB-472: no probe in flight, no stack")

    // 2. a burst (a 1.5 s wait every 2 s for 3 minutes) writes one stack a minute, not one per wait
    var burst = WaitStackGate(), stacks: [Double] = []
    var t = 1000.0
    while t < 1180 {
        var at = t
        while at < t + 1.5 { if burst.observe(now: at, postedAt: t) { stacks.append(at) }; at += 0.25 }     // exact steps
        t += 2
    }
    expect(stacks.count == 3 && zip(stacks, stacks.dropFirst()).allSatisfy { $1 - $0 >= WaitStackGate.minGap },
           "PB-472: a burst writes one stack per \(Int(WaitStackGate.minGap)) s, got \(stacks.count)")

    // 3. and at most `perHour` in any hour, however long the waits go on
    var day = WaitStackGate(), times: [Double] = []
    t = 0
    while t < 4 * 3600 { if day.observe(now: t + 1, postedAt: t) { times.append(t + 1) }; t += 30 }
    let worst = times.map { s in times.filter { $0 >= s && $0 < s + 3600 }.count }.max() ?? 0
    expect(worst <= WaitStackGate.perHour && times.count >= 3 * WaitStackGate.perHour,
           "PB-472: no more than \(WaitStackGate.perHour) stacks in an hour (worst \(worst), total \(times.count))")

    // 4. the line: fixed words, numbers and code names only (no path, no title, no name)
    let line = MainStack.waitLine(waitMs: 1003, state: "waiting", lateMs: 4, pageins: 0, load: 3.14, cores: 10,
                                  symbols: ["libsystem_kernel.dylib`read+8", "LiveTips`x+4"])
    expect(line == "stall: main thread waiting 1003 ms (state waiting, watch late 4 ms, pageins 0, load 3.1 of 10),"
           + " top frames: libsystem_kernel.dylib`read+8 < LiveTips`x+4", "PB-472: the wait stack line, got \(line)")
    expect(MainStack.waitLine(waitMs: 1000, state: "?", lateMs: 0, pageins: nil, load: 0, cores: 8, symbols: [])
           == "stall: main thread waiting 1000 ms (state ?, watch late 0 ms, pageins ?, load 0.0 of 8), top frames: none readable",
           "PB-472: unknown values and no frames")
    expect(!line.hasPrefix("stall: main thread busy") && !line.contains("stalled for"),
           "PB-472: the line is no stall line and no 30 s stack line (tools/stall_report.py counts each once)")

    // 5. the main thread's state: the kernel's run states by name; a thread blocked on a semaphore reads "waiting"
    expect(MainStack.runStateName(1) == "running" && MainStack.runStateName(3) == "waiting"
           && MainStack.runStateName(4) == "uninterruptible" && MainStack.runStateName(99) == "?", "PB-472: run state names")
    expect(MainStack.runState(thread: 0) == "?", "PB-472: no port, no state")
    final class Box: @unchecked Sendable { var port: mach_port_t = 0; let lock = NSLock(); let hold = DispatchSemaphore(value: 0) }
    let box = Box()
    let th = Thread {
        box.lock.lock(); box.port = pthread_mach_thread_np(pthread_self()); box.lock.unlock()
        box.hold.wait()
    }
    th.start()
    Thread.sleep(forTimeInterval: 0.3)
    box.lock.lock(); let port = box.port; box.lock.unlock()
    let state = MainStack.runState(thread: port)
    box.hold.signal()
    expect(state == "waiting", "PB-472: a thread waiting on a semaphore reads waiting, got \(state)")
    expect(PerfSampler.pageins() != nil, "PB-472: the process's page-ins are read")

    // 6. source guards: the watch writes it from its own queue while the main thread waits; the components tick no
    //    longer runs `ps` on the main thread
    let dirApp = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func src(_ n: String) -> String { (try? String(contentsOf: dirApp.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    let watch = src("Responsiveness.swift")
    expect(watch.contains("waitGate.observe(now: now, postedAt: awake ? postedAt : nil)") && watch.contains("let awake = inFlight && !StallMeter.crossesSleep(")
           && watch.contains("MainStack.waitLine(")
           && watch.contains("MainStack.runState(thread: mainPort)"), "PB-472: the watch writes the stack of a 1 s wait")
    if let r = watch.range(of: "MainStack.runState(thread: mainPort)"), let c = watch.range(of: "MainStack.capture(thread: mainPort)", range: r.upperBound..<watch.endIndex) {
        expect(c.lowerBound > r.upperBound, "PB-472: the state is read before the thread is suspended for its stack")
    } else { expect(false, "PB-472: the state is read before the thread is suspended for its stack") }
    let comp = src("ComponentRefresher.swift")
    expect(!comp.isEmpty && !comp.contains("var processLines") && comp.contains("psQueue.async { c.resume(returning: readProcessLines()) }")
           && comp.contains("let lines = await Self.processLines()"),
           "PB-472: the components tick reads the processes off the main thread")
    if let a = comp.range(of: "    func tick() {"), let b = comp.range(of: "\n    }\n", range: a.upperBound..<comp.endIndex) {
        let body = String(comp[a.upperBound..<b.lowerBound])
        expect(!body.contains("idle") && !body.contains("pythonJobs") && !body.contains("readProcessLines"),
               "PB-472: tick() itself starts no child process")
    } else { expect(false, "PB-472: tick() found") }
}
