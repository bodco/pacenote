import Darwin
import Foundation
import IOKit

// PB-344 (research P-6): what a support look needs to rank the causes of a slow call by numbers.
//  1. HardwareFacts: the Mac's model, chip, memory, cores and Low Power Mode, one line in versions.txt of the export.
//  2. PerfSampler: logs/perf.jsonl, one line every 5 s during a call: CPU and memory per role, process counts, load, power
//     source, thermal state, memory pressure. Only fixed role names and numbers: never a process name, a path or an argument.
//  3. PerfSampler.energyLine: the call's energy (CallEnergy) as one app.log line at End call.
//  4. StallRun and MainStack: a run of main-thread stalls longer than 30 s logs the top frames of the main thread once.
//     PB-472: WaitStackGate: a single wait of 1 s logs them too (MainStack.waitLine), once per wait and rate limited.
// 0.36.2 (second wave, what the first export with these logs still could not say):
//  5. The sampler lives as long as the app: 5 s lines in a call and for 5 minutes after it (phase call, after_call), and
//     outside a call one reading a minute, written only when Pacenote is busy or once an hour (phase idle).
//  6. Each line also has the whole Mac's CPU and the part that is not Pacenote (sys_cpu_pct, other_cpu_pct), the GPU
//     (gpu_pct), the app's main thread alone (roles.app.main_cpu_pct), and per role the disk traffic, the wakeups and the
//     energy (disk_mb, wakeups_s, mw).
//  7. PerfCallTotal: one line per call in logs/perf-calls.jsonl (averages, peaks, what was on), which outlives the 5 s lines.
// The sampler reads the kernel's tables (proc_listallpids, proc_pid_rusage), starts no process and costs well under 0.5% of
// a core (PerfSampler.sample measures itself: "sampler_ms" in every line).

/// The Mac the app runs on, for versions.txt of the diagnostics export.
public enum HardwareFacts {
    public struct Facts: Equatable {
        public var model = "", chip = ""
        public var memoryGB = 0, cores = 0, performanceCores = 0, efficiencyCores = 0
        public var lowPowerMode = false
        public init() {}
    }

    /// "hardware: model=Mac14,5 chip=Apple M2 Max memory=32 GB cores=12 (8 performance, 4 efficiency) low_power_mode=off"
    public static func line(_ f: Facts) -> String {
        var cores = "\(f.cores)"
        if f.performanceCores > 0 || f.efficiencyCores > 0 { cores += " (\(f.performanceCores) performance, \(f.efficiencyCores) efficiency)" }
        return "hardware: model=\(f.model.isEmpty ? "?" : f.model) chip=\(f.chip.isEmpty ? "?" : f.chip) memory=\(f.memoryGB) GB cores=\(cores) low_power_mode=\(f.lowPowerMode ? "on" : "off")"
    }

    public static func read() -> Facts {
        var f = Facts()
        f.model = sysctlString("hw.model"); f.chip = sysctlString("machdep.cpu.brand_string")
        f.memoryGB = Int((Double(sysctlInt("hw.memsize")) / 1_073_741_824).rounded())
        f.cores = Int(sysctlInt("hw.logicalcpu"))
        f.performanceCores = Int(sysctlInt("hw.perflevel0.logicalcpu")); f.efficiencyCores = Int(sysctlInt("hw.perflevel1.logicalcpu"))
        f.lowPowerMode = ProcessInfo.processInfo.isLowPowerModeEnabled
        return f
    }

    static func sysctlString(_ name: String) -> String {
        var size = 0
        guard sysctlbyname(name, nil, &size, nil, 0) == 0, size > 0 else { return "" }
        var buf = [CChar](repeating: 0, count: size)
        guard sysctlbyname(name, &buf, &size, nil, 0) == 0 else { return "" }
        return String(cString: buf)
    }

    static func sysctlInt(_ name: String) -> Int64 {
        var v: Int64 = 0, size = MemoryLayout<Int64>.size
        if sysctlbyname(name, &v, &size, nil, 0) == 0 { return size == 4 ? Int64(Int32(truncatingIfNeeded: v)) : v }
        return 0
    }
}

/// Which part of Pacenote a process is. The role is the only thing that leaves `classify`.
public enum PerfRole {
    public static let names = ["app", "recorder", "tips_engine", "embed_server", "index", "evidence", "sx3_worker",
                               "audiocap", "media", "translate", "other_core"]

    /// `path`: the executable; `args`: argv (the first one is the program). Nothing here is kept or logged.
    public static func classify(path: String, args: [String]) -> String? {
        let base = (path as NSString).lastPathComponent.lowercased()
        if base == "audiocap" { return "audiocap" }
        if base == "pnmedia" { return "media" }
        let tokens = args.map { $0.lowercased() }
        func module(_ m: String) -> Bool { tokens.contains { $0 == m || $0.hasPrefix(m + ".") } }
        if tokens.contains(where: { $0 == "transcriber.py" || $0.hasSuffix("/transcriber.py") }) { return "recorder" }
        if module("livetips_m0.live") || module("livetips_m0.engine") { return "tips_engine" }
        if module("livetips_m0.embed_server") { return "embed_server" }
        if module("livetips_m0.evidence") { return "evidence" }
        if module("livetips_m0.sx3") { return "sx3_worker" }
        if module("livetips_m0.translate_text") || module("livetips_m0.translate")
            || tokens.contains(where: { $0 == "translate.py" || $0.hasSuffix("/translate.py") }) { return "translate" }
        if module("livetips_m0.index") || module("livetips_m0.semantic_index")
            || (tokens.contains { $0.hasSuffix("/bin/lt") } && tokens.contains("index")) { return "index" }
        if tokens.contains(where: { $0.hasPrefix("livetips_m0.") }) { return "other_core" }
        return nil
    }

    /// A process Pacenote started that has no role of its own (an AI command line tool and what it runs, a converter):
    /// any descendant of the app or of one of its parts. Its name is never read; without this role its load would be
    /// counted as "not Pacenote". Not in `names`: the order of those is shared with the Windows shell.
    public static let helpers = "helpers"

    /// Whether `pid` descends from a process that has a role. `parent`: pid to parent pid; `hasRole`: of the pids seen.
    public static func descends(_ pid: Int32, parent: [Int32: Int32], hasRole: (Int32) -> Bool) -> Bool {
        var p = parent[pid] ?? 0
        for _ in 0..<16 {
            if p <= 1 { return false }
            if hasRole(p) { return true }
            p = parent[p] ?? 0
        }
        return false
    }

    /// Whether the program is worth reading the arguments of (an interpreter, a shell, or one of our helpers).
    public static func isCandidate(path: String) -> Bool {
        let b = (path as NSString).lastPathComponent.lowercased()
        return b.hasPrefix("python") || b == "audiocap" || b == "pnmedia" || b == "lt" || b == "bash" || b == "sh" || b == "zsh"
    }
}

/// The stall run of the main-thread watch: a series of stalls, each less than `gap` after the one before, that has
/// lasted `after` seconds. `observe` is called on every probe tick; it says true once per run when the run reaches 30 s.
public struct StallRun {
    public static let after: TimeInterval = 30
    public static let gap: TimeInterval = 5
    private var start: TimeInterval?
    private var lastStall: TimeInterval = 0
    private var logged = false
    public init() {}

    public mutating func observe(now: TimeInterval, stalled: Bool) -> Bool {
        if start != nil, now - lastStall > Self.gap { start = nil; logged = false }      // the run ended
        guard stalled else { return false }
        if start == nil { start = now; logged = false }
        lastStall = now
        if !logged, let s = start, now - s >= Self.after { logged = true; return true }
        return false
    }
}

/// The top frames of the main thread, taken with the process's own means (no `sample`, no child process).
public enum MainStack {
    /// PB-470: 40 (was 15): on 30.12 both 30 s stacks were 15 frames inside ICU's regex compile, with no Pacenote frame.
    public static let frames = 40

    /// Suspends `thread`, walks its frame pointers (arm64) and resumes it; nothing is allocated while it is suspended
    /// (the malloc lock may be held by that thread). Addresses only: `symbols` names them afterwards.
    public static func capture(thread: mach_port_t, maxFrames: Int = frames) -> [UInt64] {
        #if arch(arm64)
        guard thread != 0, thread != pthread_mach_thread_np(pthread_self()), maxFrames > 0 else { return [] }
        let out = UnsafeMutablePointer<UInt64>.allocate(capacity: maxFrames)
        let pair = UnsafeMutablePointer<UInt64>.allocate(capacity: 2)
        defer { out.deallocate(); pair.deallocate() }
        var n = 0
        guard thread_suspend(thread) == KERN_SUCCESS else { return [] }
        var state = arm_thread_state64_t()
        var count = mach_msg_type_number_t(MemoryLayout<arm_thread_state64_t>.size / MemoryLayout<UInt32>.size)
        let kr = withUnsafeMutablePointer(to: &state) {
            $0.withMemoryRebound(to: natural_t.self, capacity: Int(count)) { thread_get_state(thread, ARM_THREAD_STATE64, $0, &count) }
        }
        if kr == KERN_SUCCESS {
            let mask: UInt64 = 0x0000_000F_FFFF_FFFF            // pointer authentication bits off
            out[n] = state.__pc & mask; n += 1
            if state.__lr != 0, n < maxFrames { out[n] = state.__lr & mask; n += 1 }
            var fp = state.__fp & mask
            while n < maxFrames, fp != 0, fp % 16 == 0 {
                var got: mach_vm_size_t = 0
                guard mach_vm_read_overwrite(mach_task_self_, fp, 16, mach_vm_address_t(UInt(bitPattern: pair)), &got) == KERN_SUCCESS, got == 16 else { break }
                let next = pair[0] & mask, ret = pair[1] & mask
                guard ret != 0 else { break }
                if n == 0 || out[n - 1] != ret { out[n] = ret; n += 1 }
                guard next > fp else { break }
                fp = next
            }
        }
        thread_resume(thread)
        return (0..<n).map { out[$0] }
        #else
        return []
        #endif
    }

    /// "LiveTips`symbol+12" for each address: the image's file name and the symbol, never a path.
    public static func symbols(_ addrs: [UInt64]) -> [String] {
        addrs.map { a in
            var info = Dl_info()
            guard let p = UnsafeRawPointer(bitPattern: UInt(a)), dladdr(p, &info) != 0 else { return "?" }
            let image = info.dli_fname.map { ((String(cString: $0)) as NSString).lastPathComponent } ?? "?"
            guard let s = info.dli_sname, let base = info.dli_saddr else { return image }
            return image + "`" + String(cString: s) + "+" + String(UInt(a) - UInt(bitPattern: base))
        }
    }

    /// The app.log line of one stall run (the frames are code names, never a title or a file).
    public static func line(runSeconds: Int, symbols: [String]) -> String {
        "stall: main thread stalled for \(runSeconds) s, top frames: " + (symbols.isEmpty ? "none readable" : symbols.joined(separator: " < "))
    }

    /// PB-472: the kernel's run state of a thread by name (thread_basic_info.run_state): `running` is on a core or ready
    /// for one, `waiting` is blocked (a lock, a reply, a read), `uninterruptible` is blocked in the kernel (a page-in, a
    /// disk read); "?" for anything else.
    public static func runStateName(_ code: Int32) -> String {
        switch code {
        case 1: return "running"
        case 2: return "stopped"
        case 3: return "waiting"
        case 4: return "uninterruptible"
        case 5: return "halted"
        default: return "?"
        }
    }

    /// PB-472: the run state of `thread` now ("?" without a port or a reading). Read before `capture` suspends it.
    public static func runState(thread: mach_port_t) -> String {
        guard thread != 0 else { return "?" }
        var info = thread_basic_info()
        var count = mach_msg_type_number_t(MemoryLayout<thread_basic_info>.stride / MemoryLayout<integer_t>.stride)
        let kr = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { thread_info(thread, thread_flavor_t(THREAD_BASIC_INFO), $0, &count) }
        }
        return kr == KERN_SUCCESS ? runStateName(info.run_state) : "?"
    }

    /// PB-472 (owner's Mac, 31.12: 40 waits of 1 to 18.5 s with the main thread at 0 to 337 ms of CPU and no stack): the
    /// line written while the main thread has waited 1 s, from the watch's queue. `state`: the main thread's run state
    /// (waiting: blocked on something, the frames say what; running with little CPU: ready but not given a core);
    /// `lateMs`: how late the watch's own 0.1 s ticks came in the wait (late too fits a Mac that did not run the app,
    /// though the watch runs at utility priority, so it is a hint, not proof); `pageins`: the process's page-ins in the
    /// wait; `load`: the Mac's one-minute load and its cores. Fixed words, numbers and code names only.
    public static func waitLine(waitMs: Int, state: String, lateMs: Int, pageins: Int?, load: Double, cores: Int, symbols: [String]) -> String {
        "stall: main thread waiting \(waitMs) ms (state \(state), watch late \(lateMs) ms, pageins \(pageins.map(String.init) ?? "?"), "
            + "load \(String(format: "%.1f", load)) of \(cores)), top frames: "
            + (symbols.isEmpty ? "none readable" : symbols.joined(separator: " < "))
    }
}

/// PB-472: when the watch writes the main thread's stack for a wait (`MainStack.waitLine`): once the probe in flight has
/// waited `after` (1 s), once per wait, at most one every `minGap` seconds and `perHour` in any hour, so a burst of
/// waits (the owner's 15:33: ten in two minutes) gives a few stacks and never floods app.log. Decision (PB-472): 60 s
/// and 20 an hour; the 30 s rule (StallRun) stays as it is.
public struct WaitStackGate {
    public static let after: TimeInterval = 1
    public static let minGap: TimeInterval = 60
    public static let perHour = 20
    private var lastWait: TimeInterval?
    private var written: [TimeInterval] = []
    public init() {}

    /// `postedAt`: when the probe in flight was posted, nil when none is. True when its stack is to be written now.
    public mutating func observe(now: TimeInterval, postedAt: TimeInterval?) -> Bool {
        guard let p = postedAt, now - p >= Self.after, p != lastWait else { return false }
        written.removeAll { now - $0 >= 3600 }
        if let last = written.last, now - last < Self.minGap { return false }
        guard written.count < Self.perHour else { return false }
        lastWait = p
        written.append(now)
        return true
    }
}

/// One reading of the sampler: what a perf.jsonl line says, as values (the call's total adds them up).
public struct PerfReading {
    public struct Role {
        public var n = 0
        public var cpuPct = 0.0
        public var memMB = 0
        /// megabytes read and written since the last reading
        public var diskMB = 0.0
        /// wakeups a second (idle and interrupt wakeups: what keeps a Mac from sleeping its cores)
        public var wakeups = 0.0
        /// milliwatts since the last reading; nil when the Mac has no energy counter
        public var mw: Double?
        public init() {}
    }

    public var at = Date()
    public var phase = "idle"
    public var roles: [String: Role] = [:]
    public var load1: Double?
    public var cores = 0
    public var onBattery = false
    public var lowPowerMode = false
    public var thermal = "unknown"
    public var memPressure = "unknown"
    public var swapMB: Int?
    /// the whole Mac's CPU in percent of one core (so 10 busy cores read 1000), and the part that is not Pacenote
    public var sysCpuPct: Double?
    public var otherCpuPct: Double?
    /// the GPU's utilization in percent, system wide (the speech model and everything else that draws)
    public var gpuPct: Int?
    /// the app's main thread alone, in percent of one core
    public var mainCpuPct: Double?
    public var samplerMs = 0
    public init() {}

    /// Pacenote's own CPU: every role together.
    public var pacenoteCpu: Double { roles.values.reduce(0) { $0 + $1.cpuPct } }

    /// The line itself (compact JSON, keys sorted so a diff of two lines reads). Numbers and fixed words only.
    public func line() -> String {
        var o: [String: Any] = ["at": ISO8601DateFormatter().string(from: at), "phase": phase, "cores": cores,
                                "power": onBattery ? "battery" : "ac", "low_power_mode": lowPowerMode, "thermal": thermal,
                                "mem_pressure": memPressure, "sampler_ms": samplerMs]
        if let v = load1 { o["load1"] = v }
        if let v = swapMB { o["swap_used_mb"] = v }
        if let v = sysCpuPct { o["sys_cpu_pct"] = v }
        if let v = otherCpuPct { o["other_cpu_pct"] = v }
        if let v = gpuPct { o["gpu_pct"] = v }
        var rs: [String: Any] = [:]
        for (name, r) in roles {
            var d: [String: Any] = ["n": r.n, "cpu_pct": r.cpuPct, "mem_mb": r.memMB, "disk_mb": r.diskMB, "wakeups_s": r.wakeups]
            if let mw = r.mw { d["mw"] = mw }
            if name == "app", let m = mainCpuPct { d["main_cpu_pct"] = m }
            rs[name] = d
        }
        o["roles"] = rs
        guard let d = try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys]) else { return "{}" }
        return String(decoding: d, as: UTF8.self)
    }
}

/// The whole call in one line of logs/perf-calls.jsonl (0.36.2): the averages and the peaks of the call's readings, so a
/// diagnostics export still tells the story of a call whose 5 s lines have rotated away.
public struct PerfCallTotal {
    struct RoleSum { var seen = 0; var cpu = 0.0; var cpuMax = 0.0; var memMax = 0; var mw = 0.0; var mwN = 0; var disk = 0.0 }

    public private(set) var samples = 0
    var roles: [String: RoleSum] = [:]
    var pn = 0.0, pnMax = 0.0
    var sys = 0.0, sysN = 0, other = 0.0, otherMax = 0.0
    var gpu = 0, gpuN = 0, gpuMax = 0
    var main = 0.0, mainN = 0, mainMax = 0.0
    var thermal = -1, pressure = -1, swapMax = 0, battery = 0      // -1: never known
    var lowPower = false
    let features: String
    let began: TimeInterval

    static let thermalWords = ["nominal", "fair", "serious", "critical"]
    static let pressureWords = ["normal", "warn", "critical"]

    /// `features`: `encode`d facts of the call's start; `began`: uptime.
    public init(features: String = "{}", began: TimeInterval) { self.features = features; self.began = began }

    public mutating func add(_ r: PerfReading) {
        samples += 1
        for (name, v) in r.roles {
            var s = roles[name] ?? RoleSum()
            s.seen += 1; s.cpu += v.cpuPct; s.cpuMax = max(s.cpuMax, v.cpuPct); s.memMax = max(s.memMax, v.memMB); s.disk += v.diskMB
            if let mw = v.mw { s.mw += mw; s.mwN += 1 }
            roles[name] = s
        }
        let p = r.pacenoteCpu
        pn += p; pnMax = max(pnMax, p)
        if let v = r.sysCpuPct { sys += v; sysN += 1 }
        if let v = r.otherCpuPct { other += v; otherMax = max(otherMax, v) }
        if let v = r.gpuPct { gpu += v; gpuN += 1; gpuMax = max(gpuMax, v) }
        if let v = r.mainCpuPct { main += v; mainN += 1; mainMax = max(mainMax, v) }
        thermal = max(thermal, Self.thermalWords.firstIndex(of: r.thermal) ?? -1)
        pressure = max(pressure, Self.pressureWords.firstIndex(of: r.memPressure) ?? -1)
        swapMax = max(swapMax, r.swapMB ?? 0)
        if r.onBattery { battery += 1 }
        if r.lowPowerMode { lowPower = true }
    }

    /// The call's line; nil for a call with no reading (under one interval). `extra`: `encode`d facts of its end.
    public func line(extra: String = "{}", at: Date, now: TimeInterval) -> String? {
        guard samples > 0 else { return nil }
        let n = Double(samples)
        func r1(_ v: Double) -> Double { (v * 10).rounded() / 10 }
        var o: [String: Any] = ["at": ISO8601DateFormatter().string(from: at), "minutes": r1(max(0, now - began) / 60), "samples": samples,
                                "pacenote_cpu_avg": r1(pn / n), "pacenote_cpu_max": r1(pnMax),
                                "thermal_worst": thermal < 0 ? "unknown" : Self.thermalWords[thermal],
                                "mem_pressure_worst": pressure < 0 ? "unknown" : Self.pressureWords[pressure],
                                "swap_max_mb": swapMax, "battery_share": r1(Double(battery) / n), "low_power_mode": lowPower]
        if sysN > 0 {
            o["sys_cpu_avg"] = r1(sys / Double(sysN)); o["other_cpu_avg"] = r1(other / Double(sysN)); o["other_cpu_max"] = r1(otherMax)
        }
        if gpuN > 0 { o["gpu_avg"] = Int((Double(gpu) / Double(gpuN)).rounded()); o["gpu_max"] = gpuMax }
        if mainN > 0 { o["main_cpu_avg"] = r1(main / Double(mainN)); o["main_cpu_max"] = r1(mainMax) }
        var rs: [String: Any] = [:]
        for (name, s) in roles {
            // the average is over the whole call, so a part that ran for a tenth of it reads a tenth of its own load
            var d: [String: Any] = ["cpu_avg": r1(s.cpu / n), "cpu_max": r1(s.cpuMax), "mem_max_mb": s.memMax, "disk_mb": r1(s.disk),
                                    "share": r1(Double(s.seen) / n)]
            if s.mwN > 0 { d["mw_avg"] = r1(s.mw / n) }
            rs[name] = d
        }
        o["roles"] = rs
        if let f = Self.decode(features), !f.isEmpty { o["features"] = f }
        for (k, v) in Self.decode(extra) ?? [:] where o[k] == nil { o[k] = v }
        guard let d = try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys]) else { return nil }
        return String(decoding: d, as: UTF8.self)
    }

    /// Facts for the line as JSON text: only a yes or no, a number, or a short code word (lower case letters, digits,
    /// `_ . : -`) survives, under a code-word key. A title, a name or a path can never get into the file this way.
    public static func encode(_ facts: [String: Any]) -> String {
        var o: [String: Any] = [:]
        for (k, v) in facts where isCode(k) {
            if let b = v as? Bool { o[k] = b }
            else if let i = v as? Int { o[k] = i }
            else if let d = v as? Double, d.isFinite { o[k] = (d * 100).rounded() / 100 }
            else if let s = v as? String, isCode(s) { o[k] = s }
        }
        guard let d = try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys]) else { return "{}" }
        return String(decoding: d, as: UTF8.self)
    }

    static func decode(_ text: String) -> [String: Any]? {
        (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any]
    }

    static func isCode(_ s: String) -> Bool {
        !s.isEmpty && s.count <= 40 && s.unicodeScalars.allSatisfy {
            ($0.value >= 97 && $0.value <= 122) || ($0.value >= 48 && $0.value <= 57) || $0 == "_" || $0 == "." || $0 == ":" || $0 == "-"
        }
    }
}

/// logs/perf.jsonl: a line every 5 s while a call runs and for 5 minutes after it (the notes and the analysis), and
/// outside a call a reading a minute that is written only when Pacenote is busy (or once an hour, as a baseline).
public final class PerfSampler: @unchecked Sendable {
    public static let shared = PerfSampler()
    public static let interval: TimeInterval = 5
    /// 0.36.2: outside a call
    public static let idleInterval: TimeInterval = 60
    /// 0.36.2: how long after End call the 5 s lines go on
    public static let afterCall: TimeInterval = 300
    /// 0.36.2: outside a call a reading is a line when all of Pacenote uses this much of one core, or once an hour
    public static let idleCpu = 15.0
    public static let idleBeat: TimeInterval = 3600
    public static let fileName = "perf.jsonl"
    public static let callsFileName = "perf-calls.jsonl"
    public static let maxBytes: Int64 = 2_000_000
    public static let keep = 5
    public static let phases = ["call", "after_call", "idle"]

    private struct Counters { var cpuNs: UInt64; var disk: UInt64; var wake: UInt64; var nj: UInt64 }
    private struct Seen { var start: UInt64; var role: String?; var prev: Counters?; var tries = 1 }

    /// How many readings ask for a role the Mac would not give (a path or arguments that could not be read); then it is none.
    public static let roleTries = 4

    /// What reading a process's role gave: a role, a settled "none" (read fine, not Pacenote's), or "unread" (the Mac
    /// refused the path or the arguments just now; asked again at a later reading).
    public enum RoleRead: Equatable { case role(String), none, unread }
    public typealias RoleReader = @Sendable (Int32) -> RoleRead
    private struct Acc { var n = 0; var cpuNs: UInt64 = 0; var mem: UInt64 = 0; var disk: UInt64 = 0; var wake: UInt64 = 0; var nj: UInt64 = 0; var hasNj = false }
    private let queue = DispatchQueue(label: "pacenote.perf", qos: .utility)
    private var timer: DispatchSourceTimer?
    private var seen: [Int32: Seen] = [:]
    private var lastAt: TimeInterval = 0
    private var lastWall: UInt64 = 0                     // the last reading on the wall clock, microseconds (a process's start time is one)
    private var ticksPrev: (busy: UInt64, all: UInt64)?
    private var mainPrev: Double?
    private var mainPort: mach_port_t
    private var phase: String?                           // nil: no timer
    private var background = false
    private var file: (@Sendable () -> String)?
    private var calls: (@Sendable () -> String)?
    private var afterUntil: TimeInterval = 0
    private var lastIdleLine: TimeInterval = 0
    private var total: PerfCallTotal?
    private let timebase: (numer: UInt64, denom: UInt64) = {
        var t = mach_timebase_info_data_t(); mach_timebase_info(&t)
        return (UInt64(t.numer), UInt64(max(t.denom, 1)))
    }()

    private let every: TimeInterval
    private let idleEvery: TimeInterval
    private let afterFor: TimeInterval
    private let idleAt: Double
    private let readRole: RoleReader

    /// `mainThread`: the Mach port of the app's main thread (0: its share is not read).
    public init(interval: TimeInterval = PerfSampler.interval, idleInterval: TimeInterval = PerfSampler.idleInterval,
                afterCall: TimeInterval = PerfSampler.afterCall, idleCpu: Double = PerfSampler.idleCpu, mainThread: mach_port_t = 0,
                roleReader: @escaping RoleReader = PerfSampler.roleRead) {
        every = interval; idleEvery = idleInterval; afterFor = afterCall; idleAt = idleCpu; mainPort = mainThread; readRole = roleReader
    }

    /// The app's main thread, told once at launch from the main thread itself.
    public func setMainThread(_ port: mach_port_t) {
        queue.async { [self] in mainPort = port; mainPrev = nil }
    }

    /// 0.36.2: the sampler lives as long as the app. Outside a call it reads once a minute; `file` is perf.jsonl and
    /// `calls` perf-calls.jsonl (both read on the sampler's queue).
    public func runInBackground(file: @escaping @Sendable () -> String, calls: @escaping @Sendable () -> String) {
        queue.async { [self] in
            background = true
            self.file = file; self.calls = calls
            if phase == nil { seen = [:]; lastAt = 0; _ = read(); enter("idle") }
        }
    }

    /// A call starts: a line every 5 s from now. `features`: facts of the start (`PerfCallTotal.encode` keeps only a yes
    /// or no, a number or a code word). A second call does nothing.
    public func start(file: @escaping @Sendable () -> String, features: [String: Any] = [:]) {
        let feat = PerfCallTotal.encode(features)
        queue.async { [self] in
            guard phase != "call" else { return }
            self.file = file
            if phase == nil { seen = [:]; lastAt = 0 }
            _ = read()        // the baseline of the counters: the call's first line covers the call only
            total = PerfCallTotal(features: feat, began: ProcessInfo.processInfo.systemUptime)
            LogFile.append(Self.startLine(at: Date(), features: feat), to: file(), maxBytes: Self.maxBytes, keep: Self.keep)
            enter("call")
        }
    }

    /// End call: the call's one line goes to perf-calls.jsonl (`calls`, or the one `runInBackground` gave). An app-wide
    /// sampler goes on for 5 minutes at 5 s, then back to once a minute; one started for a call only stops.
    public func stop(summary: [String: Any] = [:], calls: (@Sendable () -> String)? = nil) {
        var facts = summary
        if facts["end"] == nil { facts["end"] = "ended" }
        let extra = PerfCallTotal.encode(facts)
        queue.async { [self] in
            let inCall = phase == "call"
            closeCall(extra: extra, calls: calls)
            if background, inCall { afterUntil = ProcessInfo.processInfo.systemUptime + afterFor; enter("after_call") }
            else if !background { timer?.cancel(); timer = nil; phase = nil; seen = [:] }
        }
    }

    /// The call never was one (a Continue the recorder refused): no line in perf-calls.jsonl, one `call_cancel` line
    /// in perf.jsonl, and the sampler is back outside a call, so the next call starts its own count.
    public func cancel() {
        queue.async { [self] in
            guard phase == "call" else { return }
            total = nil
            if let f = file { LogFile.append(Self.eventLine("call_cancel", at: Date()), to: f(), maxBytes: Self.maxBytes, keep: Self.keep) }
            if background { enter("idle") } else { timer?.cancel(); timer = nil; phase = nil; seen = [:] }
        }
    }

    /// The app quits: a call still running leaves its line now, with `end` (a code word) as how it ended. Waits for the
    /// line to be written; outside a call it does nothing. A crash or a kill leaves no line for that call.
    public func flush(end: String = "quit") {
        let extra = PerfCallTotal.encode(["end": end])
        queue.sync { [self] in
            guard phase == "call" else { return }
            closeCall(extra: extra, calls: nil)
            timer?.cancel(); timer = nil; phase = nil; seen = [:]
        }
    }

    /// On the queue: the last, partial interval is read and counted, then the call's line is written.
    private func closeCall(extra: String, calls: (@Sendable () -> String)?) {
        let now = ProcessInfo.processInfo.systemUptime
        if phase == "call", var t = total {
            if let r = read(now: now) { t.add(r); write(r) }
            if let path = (calls ?? self.calls)?(), let line = t.line(extra: extra, at: Date(), now: now) {
                LogFile.append(line, to: path, maxBytes: Self.maxBytes, keep: Self.keep)
            }
        }
        total = nil
    }

    private func enter(_ p: String) {
        phase = p
        timer?.cancel()
        let step = p == "idle" ? idleEvery : every
        let t = DispatchSource.makeTimerSource(queue: queue)
        t.schedule(deadline: .now() + step, repeating: step, leeway: .milliseconds(step >= 1 ? 500 : 20))
        t.setEventHandler { [self] in tick() }
        timer = t
        t.resume()
    }

    private func tick() {
        guard let p = phase, let r = read() else { return }
        let now = ProcessInfo.processInfo.systemUptime
        switch p {
        case "call":
            total?.add(r); write(r)
        case "after_call":
            write(r)
            if now >= afterUntil { enter("idle") }
        default:
            if Self.idleWrites(cpu: r.pacenoteCpu, sinceLast: now - lastIdleLine, threshold: idleAt) { lastIdleLine = now; write(r) }
        }
    }

    private func write(_ r: PerfReading) {
        if let f = file { LogFile.append(r.line(), to: f(), maxBytes: Self.maxBytes, keep: Self.keep) }
    }

    /// 0.36.2: outside a call a quiet minute is no line; a busy one is, and one an hour says the sampler is alive.
    public static func idleWrites(cpu: Double, sinceLast: TimeInterval, threshold: Double = idleCpu) -> Bool {
        cpu >= threshold || sinceLast >= idleBeat
    }

    /// The line that opens a call in perf.jsonl, so its 5 s lines can be read next to what was on.
    public static func startLine(at: Date, features: String) -> String {
        let o: [String: Any] = ["at": ISO8601DateFormatter().string(from: at), "event": "call_start", "features": PerfCallTotal.decode(features) ?? [:]]
        guard let d = try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys]) else { return "{}" }
        return String(decoding: d, as: UTF8.self)
    }

    /// A line of perf.jsonl that is no reading: `event` is a fixed word.
    public static func eventLine(_ event: String, at: Date) -> String {
        "{\"at\":\"\(ISO8601DateFormatter().string(from: at))\",\"event\":\"\(event)\"}"
    }

    /// One reading as a line. The first one only sets the baseline and returns nil. Call on the sampler's queue (or alone in a test).
    public func sample(now: TimeInterval = ProcessInfo.processInfo.systemUptime) -> String? {
        read(now: now)?.line()
    }

    /// One reading. The first one only sets the baseline and returns nil. Call on the sampler's queue (or alone in a test).
    public func read(now: TimeInterval = ProcessInfo.processInfo.systemUptime) -> PerfReading? {
        let began = DispatchTime.now().uptimeNanoseconds
        let elapsed = now - lastAt
        let baseline = lastAt == 0
        lastAt = now
        let wallBefore = lastWall
        lastWall = UInt64(max(0, Date().timeIntervalSince1970) * 1_000_000)
        var acc: [String: Acc] = [:]
        var alive = Set<Int32>()
        var parent: [Int32: Int32] = [:]
        var fresh: [Int32] = []                  // seen for the first time, with no role of their own
        let me = getpid()
        let pids = Self.listPids()
        for pid in pids {
            var info = proc_bsdinfo()
            guard proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &info, Int32(MemoryLayout<proc_bsdinfo>.size)) > 0 else { continue }
            let start = info.pbi_start_tvsec &* 1_000_000 &+ info.pbi_start_tvusec
            if seen[pid] == nil || seen[pid]!.start != start {
                var role: String? = "app"
                var tries = Self.roleTries
                if pid != me {
                    switch readRole(pid) {
                    case .role(let r): role = r
                    case .none: role = nil
                    case .unread: role = nil; tries = 1
                    }
                }
                seen[pid] = Seen(start: start, role: role, prev: nil, tries: tries)
                if role == nil { fresh.append(pid) }
            } else if seen[pid]!.tries < Self.roleTries {
                // the Mac would not tell the role last time (a part of Pacenote may hold "helpers" meanwhile): ask again,
                // a role that was read or a settled "none" is never asked again
                switch readRole(pid) {
                case .role(let r): seen[pid]?.role = r; seen[pid]?.tries = Self.roleTries
                case .none: seen[pid]?.tries = Self.roleTries
                case .unread: seen[pid]?.tries += 1
                }
                if seen[pid]?.role == nil { fresh.append(pid) }
            }
            parent[pid] = Int32(truncatingIfNeeded: info.pbi_ppid)
            alive.insert(pid)
        }
        // what Pacenote started and has no role of its own (an AI command line tool, what it runs) is Pacenote too
        for pid in fresh where PerfRole.descends(pid, parent: parent, hasRole: { seen[$0]?.role != nil }) {
            seen[pid]?.role = PerfRole.helpers
        }
        for pid in pids {
            guard alive.contains(pid), var entry = seen[pid], let role = entry.role, let ru = Self.rusage(pid: pid) else { continue }
            let cur = Counters(cpuNs: (ru.ri_user_time &+ ru.ri_system_time) &* timebase.numer / timebase.denom,
                               disk: ru.ri_diskio_bytesread &+ ru.ri_diskio_byteswritten,
                               wake: ru.ri_pkg_idle_wkups &+ ru.ri_interrupt_wkups, nj: ru.ri_energy_nj)
            var a = acc[role] ?? Acc()
            a.n += 1; a.mem += ru.ri_phys_footprint
            if let prev = entry.prev {
                if cur.cpuNs >= prev.cpuNs { a.cpuNs += cur.cpuNs - prev.cpuNs }
                if cur.disk >= prev.disk { a.disk += cur.disk - prev.disk }
                if cur.wake >= prev.wake { a.wake += cur.wake - prev.wake }
                if cur.nj >= prev.nj, cur.nj > 0 { a.nj += cur.nj - prev.nj; a.hasNj = true }
            } else if Self.bornSince(start: entry.start, last: wallBefore) {
                // born after the last reading: all it has used so far falls in this interval (a pass shorter than the
                // minute between readings is counted; one that starts and ends between two readings is still missed)
                a.cpuNs += cur.cpuNs; a.disk += cur.disk; a.wake += cur.wake
                if cur.nj > 0 { a.nj += cur.nj; a.hasNj = true }
            }
            acc[role] = a
            entry.prev = cur
            seen[pid] = entry
        }
        seen = seen.filter { alive.contains($0.key) }
        let ticks = Self.cpuTicks()
        let ticksBefore = ticksPrev
        ticksPrev = ticks
        let mainNow = Self.threadSeconds(mainPort)
        let mainBefore = mainPrev
        mainPrev = mainNow
        guard !baseline, elapsed > min(0.5, every / 2) else { return nil }     // half the interval at most (a short test interval)
        var r = Self.machine()
        r.phase = phase ?? "idle"
        for (role, a) in acc {
            var v = PerfReading.Role()
            v.n = a.n
            v.cpuPct = Self.round1(Double(a.cpuNs) / (elapsed * 1e9) * 100)
            v.memMB = Int(a.mem / 1_048_576)
            v.diskMB = Self.round1(Double(a.disk) / 1_048_576)
            v.wakeups = Self.round1(Double(a.wake) / elapsed)
            if a.hasNj { v.mw = Self.round1(Double(a.nj) / elapsed / 1_000_000) }
            r.roles[role] = v
        }
        if let t = ticks, let b = ticksBefore, t.all > b.all, t.busy >= b.busy {
            let sys = Self.round1(Double(t.busy - b.busy) / Double(t.all - b.all) * Double(max(r.cores, 1)) * 100)
            r.sysCpuPct = sys
            r.otherCpuPct = Self.round1(max(0, sys - r.pacenoteCpu))
        }
        if let m = mainNow, let b = mainBefore, m >= b { r.mainCpuPct = Self.round1((m - b) / elapsed * 100) }
        r.gpuPct = Self.gpuPercent()
        r.samplerMs = Int(((DispatchTime.now().uptimeNanoseconds - began) / 1_000_000))
        return r
    }

    /// load, power source, thermal state, memory pressure, swap; all numbers or fixed words.
    public static func machine() -> PerfReading {
        var m = PerfReading()
        var l = [Double](repeating: 0, count: 3)
        if getloadavg(&l, 3) > 0 { m.load1 = round1(l[0]) }
        m.cores = ProcessInfo.processInfo.activeProcessorCount
        m.onBattery = PowerState.onBattery
        m.lowPowerMode = ProcessInfo.processInfo.isLowPowerModeEnabled
        m.thermal = thermalWord(ProcessInfo.processInfo.thermalState)
        m.memPressure = pressureWord(Int(HardwareFacts.sysctlInt("kern.memorystatus_vm_pressure_level")))
        var sw = xsw_usage(), size = MemoryLayout<xsw_usage>.size
        if sysctlbyname("vm.swapusage", &sw, &size, nil, 0) == 0 { m.swapMB = Int(sw.xsu_used / 1_048_576) }
        return m
    }

    public static func thermalWord(_ s: ProcessInfo.ThermalState) -> String {
        switch s {
        case .nominal: return "nominal"
        case .fair: return "fair"
        case .serious: return "serious"
        case .critical: return "critical"
        @unknown default: return "unknown"
        }
    }

    /// kern.memorystatus_vm_pressure_level: 1 normal, 2 warning, 4 critical.
    public static func pressureWord(_ level: Int) -> String {
        switch level {
        case 1: return "normal"
        case 2: return "warn"
        case 4: return "critical"
        default: return "unknown"
        }
    }

    /// The app.log line of the call's energy at End call (PB-274's CallEnergy; the same average the telemetry buckets).
    public static func energyLine(_ r: CallEnergy.Result) -> String {
        let power = r.onBattery ? "battery" : "ac"
        guard let mw = r.milliwatts else { return "call: energy not measured (under 30 s or no counter on this Mac), power \(power)" }
        return "call: energy \(mw) mW average (app, recorder, tips engine), power \(power)"
    }

    static func round1(_ v: Double) -> Double { (v * 10).rounded() / 10 }

    /// Whether a process first seen now started after the last reading (both on the wall clock, microseconds). Not
    /// before the first reading (`last` 0): what ran before the sampler is not this interval's.
    public static func bornSince(start: UInt64, last: UInt64) -> Bool { last > 0 && start >= last }

    // MARK: kernel readers

    /// Every pid on the Mac. `proc_listallpids` takes the buffer's size in bytes but returns a NUMBER of pids (PB-464: it
    /// was divided by the size of a pid as if it were bytes, which kept a sixteenth of the list). The buffer has room for
    /// the processes started between the count and the read; a buffer that came back full is made larger and read again.
    public static func listPids() -> [Int32] {
        var count = Int(proc_listallpids(nil, 0))
        guard count > 0 else { return [] }
        var last: [Int32] = []
        for _ in 0..<3 {
            let room = count + count / 4 + 64
            var pids = [Int32](repeating: 0, count: room)
            let got = Int(proc_listallpids(&pids, Int32(room * MemoryLayout<Int32>.size)))
            guard got > 0 else { return last }
            last = pids.prefix(min(got, room)).filter { $0 > 0 }
            if got < room { break }
            count = room * 2                               // full: there may be more
        }
        return last
    }

    private static func rusage(pid: Int32) -> rusage_info_v6? {
        var info = rusage_info_v6()
        let rc = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: rusage_info_t?.self, capacity: 1) { proc_pid_rusage(pid, RUSAGE_INFO_V6, $0) }
        }
        return rc == 0 ? info : nil
    }

    /// The whole Mac's CPU ticks since boot: busy (user, system, nice) and all (busy and idle). macOS refreshes them about
    /// once a second, so a window under a second can show no change (the reading then has no sys_cpu_pct).
    private static let host = mach_host_self()           // one port for the life of the app (each call would add a reference)

    public static func cpuTicks() -> (busy: UInt64, all: UInt64)? {
        var load = host_cpu_load_info()
        var count = mach_msg_type_number_t(MemoryLayout<host_cpu_load_info>.stride / MemoryLayout<integer_t>.stride)
        let kr = withUnsafeMutablePointer(to: &load) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { host_statistics(host, HOST_CPU_LOAD_INFO, $0, &count) }
        }
        guard kr == KERN_SUCCESS else { return nil }
        let t = load.cpu_ticks                               // user, system, idle, nice
        let busy = UInt64(t.0) + UInt64(t.1) + UInt64(t.3)
        return (busy, busy + UInt64(t.2))
    }

    /// CPU seconds one thread of this process has used (user and system); nil without a port.
    public static func threadSeconds(_ port: mach_port_t) -> Double? {
        guard port != 0 else { return nil }
        var info = thread_basic_info()
        var count = mach_msg_type_number_t(MemoryLayout<thread_basic_info>.stride / MemoryLayout<integer_t>.stride)
        let kr = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { thread_info(port, thread_flavor_t(THREAD_BASIC_INFO), $0, &count) }
        }
        guard kr == KERN_SUCCESS else { return nil }
        return Double(info.user_time.seconds) + Double(info.user_time.microseconds) / 1e6
            + Double(info.system_time.seconds) + Double(info.system_time.microseconds) / 1e6
    }

    /// PB-472: this process's page-ins so far (pages read back from disk or the swap); nil without a reading. Many in a
    /// stall point to memory; none does not rule it out (pages taken back from compressed memory may not count here).
    public static func pageins() -> Int? {
        var info = task_events_info()
        var count = mach_msg_type_number_t(MemoryLayout<task_events_info>.stride / MemoryLayout<integer_t>.stride)
        let kr = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(TASK_EVENTS_INFO), $0, &count) }
        }
        return kr == KERN_SUCCESS ? Int(info.pageins) : nil
    }

    /// The GPU's utilization in percent, as the graphics driver publishes it in the registry (readable by any process,
    /// no helper and no administrator rights); the busiest device when there are several. nil when the Mac gives none.
    static func gpuPercent() -> Int? {
        var it: io_iterator_t = 0
        guard IOServiceGetMatchingServices(kIOMainPortDefault, IOServiceMatching("IOAccelerator"), &it) == KERN_SUCCESS else { return nil }
        defer { IOObjectRelease(it) }
        var best: Int?
        while true {
            let service = IOIteratorNext(it)
            if service == 0 { break }
            if let stats = IORegistryEntryCreateCFProperty(service, "PerformanceStatistics" as CFString, kCFAllocatorDefault, 0)?
                .takeRetainedValue() as? [String: Any],
               let u = (stats["Device Utilization %"] as? NSNumber)?.intValue {
                best = max(best ?? 0, min(max(u, 0), 100))
            }
            IOObjectRelease(service)
        }
        return best
    }

    public static func roleRead(pid: Int32) -> RoleRead {
        var buf = [CChar](repeating: 0, count: 4096)
        guard proc_pidpath(pid, &buf, UInt32(buf.count)) > 0 else { return .unread }
        let path = String(cString: buf)
        guard PerfRole.isCandidate(path: path) else { return .none }
        let args = arguments(pid: pid)
        if let role = PerfRole.classify(path: path, args: args) { return .role(role) }
        return args.isEmpty ? .unread : .none
    }

    /// argv of a process (KERN_PROCARGS2), only to match it against the role rules; never stored or logged.
    static func arguments(pid: Int32) -> [String] {
        var mib: [Int32] = [CTL_KERN, KERN_PROCARGS2, pid]
        var size = 0
        guard sysctl(&mib, 3, nil, &size, nil, 0) == 0, size > 8 else { return [] }
        var data = [UInt8](repeating: 0, count: size)
        guard sysctl(&mib, 3, &data, &size, nil, 0) == 0, size > 8 else { return [] }
        let argc = Int(data[0]) | Int(data[1]) << 8 | Int(data[2]) << 16 | Int(data[3]) << 24
        var i = 4
        while i < size, data[i] != 0 { i += 1 }            // the executable path
        while i < size, data[i] == 0 { i += 1 }            // its padding
        var args: [String] = []
        while i < size, args.count < min(argc, 32) {
            var j = i
            while j < size, data[j] != 0 { j += 1 }
            args.append(String(decoding: data[i..<j], as: UTF8.self))
            i = j + 1
        }
        return args
    }
}
