import Darwin
import Foundation
import LiveTipsCore

/// PB-344 (research P-6): the hardware line of versions.txt, logs/perf.jsonl every 5 s in a call (roles, numbers, no
/// names), the call's energy line in app.log, and the main thread's top frames when a run of stalls lasts over 30 s.
func perfSamplerPB344() {
    // 1. hardware: the line and this Mac's real values
    var f = HardwareFacts.Facts()
    f.model = "Mac14,5"; f.chip = "Apple M2 Max"; f.memoryGB = 32; f.cores = 12; f.performanceCores = 8; f.efficiencyCores = 4
    expect(HardwareFacts.line(f) == "hardware: model=Mac14,5 chip=Apple M2 Max memory=32 GB cores=12 (8 performance, 4 efficiency) low_power_mode=off",
           "PB-344: the hardware line names model, chip, memory, cores and Low Power Mode")
    f.lowPowerMode = true; f.performanceCores = 0; f.efficiencyCores = 0
    expect(HardwareFacts.line(f).hasSuffix("cores=12 low_power_mode=on"), "PB-344: no core split when the Mac does not give one")
    let mac = HardwareFacts.read()
    expect(!mac.model.isEmpty && mac.memoryGB > 0 && mac.cores > 0, "PB-344: this Mac's model, memory and cores are read")

    // 2. roles: only a fixed name leaves, by path and arguments
    let py = "/Users/example/Library/Application Support/Pacenote/.venv/bin/python3"
    expect(PerfRole.classify(path: py, args: [py, "/x/src/transcriber.py", "--call", "Mike and Emily"]) == "recorder", "PB-344: recorder")
    expect(PerfRole.classify(path: py, args: [py, "-m", "livetips_m0.live"]) == "tips_engine", "PB-344: tips engine")
    expect(PerfRole.classify(path: py, args: [py, "-m", "livetips_m0.embed_server"]) == "embed_server", "PB-344: embed server")
    expect(PerfRole.classify(path: py, args: [py, "-m", "livetips_m0.evidence.backfill"]) == "evidence", "PB-344: evidence")
    expect(PerfRole.classify(path: py, args: [py, "-u", "-m", "livetips_m0.sx3.worker"]) == "sx3_worker", "PB-344: sx3 worker")
    expect(PerfRole.classify(path: py, args: [py, "/x/bin/lt", "index", "/Users/example/Projects"]) == "index", "PB-344: index")
    expect(PerfRole.classify(path: py, args: [py, "/x/src/translate.py"]) == "translate", "PB-344: translate")
    expect(PerfRole.classify(path: py, args: [py, "-m", "livetips_m0.sheet"]) == "other_core", "PB-344: other core modules")
    expect(PerfRole.classify(path: "/x/bin/audiocap", args: ["audiocap"]) == "audiocap"
           && PerfRole.classify(path: "/x/pnmedia", args: []) == "media", "PB-344: the native helpers by their file name")
    expect(PerfRole.classify(path: py, args: [py, "-m", "http.server"]) == nil && PerfRole.classify(path: "/bin/zsh", args: ["zsh"]) == nil,
           "PB-344: another program is no role")
    expect(PerfRole.isCandidate(path: py) && !PerfRole.isCandidate(path: "/Applications/Safari.app/Contents/MacOS/Safari"),
           "PB-344: only interpreters and helpers have their arguments read")

    // 3. one reading: roles with numbers, the app itself is there, nothing private, cheap
    let s = PerfSampler()
    expect(s.sample() == nil, "PB-344: the first reading is the baseline, no line")
    let t0 = Date()
    while Date().timeIntervalSince(t0) < 0.6 { _ = sqrt(Double.random(in: 1...2)) }       // the app burns a core meanwhile
    guard let line = s.sample(),
          let obj = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any],
          let roles = obj["roles"] as? [String: [String: Any]] else { expect(false, "PB-344: the second reading is one JSON line"); return }
    expect(!line.contains("\n"), "PB-344: one line")
    let app = roles["app"]
    expect((app?["n"] as? Int) == 1 && ((app?["cpu_pct"] as? Double) ?? 0) > 30 && ((app?["mem_mb"] as? Int) ?? 0) > 0,
           "PB-344: the app's CPU and memory are in the line (a busy loop reads over 30%)")
    expect(Set(roles.keys).isSubset(of: Set(PerfRole.names)), "PB-344: roles are fixed names only")
    for k in ["load1", "cores", "power", "thermal", "mem_pressure", "at", "sampler_ms", "low_power_mode"] { expect(obj[k] != nil, "PB-344: the line has \(k)") }
    expect(["nominal", "fair", "serious", "critical"].contains(obj["thermal"] as? String ?? "") && ["ac", "battery"].contains(obj["power"] as? String ?? ""),
           "PB-344: thermal state and power source are words")
    expect(!line.contains(NSHomeDirectory()) && !line.contains(ProcessInfo.processInfo.processName) && !line.contains("/" + NSUserName()),
           "PB-344: no process name, home folder or user in the line")
    var costs: [Int] = []
    let base = ProcessInfo.processInfo.systemUptime
    for i in 1...5 {
        if let l = s.sample(now: base + 5 * Double(i)), let o = (try? JSONSerialization.jsonObject(with: Data(l.utf8))) as? [String: Any],
           let ms = o["sampler_ms"] as? Int { costs.append(ms) }
    }
    // 0.5% of a core over 5 s is 25 ms; the reading's wall time is the upper bound of its CPU time
    expect(costs.count == 5 && costs.max()! < 25, "PB-344: a reading costs under 25 ms (0.5% of a core every 5 s), got \(costs)")

    // 4. the file: written every interval while started, stops at stop, rotates by size
    let dir = NSTemporaryDirectory() + "pb344-" + UUID().uuidString
    let file = dir + "/logs/" + PerfSampler.fileName
    let timed = PerfSampler(interval: 0.25)
    timed.start(file: { file })
    Thread.sleep(forTimeInterval: 1.6)
    timed.stop()
    Thread.sleep(forTimeInterval: 0.3)
    let lines = ((try? String(contentsOfFile: file, encoding: .utf8)) ?? "").split(separator: "\n")
    expect(lines.count >= 3 && lines.allSatisfy { (try? JSONSerialization.jsonObject(with: Data($0.utf8))) is [String: Any] },
           "PB-344: the file gets a JSON line every interval while a call runs, got \(lines.count)")
    Thread.sleep(forTimeInterval: 0.6)
    let after = ((try? String(contentsOfFile: file, encoding: .utf8)) ?? "").split(separator: "\n").count
    expect(after == lines.count, "PB-344: stop ends the lines")
    for _ in 0..<2 { LogFile.append(String(repeating: "x", count: 300), to: file, maxBytes: 200, keep: PerfSampler.keep) }
    expect(FileManager.default.fileExists(atPath: file + ".1") && PerfSampler.keep >= 2 && PerfSampler.maxBytes <= 2_000_000,
           "PB-344: perf.jsonl rotates by size")
    try? FileManager.default.removeItem(atPath: dir)
    expect(PerfSampler.interval == 5, "PB-344: every 5 s")

    // 5. the energy line at End call
    expect(PerfSampler.energyLine(CallEnergy.Result(onBattery: true, milliwatts: 450)) == "call: energy 450 mW average (app, recorder, tips engine), power battery",
           "PB-344: the energy line says the average and the power source")
    expect(PerfSampler.energyLine(CallEnergy.Result(onBattery: false, milliwatts: nil)).hasPrefix("call: energy not measured"),
           "PB-344: a call with no energy reading says so")

    // 6. a stall run over 30 s: once, then again only after a quiet gap
    var run = StallRun()
    var fired: [Double] = []
    var t = 100.0
    while t < 129.9 { if run.observe(now: t, stalled: Int(t * 10) % 7 != 0) { fired.append(t) }; t += 0.1 }       // 29.9 s of stalls with short breaks
    expect(fired.isEmpty, "PB-344: a run under 30 s logs nothing")
    while t < 140 { if run.observe(now: t, stalled: true) { fired.append(t) }; t += 0.1 }
    expect(fired.count == 1 && fired[0] >= 129.9 && fired[0] < 130.4, "PB-344: the frames are taken once when the run reaches 30 s, got \(fired)")
    t = 150
    while t < 185 { if run.observe(now: t, stalled: true) { fired.append(t) }; t += 0.1 }
    expect(fired.count == 2 && fired[1] >= 179.9 && fired[1] < 180.4, "PB-344: a new run after a quiet gap logs again, got \(fired)")
    var bursts = StallRun(), many = 0
    t = 0
    while t < 200 { if bursts.observe(now: t, stalled: t.truncatingRemainder(dividingBy: 8) < 1) { many += 1 }; t += 0.1 }
    expect(many == 0, "PB-344: stalls more than 5 s apart never make a run")

    // 7. the stack of a busy thread, taken from another thread
    #if arch(arm64)
    final class Box: @unchecked Sendable { var port: mach_port_t = 0; var stop = false; let lock = NSLock() }
    let box = Box()
    let th = Thread {
        box.lock.lock(); box.port = pthread_mach_thread_np(pthread_self()); box.lock.unlock()
        while true { box.lock.lock(); let done = box.stop; box.lock.unlock(); if done { break }; _ = sqrt(Double.random(in: 1...2)) }
    }
    th.start()
    Thread.sleep(forTimeInterval: 0.3)
    box.lock.lock(); let port = box.port; box.lock.unlock()
    let addrs = MainStack.capture(thread: port)
    let syms = MainStack.symbols(addrs)
    box.lock.lock(); box.stop = true; box.lock.unlock()
    expect(!addrs.isEmpty && addrs.count <= MainStack.frames && syms.count == addrs.count, "PB-344: a busy thread's top frames are read (\(addrs.count))")
    expect(syms.allSatisfy { !$0.contains("/") }, "PB-344: frames are image and symbol, never a path")
    expect(MainStack.capture(thread: pthread_mach_thread_np(pthread_self())).isEmpty, "PB-344: a thread never stops itself")
    expect(MainStack.capture(thread: 0).isEmpty, "PB-344: no port (watch started off the main thread) reads nothing")
    #endif
    expect(MainStack.line(runSeconds: 30, symbols: ["LiveTips`a+4", "libsystem`b+8"]) == "stall: main thread stalled for 30 s, top frames: LiveTips`a+4 < libsystem`b+8",
           "PB-344: the stack line")

    // 8. source guards: the call starts and stops it, the export has the hardware line, the watch takes the stack
    let dirApp = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func src(_ n: String) -> String { (try? String(contentsOf: dirApp.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    let engine = src("CallEngine.swift")
    expect(engine.contains("PerfSampler.shared.start(file:") && engine.contains("PerfSampler.shared.stop()")
           && engine.contains("AppLog.app(PerfSampler.energyLine(power))"), "PB-344: the call starts and stops the sampler and logs its energy")
    let diag = src("Diagnostics.swift")
    expect(diag.contains("HardwareFacts.line(HardwareFacts.read())") && diag.contains("jsonl)"), "PB-344: versions.txt has the hardware, rotated perf.jsonl goes in the zip")
    let watch = src("Responsiveness.swift")
    expect(watch.contains("MainStack.capture(thread: mainPort)") && watch.contains("run.observe(")
           && watch.contains("Thread.isMainThread ? pthread_mach_thread_np(pthread_self()) : 0"),
           "PB-344: the main-thread watch takes the main thread's port on the main thread and the stack of a long run")
    let core = (try? String(contentsOf: dirApp.deletingLastPathComponent().appendingPathComponent("LiveTipsCore/PerfSampler.swift"), encoding: .utf8)) ?? ""
    expect(!core.isEmpty && !(watch + core).contains("pthread_main_thread_np"), "PB-344: no pthread_main_thread_np (Swift does not import it)")
}
