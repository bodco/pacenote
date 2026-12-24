import AppKit
import Combine
import IOKit.ps
import LiveTipsCore
import SwiftUI

// PB-274 (battery mode): the power source from IOKit into PowerState (LiveTipsCore), and the periodic tick of a page:
// it stops while its window is not seen, runs 5 times slower on battery (UITimerPolicy), and names itself on the
// action trail and as an os_signpost interval, so a stall line in app.log says which timer it was.

/// Reads the power source at launch and again on every change IOKit reports (no polling).
enum PowerWatch {
    nonisolated(unsafe) private static var source: CFRunLoopSource?
    nonisolated(unsafe) private static var level: Int?
    private static let levelLock = NSLock()
    nonisolated(unsafe) private static var thermal: NSObjectProtocol?
    nonisolated(unsafe) private static var memory: DispatchSourceMemoryPressure?
    nonisolated(unsafe) private static var wrote = false
    private static let signalsQueue = DispatchQueue(label: "pacenote.power.signals", qos: .utility)

    /// PB-279: the internal battery's level in percent; nil on a Mac without one or when it cannot be read.
    static var percent: Int? { levelLock.lock(); defer { levelLock.unlock() }; return level }

    static func start() {
        guard source == nil else { return }
        update()
        let callback: IOPowerSourceCallbackType = { _ in PowerWatch.update() }
        guard let s = IOPSNotificationCreateRunLoopSource(callback, nil)?.takeRetainedValue() else { return }
        source = s
        CFRunLoopAddSource(CFRunLoopGetMain(), s, .defaultMode)
        // PB-354: the load mode's other signals, also by notification (no polling)
        thermal = NotificationCenter.default.addObserver(forName: ProcessInfo.thermalStateDidChangeNotification, object: nil,
                                                         queue: nil) { _ in PowerWatch.writeSignals() }
        let m = DispatchSource.makeMemoryPressureSource(eventMask: [.normal, .warning, .critical], queue: signalsQueue)
        m.setEventHandler { PowerWatch.writeSignals() }
        m.resume()
        memory = m
    }

    /// PB-354: <app folder>/state/power.json for the recorder's load mode (transcriber.resolve_load): on battery, the
    /// level, the thermal state and the memory pressure, as numbers and fixed words. Written at launch and on a change.
    static func writeSignals() {
        let pct = percent
        Task { @MainActor in
            let root = CallEngine.shared.appRoot
            signalsQueue.async {
                let path = (root as NSString).appendingPathComponent(LoadMode.signalsFile)
                try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent,
                                                         withIntermediateDirectories: true)
                try? LoadMode.currentSignals(percent: pct).write(to: URL(fileURLWithPath: path), options: .atomic)
            }
        }
    }

    static func update() {
        var type: String?
        if let snap = IOPSCopyPowerSourcesInfo()?.takeRetainedValue(),
           let t = IOPSGetProvidingPowerSourceType(snap)?.takeUnretainedValue() {
            type = t as String
        }
        let now = readPercent()
        levelLock.lock(); let moved = level != now; level = now; levelLock.unlock()
        let changed = PowerState.set(onBattery: PowerState.isBattery(providingType: type))
        if changed { AppLog.app("power: " + (PowerState.onBattery ? "battery" : "power")) }
        // PB-279: the storage worker pauses on battery under 20%: it learns of a change of the source or of the level
        if changed || moved { Task { @MainActor in SX3Service.shared.refreshConditions() } }
        if changed || moved || !wrote { wrote = true; writeSignals() }        // PB-354: also once at launch
    }

    private static func readPercent() -> Int? {
        guard let snap = IOPSCopyPowerSourcesInfo()?.takeRetainedValue(),
              let list = IOPSCopyPowerSourcesList(snap)?.takeRetainedValue() as? [CFTypeRef] else { return nil }
        for ps in list {
            guard let d = IOPSGetPowerSourceDescription(snap, ps)?.takeUnretainedValue() as? [String: Any],
                  (d[kIOPSTypeKey] as? String) == kIOPSInternalBatteryType else { continue }
            return SX3Engine.batteryPercent(current: d[kIOPSCurrentCapacityKey] as? Int, max: d[kIOPSMaxCapacityKey] as? Int)
        }
        return nil
    }
}

/// The timer of one periodic page tick, re-armed when the window is seen or hidden and when the power source changes.
@MainActor
final class TickClock: ObservableObject {
    let fired = PassthroughSubject<Void, Never>()
    private var timer: Timer?
    private var name = ""
    private var base: TimeInterval = 5
    private var visible = true
    private var running = false
    private var lastRun: TimeInterval?
    private var interval: TimeInterval?
    private var power: NSObjectProtocol?

    /// The shot harness renders off screen: its pages keep their plain timer.
    private static var shots: Bool { ShotDemo.active || SheetShots.active }

    func start(name: String, base: TimeInterval) {
        self.name = name; self.base = base; running = true
        if power == nil {
            power = NotificationCenter.default.addObserver(forName: PowerState.changed, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.rearm() }
            }
        }
        rearm()
    }

    func stop() {
        running = false
        timer?.invalidate(); timer = nil; interval = nil
        if let p = power { NotificationCenter.default.removeObserver(p); power = nil }
    }

    func setVisible(_ v: Bool) {
        guard v != visible else { return }
        visible = v
        if v, running, UITimerPolicy.catchUp(lastRun: lastRun, now: ActionTrail.now(), base: base) { fire() }
        rearm()
    }

    private func rearm() {
        guard running else { return }
        let want = Self.shots ? base : UITimerPolicy.pageInterval(base: base, visible: visible, onBattery: PowerState.onBattery)
        if want == interval && (timer != nil || want == nil) { return }      // already armed this way
        timer?.invalidate(); timer = nil; interval = want
        guard let want else { return }
        let t = Timer(timeInterval: want, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.fire() } }
        t.tolerance = UITimerPolicy.tolerance(want)
        RunLoop.main.add(t, forMode: .common)
        timer = t
    }

    private func fire() {
        lastRun = ActionTrail.now()
        fired.send()
    }
}

/// `.periodicTick("home", every: 2) { tick() }` in place of `.onReceive(Timer.publish(every: 2, ...))`.
struct PeriodicTick: ViewModifier {
    let name: String
    let base: TimeInterval
    let action: () -> Void
    @StateObject private var clock = TickClock()

    func body(content: Content) -> some View {
        content
            .background(WindowSeen { v in clock.setVisible(v) }.frame(width: 0, height: 0).accessibilityHidden(true))
            .onAppear { clock.start(name: name, base: base) }
            .onDisappear { clock.stop() }
            .onReceive(clock.fired) { _ in
                let span = ActionTrail.span(UITimerPolicy.tickName(name))     // the stall line names this tick
                action()
                span.end()
            }
    }
}

extension View {
    func periodicTick(_ name: String, every base: TimeInterval, perform action: @escaping () -> Void) -> some View {
        modifier(PeriodicTick(name: name, base: base, action: action))
    }
}

/// Whether the window that holds this view is on screen and not fully covered (NSWindow.occlusionState): hidden,
/// minimized, closed, covered by other windows or on another Space all count as not seen.
struct WindowSeen: NSViewRepresentable {
    let changed: (Bool) -> Void

    func makeNSView(context: Context) -> Probe { Probe(changed) }
    func updateNSView(_ v: Probe, context: Context) { v.changed = changed }

    final class Probe: NSView {
        var changed: (Bool) -> Void
        private var tokens: [NSObjectProtocol] = []

        init(_ changed: @escaping (Bool) -> Void) { self.changed = changed; super.init(frame: .zero) }
        required init?(coder: NSCoder) { nil }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            for t in tokens { NotificationCenter.default.removeObserver(t) }
            tokens = []
            guard let w = window else { changed(false); return }
            let names: [Notification.Name] = [NSWindow.didChangeOcclusionStateNotification, NSWindow.willCloseNotification,
                                              NSWindow.didMiniaturizeNotification, NSWindow.didDeminiaturizeNotification]
            for n in names {
                tokens.append(NotificationCenter.default.addObserver(forName: n, object: w, queue: .main) { [weak self] note in
                    MainActor.assumeIsolated { self?.report(closing: note.name == NSWindow.willCloseNotification) }
                })
            }
            report(closing: false)
        }

        private func report(closing: Bool) {
            guard let w = window else { changed(false); return }
            changed(!closing && w.isVisible && !w.isMiniaturized && w.occlusionState.contains(.visible))
        }

        deinit { for t in tokens { NotificationCenter.default.removeObserver(t) } }
    }
}
