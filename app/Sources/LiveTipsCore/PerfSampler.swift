import Darwin
import Foundation

// PB-344 (research P-6): what a support look needs to rank the causes of a slow call by numbers.
//  1. HardwareFacts: the Mac's model, chip, memory, cores and Low Power Mode, one line in versions.txt of the export.
//  2. PerfSampler: logs/perf.jsonl, one line every 5 s during a call: CPU and memory per role, process counts, load, power
//     source, thermal state, memory pressure. Only fixed role names and numbers: never a process name, a path or an argument.
//  3. PerfSampler.energyLine: the call's energy (CallEnergy) as one app.log line at End call.
//  4. StallRun and MainStack: a run of main-thread stalls longer than 30 s logs the top frames of the main thread once.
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
    public static let frames = 15

    /// The Mach port of the main thread (any thread may ask).
    public static var mainThread: mach_port_t { pthread_mach_thread_np(pthread_main_thread_np()) }

    /// Suspends `thread`, walks its frame pointers (arm64) and resumes it; nothing is allocated while it is suspended
    /// (the malloc lock may be held by that thread). Addresses only: `symbols` names them afterwards.
    public static func capture(thread: mach_port_t, maxFrames: Int = frames) -> [UInt64] {
        #if arch(arm64)
        guard thread != pthread_mach_thread_np(pthread_self()), maxFrames > 0 else { return [] }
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
}

/// logs/perf.jsonl: one line every 5 s while a call runs.
public final class PerfSampler: @unchecked Sendable {
    public static let shared = PerfSampler()
    public static let interval: TimeInterval = 5
    public static let fileName = "perf.jsonl"
    public static let maxBytes: Int64 = 1_000_000
    public static let keep = 3

    private struct Seen { var start: UInt64; var role: String?; var cpuNs: UInt64? }
    private let queue = DispatchQueue(label: "pacenote.perf", qos: .utility)
    private var timer: DispatchSourceTimer?
    private var seen: [Int32: Seen] = [:]
    private var lastAt: TimeInterval = 0
    private let timebase: (numer: UInt64, denom: UInt64) = {
        var t = mach_timebase_info_data_t(); mach_timebase_info(&t)
        return (UInt64(t.numer), UInt64(max(t.denom, 1)))
    }()

    private let every: TimeInterval
    public init(interval: TimeInterval = PerfSampler.interval) { every = interval }

    /// Starts the 5 s timer; `file` gives the path of perf.jsonl (read on the sampler's queue). A second call does nothing.
    public func start(file: @escaping @Sendable () -> String) {
        queue.async { [self] in
            guard timer == nil else { return }
            seen = [:]; lastAt = 0
            _ = sample()      // the baseline of the CPU counters: no line
            let t = DispatchSource.makeTimerSource(queue: queue)
            t.schedule(deadline: .now() + every, repeating: every, leeway: .milliseconds(every >= 1 ? 500 : 20))
            t.setEventHandler { [self] in
                if let line = sample() { LogFile.append(line, to: file(), maxBytes: Self.maxBytes, keep: Self.keep) }
            }
            timer = t
            t.resume()
        }
    }

    public func stop() {
        queue.async { [self] in timer?.cancel(); timer = nil; seen = [:] }
    }

    /// One reading. The first one only sets the baseline and returns nil. Call on the sampler's queue (or alone in a test).
    public func sample(now: TimeInterval = ProcessInfo.processInfo.systemUptime) -> String? {
        let began = DispatchTime.now().uptimeNanoseconds
        let elapsed = now - lastAt
        let baseline = lastAt == 0
        lastAt = now
        var roles: [String: (n: Int, cpuNs: UInt64, mem: UInt64)] = [:]
        var alive = Set<Int32>()
        let me = getpid()
        for pid in Self.allPids() {
            guard pid > 0 else { continue }
            var info = proc_bsdinfo()
            guard proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &info, Int32(MemoryLayout<proc_bsdinfo>.size)) > 0 else { continue }
            let start = info.pbi_start_tvsec &* 1_000_000 &+ info.pbi_start_tvusec
            var entry = seen[pid]
            if entry == nil || entry!.start != start {
                entry = Seen(start: start, role: pid == me ? "app" : Self.roleOf(pid: pid), cpuNs: nil)
            }
            alive.insert(pid)
            guard let role = entry!.role, let ru = Self.rusage(pid: pid) else { seen[pid] = entry; continue }
            let cpu = (ru.ri_user_time &+ ru.ri_system_time) &* timebase.numer / timebase.denom
            var r = roles[role] ?? (0, 0, 0)
            r.n += 1; r.mem += ru.ri_phys_footprint
            if let prev = entry!.cpuNs, cpu >= prev { r.cpuNs += cpu - prev }
            roles[role] = r
            entry!.cpuNs = cpu
            seen[pid] = entry
        }
        seen = seen.filter { alive.contains($0.key) }
        guard !baseline, elapsed > 0.5 else { return nil }
        let ms = Int(((DispatchTime.now().uptimeNanoseconds - began) / 1_000_000))
        var out: [String: Any] = [:]
        for (role, r) in roles {
            out[role] = ["n": r.n, "cpu_pct": Self.round1(Double(r.cpuNs) / (elapsed * 1e9) * 100), "mem_mb": Int(r.mem / 1_048_576)]
        }
        return Self.line(at: Date(), machine: Self.machine(), roles: out, samplerMs: ms)
    }

    /// The line itself (compact JSON, keys sorted so a diff of two lines reads).
    public static func line(at: Date, machine: [String: Any], roles: [String: Any], samplerMs: Int) -> String {
        var o = machine
        o["at"] = ISO8601DateFormatter().string(from: at)
        o["roles"] = roles
        o["sampler_ms"] = samplerMs
        guard let d = try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys]) else { return "{}" }
        return String(decoding: d, as: UTF8.self)
    }

    /// load, power source, thermal state, memory pressure, swap; all numbers or fixed words.
    public static func machine() -> [String: Any] {
        var m: [String: Any] = [:]
        var l = [Double](repeating: 0, count: 3)
        if getloadavg(&l, 3) > 0 { m["load1"] = round1(l[0]) }
        m["cores"] = ProcessInfo.processInfo.activeProcessorCount
        m["power"] = PowerState.onBattery ? "battery" : "ac"
        m["low_power_mode"] = ProcessInfo.processInfo.isLowPowerModeEnabled
        m["thermal"] = thermalWord(ProcessInfo.processInfo.thermalState)
        m["mem_pressure"] = pressureWord(Int(HardwareFacts.sysctlInt("kern.memorystatus_vm_pressure_level")))
        var sw = xsw_usage(), size = MemoryLayout<xsw_usage>.size
        if sysctlbyname("vm.swapusage", &sw, &size, nil, 0) == 0 { m["swap_used_mb"] = Int(sw.xsu_used / 1_048_576) }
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

    // MARK: kernel readers

    private static func allPids() -> [Int32] {
        let bytes = proc_listallpids(nil, 0)
        guard bytes > 0 else { return [] }
        var pids = [Int32](repeating: 0, count: Int(bytes) / MemoryLayout<Int32>.size + 64)
        let got = proc_listallpids(&pids, Int32(pids.count * MemoryLayout<Int32>.size))
        guard got > 0 else { return [] }
        return Array(pids.prefix(Int(got) / MemoryLayout<Int32>.size).filter { $0 > 0 })
    }

    private static func rusage(pid: Int32) -> rusage_info_v4? {
        var info = rusage_info_v4()
        let rc = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: rusage_info_t?.self, capacity: 1) { proc_pid_rusage(pid, RUSAGE_INFO_V4, $0) }
        }
        return rc == 0 ? info : nil
    }

    private static func roleOf(pid: Int32) -> String? {
        var buf = [CChar](repeating: 0, count: 4096)
        guard proc_pidpath(pid, &buf, UInt32(buf.count)) > 0 else { return nil }
        let path = String(cString: buf)
        guard PerfRole.isCandidate(path: path) else { return nil }
        return PerfRole.classify(path: path, args: arguments(pid: pid))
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
