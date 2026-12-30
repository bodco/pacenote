import Darwin
import Foundation

// PB-274 (battery mode): one on-battery signal the app's parts read, the rule that slows or stops the UI timers of a
// window nobody sees, and the call's energy estimate for call_ended (PB-465: on_battery, energy). The Python side does not
// read PowerState: the recorder has its own start-of-call snapshot, cfg["on_battery"] (transcriber.resolve_model, pmset).
// (livetips_m0.gentle.on_battery is the indexer's rule, not a plain signal: LT_INDEX_ON_BATTERY=1 makes it say power.)

/// The power source as the app last saw it. PowerWatch (LiveTips) sets it from IOKit at launch and on every change of
/// the power source; anything may read it from any thread (a memory read, no IOKit call).
public enum PowerState {
    /// kIOPSBatteryPowerValue: IOPSGetProvidingPowerSourceType says "AC Power", "Battery Power" or "UPS Power".
    public static let batteryType = "Battery Power"
    /// Posted (on the thread that called `set`) when the value changed.
    public static let changed = Notification.Name("pacenote.power.changed")

    public static func isBattery(providingType: String?) -> Bool { providingType == batteryType }

    public static var onBattery: Bool { lock.lock(); defer { lock.unlock() }; return value }

    /// True when the value changed (and the notification went).
    @discardableResult
    public static func set(onBattery: Bool) -> Bool {
        lock.lock()
        let was = value
        value = onBattery
        lock.unlock()
        guard was != onBattery else { return false }
        NotificationCenter.default.post(name: changed, object: nil)
        return true
    }

    private static let lock = NSLock()
    nonisolated(unsafe) private static var value = false      // unknown counts as power (as IndexService.onACPower)
}

/// When a periodic UI timer runs. A page (Home, Settings, the Meeting Sheet, Get ready) does nothing while its window is
/// hidden, minimized, covered or on another Space, and runs 5 times slower on battery; it runs once at once when it is
/// seen again after a missed tick. The menu bar poll is also the app's status poll, so it slows only on battery with
/// its panel closed and no call live, starting or ending.
public enum UITimerPolicy {
    public static let batterySlowdown: TimeInterval = 5

    /// The interval of a page timer, nil when it should not run at all.
    public static func pageInterval(base: TimeInterval, visible: Bool, onBattery: Bool) -> TimeInterval? {
        guard visible else { return nil }
        return onBattery ? base * batterySlowdown : base
    }

    public static func menuBarInterval(base: TimeInterval, panelOpen: Bool, callActive: Bool, onBattery: Bool) -> TimeInterval {
        (onBattery && !panelOpen && !callActive) ? base * batterySlowdown : base
    }

    /// A timer's tolerance: macOS may move a wakeup by this much and join it with others.
    public static func tolerance(_ interval: TimeInterval) -> TimeInterval { interval * 0.2 }

    /// A window seen again: one tick at once when the last one is at least `base` old (or there was none).
    public static func catchUp(lastRun: TimeInterval?, now: TimeInterval, base: TimeInterval) -> Bool {
        guard let lastRun else { return true }
        return now - lastRun >= base
    }

    /// The trail and signpost name of a periodic tick ("tick.home"): what a stall line names.
    public static func tickName(_ name: String) -> String { "tick." + ActionTrail.clean(name) }
}

/// The energy of one call: the app and the recorder, from the kernel's per-process energy counter (proc_pid_rusage,
/// ri_energy_nj, nanojoules), read at the start and at every status poll (the recorder may be gone at the end, its
/// last reading counts). Thread safe. Only the bucket of the average power leaves the Mac.
/// PB-465: the same polls also keep the call's share on battery, its worst memory pressure, its swap peak and the
/// battery level at the start and the end (call_ended's on_battery, mem_pressure, swap_peak, battery_per_hour).
public final class CallEnergy: @unchecked Sendable {
    public struct Result: Equatable {
        public let onBattery: Bool
        public let milliwatts: Int?      // nil: no counter on this Mac or too short to tell
        /// PB-465: the share of the call's polls on battery (0 to 1); nil when nothing was polled
        public var batteryShare: Double?
        /// PB-465: every poll of the call was on battery
        public var allBattery = false
        /// PB-465: the worst memory pressure of the call (normal, warn, critical); nil when never known
        public var memPressure: String?
        /// PB-465: the most swap in use during the call, MB; nil when it could not be read
        public var swapPeakMB: Int?
        /// PB-465: the battery level at the start and at the end, percent; nil without a battery
        public var batteryStart: Int?
        public var batteryEnd: Int?
        public init(onBattery: Bool, milliwatts: Int?) { self.onBattery = onBattery; self.milliwatts = milliwatts }
    }

    public typealias Reader = (Int32) -> UInt64?
    /// PB-465: the memory pressure word (PerfSampler.pressureWord) and the swap in use (MB) now.
    public typealias Machine = () -> (pressure: String, swapMB: Int?)

    public static let shared = CallEnergy(reader: CallEnergy.processEnergy, clock: { ProcessInfo.processInfo.systemUptime },
                                          battery: { PowerState.onBattery }, machine: CallEnergy.machineNow)

    private let reader: Reader
    private let clock: () -> TimeInterval
    private let battery: () -> Bool
    private let machine: Machine?
    private let lock = NSLock()
    private var first: [Int32: UInt64] = [:]
    private var last: [Int32: UInt64] = [:]
    private var pids: [Int32] = []
    private var started: TimeInterval?
    private var samples = 0
    private var onBatterySamples = 0
    private var percent: (() -> Int?)?
    private var worstPressure = 0
    private var swapPeak: Int?
    private var levelStart: Int?
    private var levelEnd: Int?

    public init(reader: @escaping Reader, clock: @escaping () -> TimeInterval, battery: @escaping () -> Bool,
                machine: Machine? = nil) {
        self.reader = reader; self.clock = clock; self.battery = battery; self.machine = machine
    }

    /// A call (or a continued part) starts: these processes are measured from now. `percent`: the battery level now
    /// (PowerWatch.percent), read at every poll; nil on a Mac without a battery.
    public func begin(pids: [Int32], percent: (() -> Int?)? = nil) {
        lock.lock(); defer { lock.unlock() }
        self.pids = pids; first = [:]; last = [:]; samples = 0; onBatterySamples = 0
        self.percent = percent; worstPressure = 0; swapPeak = nil; levelStart = nil; levelEnd = nil
        started = clock()
        takeLocked()
        levelStart = levelEnd
    }

    /// A process that joins the call later (the tips engine, also after a restart).
    public func add(pid: Int32) {
        lock.lock(); defer { lock.unlock() }
        guard started != nil, !pids.contains(pid) else { return }
        pids.append(pid)
        if let v = reader(pid), v > 0 { first[pid] = v; last[pid] = v }
    }

    /// One reading of every process (the status poll, once a second, off the main thread).
    public func sample() {
        lock.lock(); defer { lock.unlock() }
        guard started != nil else { return }
        takeLocked()
    }

    /// The call ended: its result once, nil when no call was measured.
    public func end() -> Result? {
        lock.lock(); defer { lock.unlock() }
        guard let s = started else { return nil }
        takeLocked()
        let seconds = clock() - s
        var nj: UInt64 = 0
        for (pid, a) in first { if let b = last[pid], b >= a { nj += b - a } }
        started = nil
        let mw = Self.milliwatts(nanojoules: nj, seconds: seconds)
        var r = Result(onBattery: samples > 0 && onBatterySamples * 2 >= samples, milliwatts: mw)
        if samples > 0 { r.batteryShare = Double(onBatterySamples) / Double(samples) }
        r.allBattery = samples > 0 && onBatterySamples == samples
        r.memPressure = Self.pressureWords[worstPressure]
        r.swapPeakMB = swapPeak
        r.batteryStart = levelStart; r.batteryEnd = levelEnd
        percent = nil
        return r
    }

    /// PB-465: the memory pressure words by rank (0: never known).
    static let pressureWords: [Int: String] = [1: "normal", 2: "warn", 3: "critical"]

    private func takeLocked() {
        samples += 1
        if battery() { onBatterySamples += 1 }
        for pid in pids {
            guard let v = reader(pid), v > 0 else { continue }
            if first[pid] == nil { first[pid] = v }
            last[pid] = v
        }
        if let m = machine?() {
            let rank = ["normal": 1, "warn": 2, "critical": 3][m.pressure] ?? 0
            worstPressure = max(worstPressure, rank)
            if let s = m.swapMB { swapPeak = max(swapPeak ?? 0, s) }
        }
        if let p = percent?() { levelEnd = p }
    }

    /// PB-465: the memory pressure level (kern.memorystatus_vm_pressure_level) and the swap in use (vm.swapusage).
    public static func machineNow() -> (pressure: String, swapMB: Int?) {
        var sw = xsw_usage(), size = MemoryLayout<xsw_usage>.size
        let swap = sysctlbyname("vm.swapusage", &sw, &size, nil, 0) == 0 ? Int(sw.xsu_used / 1_048_576) : nil
        return (PerfSampler.pressureWord(Int(HardwareFacts.sysctlInt("kern.memorystatus_vm_pressure_level"))), swap)
    }

    /// Average power over the call in mW; nil for no energy or under 30 s.
    public static func milliwatts(nanojoules: UInt64, seconds: TimeInterval) -> Int? {
        guard nanojoules > 0, seconds >= 30 else { return nil }
        return Int((Double(nanojoules) / seconds / 1_000_000).rounded())
    }

    /// PB-465: rules/analytics.yaml > enums > energy_level (low under 300 mW, medium 300 to 1000, high over 1000).
    public static func level(milliwatts mw: Int) -> String {
        mw < 300 ? "low" : mw <= 1000 ? "medium" : "high"
    }

    /// The kernel's energy counter of one process (ri_energy_nj, nanojoules), nil when it cannot be read (the process is
    /// gone). Fix round 1: ri_billed_energy is not this process's own energy; on the gate's arm64 Mac it stayed at
    /// 1709521 nJ through 1.5 s of CPU work while ri_energy_nj grew by about 2.48 J.
    public static func processEnergy(pid: Int32) -> UInt64? {
        var info = rusage_info_v6()
        let rc = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: rusage_info_t?.self, capacity: 1) { proc_pid_rusage(pid, RUSAGE_INFO_V6, $0) }
        }
        return rc == 0 ? info.ri_energy_nj : nil
    }
}

/// PB-354 (rules/asr.yaml > load_mode, research P-16): the load mode Auto / Full / Light. The person's choice is kept
/// in <app folder>/asr_model.json > load_mode (next to the speech model choice); the recorder decides at the start of
/// a call (transcriber.resolve_load) from it and from the signals the app writes to <app folder>/state/power.json.
public enum LoadMode {
    public static let modes = ["auto", "full", "light"]
    public static let key = "load_mode"
    public static let signalsFile = "state/power.json"
    /// The tips window and the menu bar show the transcript's lag over this many seconds.
    public static let lagShownOverS = 10.0

    public static func read(_ data: Data?) -> String {
        let o = data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
        let v = (o?[key] as? String)?.lowercased() ?? ""
        return modes.contains(v) ? v : "auto"
    }

    /// asr_model.json with load_mode set; every other key stays (the recorder's measures, the speech model choice).
    public static func writing(mode: String, into data: Data?) -> Data {
        var o = (data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]) ?? [:]
        o[key] = modes.contains(mode) ? mode : "auto"
        return (try? JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted, .sortedKeys])) ?? Data()
    }

    /// Light chosen by hand takes the lighter speech model; the model to download when none is on this Mac (a fast Mac
    /// has only the default), nil otherwise. A model chosen by the person stays. Mirror of asr_choice.light_missing.
    public static func missingModel(mode: String, choice: String, installed: (String) -> Bool) -> String? {
        guard mode == "light", choice == "auto" else { return nil }
        let light = SpeechModel.listed.map(\.repo).filter { $0 != SpeechModel.defaultRepo }
        return light.contains(where: installed) ? nil : light.last
    }

    /// The lag the menu bar shows, in whole seconds; nil at or under lagShownOverS, or unknown.
    public static func lagShown(_ lag: Double?) -> Int? {
        guard let lag, lag > lagShownOverS else { return nil }
        return Int(lag.rounded())
    }

    /// state/power.json: numbers and fixed words only (PerfSampler's thermal and memory pressure words).
    public static func signals(onBattery: Bool, percent: Int?, thermal: String, memory: String) -> Data {
        var o: [String: Any] = ["on_battery": onBattery, "thermal": thermal, "memory": memory]
        if let percent { o["battery_percent"] = percent }
        return (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data()
    }

    /// The signals now: the power source as PowerState has it, the thermal state and the memory pressure level.
    public static func currentSignals(percent: Int?) -> Data {
        signals(onBattery: PowerState.onBattery, percent: percent,
                thermal: PerfSampler.thermalWord(ProcessInfo.processInfo.thermalState),
                memory: PerfSampler.pressureWord(Int(HardwareFacts.sysctlInt("kern.memorystatus_vm_pressure_level"))))
    }
}
