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

    static func start() {
        guard source == nil else { return }
        update()
        let callback: IOPowerSourceCallbackType = { _ in PowerWatch.update() }
        guard let s = IOPSNotificationCreateRunLoopSource(callback, nil)?.takeRetainedValue() else { return }
        source = s
        CFRunLoopAddSource(CFRunLoopGetMain(), s, .defaultMode)
    }

    static func update() {
        var type: String?
        if let snap = IOPSCopyPowerSourcesInfo()?.takeRetainedValue(),
           let t = IOPSGetProvidingPowerSourceType(snap)?.takeUnretainedValue() {
            type = t as String
        }
        if PowerState.set(onBattery: PowerState.isBattery(providingType: type)) {
            AppLog.app("power: " + (PowerState.onBattery ? "battery" : "power"))
        }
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
