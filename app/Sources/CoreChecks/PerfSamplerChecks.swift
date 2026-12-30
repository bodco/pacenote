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
    expect(Set(roles.keys).isSubset(of: Set(PerfRole.names + [PerfRole.helpers])), "PB-344: roles are fixed names only")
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
    expect(engine.contains("PerfSampler.shared.start(file:") && engine.contains("PerfSampler.shared.stop(summary: perfEnd)")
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

/// 0.36.2, the second wave of PB-344: what the first exports with perf.jsonl still could not say. The sampler lives as
/// long as the app (a busy minute outside a call is a line), each line has the rest of the Mac, the GPU, the main
/// thread and per role disk, wakeups and energy, and every call leaves one line in logs/perf-calls.jsonl.
func perfSamplerWave2() {
    // 1. one reading with the main thread known: the new numbers are there, the main thread is the busy one
    let s = PerfSampler(mainThread: pthread_mach_thread_np(pthread_self()))
    expect(s.read() == nil, "perf wave 2: the first reading is the baseline")
    let ticks0 = PerfSampler.cpuTicks()
    let t0 = Date()
    // macOS refreshes the host's tick counter about once a second: the loop is busy until the counter has moved (3 s at most)
    while Date().timeIntervalSince(t0) < 0.7 || (PerfSampler.cpuTicks()?.all == ticks0?.all && Date().timeIntervalSince(t0) < 3) {
        for _ in 0..<20_000 { _ = sqrt(Double.random(in: 1...2)) }
    }
    guard let r = s.read(), let obj = (try? JSONSerialization.jsonObject(with: Data(r.line().utf8))) as? [String: Any],
          let roles = obj["roles"] as? [String: [String: Any]], let app = roles["app"] else {
        expect(false, "perf wave 2: the second reading is a line with the app in it"); return
    }
    expect(PerfSampler.phases.contains(obj["phase"] as? String ?? ""), "perf wave 2: the line names its phase")
    expect((r.mainCpuPct ?? 0) > 30 && (app["main_cpu_pct"] as? Double) == r.mainCpuPct,
           "perf wave 2: the main thread's own CPU is in the app's role (a busy loop on it reads over 30%), got \(String(describing: r.mainCpuPct))")
    expect((r.sysCpuPct ?? 0) >= 30 && r.otherCpuPct != nil && (r.otherCpuPct ?? -1) >= 0 && obj["sys_cpu_pct"] != nil && obj["other_cpu_pct"] != nil,
           "perf wave 2: the whole Mac's CPU and the part that is not Pacenote, got \(String(describing: r.sysCpuPct)) and \(String(describing: r.otherCpuPct)), ticks \(String(describing: ticks0)) then \(String(describing: PerfSampler.cpuTicks()))")
    expect(app["disk_mb"] != nil && app["wakeups_s"] != nil, "perf wave 2: disk traffic and wakeups per role")
    #if arch(arm64)
    expect(r.gpuPct != nil && (0...100).contains(r.gpuPct ?? -1) && obj["gpu_pct"] != nil, "perf wave 2: the GPU's percent is read on Apple Silicon, got \(String(describing: r.gpuPct))")
    expect(app["mw"] != nil, "perf wave 2: energy per role where the Mac counts it")
    #endif
    expect(r.samplerMs < 25, "perf wave 2: a reading with the new numbers still costs under 25 ms, got \(r.samplerMs)")
    let text = r.line()
    expect(!text.contains(NSHomeDirectory()) && !text.contains(ProcessInfo.processInfo.processName) && !text.contains("/" + NSUserName()),
           "perf wave 2: still no process name, home folder or user in the line")

    // 2. outside a call: a quiet minute is no line, a busy one is, one an hour is the baseline
    expect(!PerfSampler.idleWrites(cpu: 3, sinceLast: 120) && PerfSampler.idleWrites(cpu: 15, sinceLast: 60)
           && PerfSampler.idleWrites(cpu: 0, sinceLast: 3600), "perf wave 2: outside a call only a busy minute or the hourly beat is written")
    expect(PerfSampler.idleInterval == 60 && PerfSampler.afterCall == 300 && PerfSampler.interval == 5,
           "perf wave 2: a minute outside a call, 5 s in it and for 5 minutes after it")

    // 3. the call's total: averages over the whole call, peaks, the worst state, what was on
    func reading(_ cpu: [String: Double], other: Double, gpu: Int, thermal: String, battery: Bool) -> PerfReading {
        var x = PerfReading()
        for (k, v) in cpu { var role = PerfReading.Role(); role.n = 1; role.cpuPct = v; role.memMB = Int(v) * 10; role.diskMB = 1.5; role.mw = v * 10; x.roles[k] = role }
        x.sysCpuPct = other + x.pacenoteCpu; x.otherCpuPct = other; x.gpuPct = gpu; x.mainCpuPct = cpu["app"]
        x.thermal = thermal; x.memPressure = "normal"; x.swapMB = gpu; x.onBattery = battery
        return x
    }
    let feat = PerfCallTotal.encode(["type": "sales", "recording": true, "title": "Call with Mike and Emily", "path": "/Users/example/x", "queue": 3])
    expect(feat == #"{"queue":3,"recording":true,"type":"sales"}"#, "perf wave 2: only a yes or no, a number or a code word gets into the call's facts, got \(feat)")
    var total = PerfCallTotal(features: feat, began: 1000)
    expect(total.line(at: Date(), now: 1002) == nil, "perf wave 2: a call with no reading leaves no line")
    total.add(reading(["app": 10, "recorder": 100], other: 200, gpu: 40, thermal: "nominal", battery: false))
    total.add(reading(["app": 30, "recorder": 140, "evidence": 60], other: 400, gpu: 80, thermal: "serious", battery: true))
    total.add(reading(["app": 20, "recorder": 120], other: 300, gpu: 60, thermal: "fair", battery: true))
    total.add(reading(["app": 20, "recorder": 120], other: 300, gpu: 60, thermal: "nominal", battery: true))
    let end = PerfCallTotal.encode(["asr_rtf": 0.4567, "lines": 212, "minutes": 99, "note": "Not A Code"])
    guard let tl = total.line(extra: end, at: Date(timeIntervalSince1970: 0), now: 1000 + 600),
          let t = (try? JSONSerialization.jsonObject(with: Data(tl.utf8))) as? [String: Any], let tr = t["roles"] as? [String: [String: Any]] else {
        expect(false, "perf wave 2: the call's total is one JSON line"); return
    }
    expect(!tl.contains("\n") && (t["minutes"] as? Double) == 10 && (t["samples"] as? Int) == 4, "perf wave 2: minutes and samples of the call (the end's facts never replace them)")
    expect((tr["recorder"]?["cpu_avg"] as? Double) == 120 && (tr["recorder"]?["cpu_max"] as? Double) == 140 && (tr["recorder"]?["mem_max_mb"] as? Int) == 1400,
           "perf wave 2: a role's average, peak and largest memory")
    expect((tr["evidence"]?["cpu_avg"] as? Double) == 15 && (tr["evidence"]?["share"] as? Double) == 0.3 && (tr["evidence"]?["cpu_max"] as? Double) == 60,
           "perf wave 2: a part that ran a quarter of the call is averaged over the whole call and says its share")
    expect((t["pacenote_cpu_avg"] as? Double) == 155 && (t["pacenote_cpu_max"] as? Double) == 230 && (t["other_cpu_avg"] as? Double) == 300
           && (t["other_cpu_max"] as? Double) == 400, "perf wave 2: Pacenote next to the rest of the Mac")
    expect((t["gpu_avg"] as? Int) == 60 && (t["gpu_max"] as? Int) == 80 && (t["main_cpu_avg"] as? Double) == 20 && (t["main_cpu_max"] as? Double) == 30,
           "perf wave 2: GPU and main thread, average and peak")
    expect((t["thermal_worst"] as? String) == "serious" && (t["battery_share"] as? Double) == 0.8 && (t["swap_max_mb"] as? Int) == 80,
           "perf wave 2: the worst thermal state, the share on battery, the largest swap")
    expect(((t["features"] as? [String: Any])?["type"] as? String) == "sales" && (t["asr_rtf"] as? Double) == 0.46 && (t["lines"] as? Int) == 212
           && t["note"] == nil && !tl.contains("Mike"), "perf wave 2: the call's facts are in the line, free text is not")

    // 4. the files: an app-wide sampler writes the call's lines, its total, goes on after the call, then falls quiet
    let dir = NSTemporaryDirectory() + "perf2-" + UUID().uuidString
    let file = dir + "/logs/" + PerfSampler.fileName, calls = dir + "/logs/" + PerfSampler.callsFileName
    func lines(_ p: String) -> [[String: Any]] {
        ((try? String(contentsOfFile: p, encoding: .utf8)) ?? "").split(separator: "\n").compactMap { (try? JSONSerialization.jsonObject(with: Data($0.utf8))) as? [String: Any] }
    }
    let live = PerfSampler(interval: 0.2, idleInterval: 0.2, afterCall: 0.7, idleCpu: 1_000_000)      // another Pacenote on this Mac never makes a busy minute
    live.runInBackground(file: { file }, calls: { calls })
    Thread.sleep(forTimeInterval: 0.5)
    let quiet = lines(file)
    expect(quiet.count <= 1 && quiet.allSatisfy { ($0["phase"] as? String) == "idle" }, "perf wave 2: outside a call at most the baseline line, got \(quiet.count)")
    live.start(file: { file }, features: ["type": "general", "recording": false])
    Thread.sleep(forTimeInterval: 1.0)
    live.stop(summary: ["lines": 7])
    Thread.sleep(forTimeInterval: 0.3)
    let inCall = lines(file)
    expect(inCall.contains { ($0["event"] as? String) == "call_start" && (($0["features"] as? [String: Any])?["type"] as? String) == "general" },
           "perf wave 2: a call opens with one line of what was on")
    expect(inCall.filter { ($0["phase"] as? String) == "call" }.count >= 3, "perf wave 2: lines every interval in the call")
    let totals = lines(calls)
    expect(totals.count == 1 && (totals.first?["lines"] as? Int) == 7 && ((totals.first?["samples"] as? Int) ?? 0) >= 3
           && (totals.first?["roles"] as? [String: Any])?["app"] != nil, "perf wave 2: End call writes the call's one line to perf-calls.jsonl")
    Thread.sleep(forTimeInterval: 1.2)
    let later = lines(file)
    expect(later.contains { ($0["phase"] as? String) == "after_call" }, "perf wave 2: the lines go on after End call (the notes and the analysis)")
    let settled = later.count
    Thread.sleep(forTimeInterval: 0.8)
    expect(lines(file).count == settled, "perf wave 2: after that a quiet app writes nothing")
    live.stop()
    expect(lines(calls).count == 1, "perf wave 2: a stop outside a call writes no total")
    try? FileManager.default.removeItem(atPath: dir)
    expect(PerfSampler.maxBytes * Int64(PerfSampler.keep + 1) <= 20_000_000 && PerfSampler.maxBytes >= 2_000_000,
           "perf wave 2: perf.jsonl keeps about a day of calls and stays under the export's size")

    // 5. source guards: the app starts it at launch with the main thread, the call tells what was on and how it ended
    let dirApp = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func src(_ n: String) -> String { (try? String(contentsOf: dirApp.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    let menu = src("MenuBar.swift")
    expect(menu.contains("PerfSampler.shared.setMainThread(pthread_mach_thread_np(pthread_self()))") && menu.contains("PerfSampler.shared.runInBackground(file:")
           && menu.contains("PerfSampler.callsFileName"), "perf wave 2: the app starts the sampler at launch and names the main thread")
    let engine = src("CallEngine.swift")
    expect(engine.contains("features: [\"type\": Analytics.callType(") && engine.contains("perfEnd[\"asr_rtf\"]"),
           "perf wave 2: the call gives its facts at the start and at the end")
}

/// 0.36.2, the review of the second wave: a call that never was one leaves the sampler outside a call, a quit in a
/// call still writes the call's line, a part born between two readings is counted, and what Pacenote starts that is
/// none of its parts is Pacenote's load (the role `helpers`), not the rest of the Mac's.
func perfSamplerWave2Review() {
    let dir = NSTemporaryDirectory() + "perf3-" + UUID().uuidString
    let file = dir + "/logs/" + PerfSampler.fileName, calls = dir + "/logs/" + PerfSampler.callsFileName
    func lines(_ p: String) -> [[String: Any]] {
        ((try? String(contentsOfFile: p, encoding: .utf8)) ?? "").split(separator: "\n").compactMap { (try? JSONSerialization.jsonObject(with: Data($0.utf8))) as? [String: Any] }
    }
    defer { try? FileManager.default.removeItem(atPath: dir) }

    // 1. a Continue the recorder refused: no total, a call_cancel line, and the next call is its own call
    let live = PerfSampler(interval: 0.2, idleInterval: 0.2, afterCall: 0.4, idleCpu: 1_000_000)
    live.runInBackground(file: { file }, calls: { calls })
    live.start(file: { file }, features: ["type": "general", "resumed": true])
    Thread.sleep(forTimeInterval: 0.6)
    live.cancel()
    Thread.sleep(forTimeInterval: 0.7)
    let afterCancel = lines(file)
    expect(lines(calls).isEmpty, "perf review: a refused Continue writes no line to perf-calls.jsonl")
    let cancelAt = afterCancel.firstIndex { ($0["event"] as? String) == "call_cancel" }
    expect(cancelAt != nil && !afterCancel[(cancelAt ?? 0)...].contains { ($0["phase"] as? String) == "call" },
           "perf review: after a refused Continue the log has a call_cancel line and no more call lines, got \(afterCancel.count) lines, cancel at \(String(describing: cancelAt))")
    live.start(file: { file }, features: ["type": "sales"])
    Thread.sleep(forTimeInterval: 0.7)
    live.stop(summary: ["lines": 3])
    Thread.sleep(forTimeInterval: 0.3)
    let next = lines(calls)
    expect(next.count == 1 && ((next.first?["features"] as? [String: Any])?["type"] as? String) == "sales"
           && ((next.first?["minutes"] as? Double) ?? 9) < 0.1 && (next.first?["end"] as? String) == "ended",
           "perf review: the call after a refused Continue has its own facts and its own minutes, got \(String(describing: next.first))")

    // 2. a quit in a call: the line is in the file when flush returns, with how the call ended; outside a call nothing
    Thread.sleep(forTimeInterval: 0.6)             // past after_call
    live.flush(end: "quit")
    expect(lines(calls).count == 1, "perf review: a quit outside a call writes no line")
    live.start(file: { file }, features: ["type": "general"])
    Thread.sleep(forTimeInterval: 0.7)
    live.flush(end: "quit")
    let quit = lines(calls)
    expect(quit.count == 2 && (quit.last?["end"] as? String) == "quit" && ((quit.last?["samples"] as? Int) ?? 0) >= 1,
           "perf review: a quit in a call leaves the call's line at once, got \(quit.count) lines, last \(String(describing: quit.last))")
    live.stop()

    // 3. a call shorter than the interval: the last, partial interval is read at End call
    let short = PerfSampler(interval: 5, idleInterval: 60, afterCall: 1, idleCpu: 1_000_000)
    let shortCalls = dir + "/logs/short-calls.jsonl"
    short.start(file: { file }, features: [:])
    Thread.sleep(forTimeInterval: 0.9)
    short.stop(summary: [:], calls: { shortCalls })
    Thread.sleep(forTimeInterval: 0.3)
    expect(lines(shortCalls).count == 1 && (lines(shortCalls).first?["samples"] as? Int) == 1,
           "perf review: a call shorter than 5 s still has its line, from the reading at End call")

    // 4. born between two readings, and started by Pacenote with no role of its own
    expect(!PerfSampler.bornSince(start: 10, last: 0) && !PerfSampler.bornSince(start: 5, last: 10) && PerfSampler.bornSince(start: 10, last: 10),
           "perf review: a process is new to an interval when it started after the last reading (never before the first)")
    let tree: [Int32: Int32] = [10: 5, 5: 2, 2: 1, 20: 1, 7: 8, 8: 7]
    expect(PerfRole.descends(10, parent: tree, hasRole: { $0 == 2 }) && !PerfRole.descends(20, parent: tree, hasRole: { $0 == 2 })
           && !PerfRole.descends(7, parent: tree, hasRole: { $0 == 2 }) && !PerfRole.descends(2, parent: tree, hasRole: { $0 == 2 }),
           "perf review: a descendant of a part of Pacenote is found through its parents, a loop ends")
    expect(!PerfRole.names.contains(PerfRole.helpers) && PerfRole.helpers == "helpers", "perf review: helpers is a role beside the shared list")
    func busy(_ extra: [String]) -> Process? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/bash")
        p.arguments = ["-c", "while :; do :; done"] + extra
        p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
        return (try? p.run()) == nil ? nil : p
    }
    let s = PerfSampler()
    _ = s.read()
    Thread.sleep(forTimeInterval: 0.05)
    let part = busy(["livetips_m0.sx3"]), helper = busy([])
    Thread.sleep(forTimeInterval: 1.0)
    let r = s.read()
    part?.terminate(); helper?.terminate()
    expect(part != nil && helper != nil && r != nil, "perf review: two busy children start and the reading is one")
    expect((r?.roles["sx3_worker"]?.cpuPct ?? 0) > 10,
           "perf review: a part born after the last reading is counted from its start, got \(String(describing: r?.roles["sx3_worker"]?.cpuPct))")
    expect((r?.roles[PerfRole.helpers]?.cpuPct ?? 0) > 10 && (r?.roles[PerfRole.helpers]?.n ?? 0) >= 1,
           "perf review: what Pacenote starts with no role of its own is the role helpers, got \(String(describing: r?.roles[PerfRole.helpers]?.cpuPct))")
    expect(!(r?.line() ?? "bash").contains("bash"), "perf review: a helper is never named in the line")
    perfSamplerPB464()

    // 5. a state the Mac never told is not the best one
    var unknown = PerfCallTotal(began: 0)
    var x = PerfReading(); x.thermal = "unknown"; x.memPressure = "unknown"
    unknown.add(x)
    let ul = unknown.line(at: Date(), now: 60) ?? ""
    expect(ul.contains("\"thermal_worst\":\"unknown\"") && ul.contains("\"mem_pressure_worst\":\"unknown\""),
           "perf review: an unknown thermal state or memory pressure is not summarised as nominal, got \(ul)")

    // 6. source guards
    let dirApp = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func src(_ n: String) -> String { (try? String(contentsOf: dirApp.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    let engine = src("CallEngine.swift")
    expect(engine.contains("if refused { self.stopAt = nil; PerfSampler.shared.cancel() }"), "perf review: a refused Continue cancels the call in the performance log")
    expect(engine.contains("\"auto_record\": c.recording.auto") && !engine.contains("\"recording\": c.recording.auto"),
           "perf review: the setting is named auto_record, not as if this call was recorded")
    expect(src("MenuBar.swift").contains("PerfSampler.shared.flush(end: \"quit\")"), "perf review: the app writes a running call's line when it quits")
}

/// PB-464: the list of processes was read as bytes (divided by 4 again), so the log saw about a sixteenth of the Mac; a
/// role the Mac refused once was kept as "none" for the whole call.
func perfSamplerPB464() {
    // 1. the list: this process, its parent and the first process are in it, and its size is the kernel's count
    let kernel = Int(proc_listallpids(nil, 0))
    let pids = PerfSampler.listPids()
    expect(pids.contains(getpid()), "PB-464: the list holds this process, \(pids.count) of \(kernel)")
    expect(pids.contains(getppid()), "PB-464: the list holds the parent, \(pids.count) of \(kernel)")
    expect(pids.contains(1), "PB-464: the list holds the first process (launchd), \(pids.count) of \(kernel)")
    expect(kernel > 50 && pids.count + 64 >= kernel && pids.count <= kernel + 100,
           "PB-464: the list is about the size the kernel gives, got \(pids.count) of \(kernel)")
    expect(Set(pids).count == pids.count && !pids.contains { $0 <= 0 }, "PB-464: every pid once, none below 1")

    // 2. a role that could not be read is asked again, a settled none is not
    let parent = getppid()
    let calls = RoleCalls()
    let reader: PerfSampler.RoleReader = { pid in
        guard pid == parent else { return .none }
        return calls.next() == 1 ? .unread : .role("recorder")
    }
    let s = PerfSampler(roleReader: reader)
    _ = s.read()
    let first = calls.count
    Thread.sleep(forTimeInterval: 0.6)
    let r = s.read()
    expect(first == 1 && calls.count == 2, "PB-464: an unread role is asked again at the next reading, asked \(first) then \(calls.count) times")
    expect((r?.roles["recorder"]?.n ?? 0) == 1, "PB-464: the role read on the second try is counted, got \(String(describing: r?.roles["recorder"]?.n))")
    Thread.sleep(forTimeInterval: 0.6)
    _ = s.read()
    expect(calls.count == 2, "PB-464: a role that is read is not asked again, asked \(calls.count) times")

    // a child of the app that was unread once: it is held as helpers meanwhile and still gets its role
    let child = Process()
    child.executableURL = URL(fileURLWithPath: "/bin/sleep"); child.arguments = ["30"]
    if (try? child.run()) != nil {
        let kid = child.processIdentifier, kidCalls = RoleCalls()
        let kidReader: PerfSampler.RoleReader = { pid in
            guard pid == kid else { return .none }
            return kidCalls.next() == 1 ? .unread : .role("recorder")
        }
        let k = PerfSampler(roleReader: kidReader)
        _ = k.read()
        Thread.sleep(forTimeInterval: 0.6)
        let kr = k.read()
        child.terminate()
        expect((kr?.roles["recorder"]?.n ?? 0) == 1 && kidCalls.count == 2,
               "PB-464: a child of the app that was unread once gets its role, got \(String(describing: kr?.roles["recorder"]?.n)), asked \(kidCalls.count) times")
    } else { expect(false, "PB-464: a child process starts") }

    // 3. the cost with 500 processes: the reading's wall time per process, times 500, stays under the 25 ms limit
    var best = Double.infinity
    let cost = PerfSampler()
    _ = cost.read()
    for _ in 0..<3 {
        Thread.sleep(forTimeInterval: 0.55)
        let t = DispatchTime.now().uptimeNanoseconds
        _ = cost.read()
        best = min(best, Double(DispatchTime.now().uptimeNanoseconds - t) / 1e6)
    }
    let n = max(PerfSampler.listPids().count, 1)
    let at500 = best / Double(n) * 500
    print("PB-464: a reading took \(best) ms for \(n) processes (\(at500) ms scaled to 500)")
    let limited = n >= 500 ? best : at500
    expect(limited < 25, "PB-464: a reading with 500 processes would cost under 25 ms, measured \(best) ms for \(n) processes (\(at500) ms at 500)")
}

private final class RoleCalls: @unchecked Sendable {
    private let lock = NSLock()
    private(set) var count = 0
    func next() -> Int { lock.lock(); defer { lock.unlock() }; count += 1; return count }
}
