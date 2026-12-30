// Pacenote brand components (redesign, block 2, 2026-11-18): Route P in the three styles, the brand spinner, the
// "listening" dot and the level bars. Geometry and motion are the ones of the canvas boards RM-RouteMark and MO-Motion
// (research/redesign-src) and of research/pacenote-redesign-handoff-2026-11-18.md, sections 1.3 and 2.
//  - RouteMark: the Classic geometry (Brand.markD, stroke 92 of 626, dot r 70) in a square box, the line 74% high with
//    13% above it. Roadbook puts it on its yellow plate, the others have no plate. The dot is the Classic blue.
//  - PNSpinner: the P drawn over a quiet track in 1.6 s (drawn 0-60%, held to 85%, cleared to 100%). Roadbook in 6 steps.
//  - ListeningDot: a dot with a ring that leaves it (scale 1 to 2.4, opacity .6 to 0 in the first 70% of 1.6 s).
//  - LevelBars: five bars, quarter to full height, 0.9 to 1.3 s each, out of step; live from the sound level when given.
// PB-144: RouteMark, PNMotion and RouteGeometry are in the PacenoteDesign package (RouteMark.swift).
// PB-467: on battery and while no Pacenote window is seen the ring and the bars stand still too (PNCalm).
// Reduce Motion: nothing loops. The spinner stands at 60% drawn, the ring and the bars stand still.

import LiveTipsCore
import SwiftUI

/// PB-467: true while the endless decorative animations should stand still: the Mac runs on battery, or no Pacenote window
/// is seen (covered, minimized, on another Space). The tips page gets the same through LiveTips.setCalm (Prompter.pushCalm).
@MainActor final class PNCalm: ObservableObject {
    static let shared = PNCalm()
    @Published private(set) var still = false
    private init() {
        let c = NotificationCenter.default
        c.addObserver(forName: PowerState.changed, object: nil, queue: .main) { [weak self] _ in MainActor.assumeIsolated { self?.refresh() } }
        c.addObserver(forName: NSWindow.didChangeOcclusionStateNotification, object: nil, queue: .main) { [weak self] _ in MainActor.assumeIsolated { self?.refresh() } }
        refresh()
    }
    func refresh() {
        let seen = NSApp?.windows.contains { $0.isVisible && !$0.isMiniaturized && $0.occlusionState.contains(.visible) && $0.frame.width > 40 } ?? true
        let now = PowerState.onBattery || !seen
        if now != still { still = now }
    }
}

/// The brand spinner. 16 in buttons and rows, 24 in lists, 40 for a whole panel, 96 for a window. Never under 16.
/// `line` is the ink (onAccent inside the main button), `track` the quiet whole P, `dot` the blue start dot.
struct PNSpinner: View {
    var size: CGFloat = 16
    var line: Color? = nil
    var dot: Color? = nil
    var track: Color? = nil
    /// The tokens to draw with (motion steps, default colours); nil = the app's style. Volya components pass their own.
    var theme: PNTheme? = nil
    @Environment(\.pnTheme) private var appTheme
    @Environment(\.accessibilityReduceMotion) private var reduce

    var body: some View {
        let t = theme ?? appTheme
        let lineC = line ?? Color(pnHex: t.ink), trackC = track ?? Color(pnHex: t.rule), dotC = dot ?? Color(pnHex: t.spDot)
        let still = reduce || SheetShots.active || ShotDemo.active     // the shot harness draws one still frame: no display-link redraws offscreen
        TimelineView(.animation(paused: still)) { tl in
            Canvas { ctx, sz in
                let g = still ? (drawn: 0.6, opacity: 1.0) : PNMotion.draw(tl.date, steps: t.drawSteps)
                let s = sz.height / Brand.markBox.height
                let tf = RouteGeometry.transform(height: sz.height, x: (sz.width - Brand.markBox.width * s) / 2, y: 0)
                let style = StrokeStyle(lineWidth: Brand.markStroke * s, lineCap: .round, lineJoin: .round)
                let whole = RouteGeometry.path.applying(tf)
                ctx.stroke(whole, with: .color(trackC), style: style)
                if g.drawn > 0 {
                    ctx.stroke(RouteGeometry.path.trimmedPath(from: 0, to: CGFloat(g.drawn)).applying(tf), with: .color(lineC.opacity(g.opacity)), style: style)
                }
                let c = Brand.dot.center.applying(tf), r = Brand.dot.radius * s
                ctx.fill(Path(ellipseIn: CGRect(x: c.x - r, y: c.y - r, width: 2 * r, height: 2 * r)), with: .color(dotC))
            }
        }
        .frame(width: size, height: size)
        .accessibilityElement()
        .accessibilityLabel(L("common.working"))
    }
}

/// The dot of "listening": recording red with a ring that leaves it. No ring when paused or on Reduce Motion.
struct ListeningDot: View {
    var size: CGFloat = 10
    var color: Color? = nil
    var ring = true
    @Environment(\.pnTheme) private var t
    @Environment(\.accessibilityReduceMotion) private var reduce
    @ObservedObject private var calm = PNCalm.shared

    var body: some View {
        let c = color ?? Color(pnHex: t.rec)
        let animated = ring && !reduce && !calm.still && !ShotDemo.active      // PB-2: a still frame in the shot modes
        TimelineView(.animation(paused: !animated)) { tl in
            let g = animated ? PNMotion.ring(tl.date, steps: t.ringSteps) : (scale: CGFloat(1), opacity: 0.0)
            ZStack {
                Circle().fill(c).scaleEffect(g.scale).opacity(g.opacity)
                Circle().fill(c)
            }
            .frame(width: size, height: size)
        }
        .accessibilityHidden(true)
    }
}

/// Five level bars in recording red. `level` (0...1, the sound level of the mic and the call) drives them live;
/// without it they loop on their own. Square bars in Roadbook, round in the others.
struct LevelBars: View {
    var height: CGFloat = 14
    var color: Color? = nil
    var level: Double? = nil
    @Environment(\.pnTheme) private var t
    @Environment(\.accessibilityReduceMotion) private var reduce
    @ObservedObject private var calm = PNCalm.shared

    /// 3 px bars with a 2 px gap at 14, 6 and 4 at 40, 12 and 8 at 64 (the sizes of the boards).
    private var barWidth: CGFloat { height <= 20 ? 3 : (height <= 48 ? 6 : 12) }
    private var gap: CGFloat { height <= 20 ? 2 : (height <= 48 ? 4 : 8) }

    var body: some View {
        let c = color ?? Color(pnHex: t.rec)
        TimelineView(.animation(paused: reduce || calm.still || ShotDemo.active)) { tl in
            HStack(alignment: .bottom, spacing: gap) {
                ForEach(0..<5, id: \.self) { i in
                    RoundedRectangle(cornerRadius: t.barRound ? barWidth / 2 : 0)
                        .fill(c)
                        .frame(width: barWidth, height: height)
                        .scaleEffect(y: scale(i, tl.date), anchor: .bottom)
                }
            }
            .frame(height: height, alignment: .bottom)
        }
        .accessibilityHidden(true)
    }

    private func scale(_ i: Int, _ date: Date) -> CGFloat {
        if (reduce || calm.still || ShotDemo.active) && level == nil { return CGFloat(PNMotion.barRest[i]) }     // PB-2: still in the shot modes
        if let level {
            let l = max(0, min(1, level))
            return CGFloat(0.2 + 0.8 * min(1, l * PNMotion.barRest[i] * 1.6))
        }
        return CGFloat(PNMotion.bar(i, date, steps: t.barSteps))
    }
}

/// The empty "Listening" state: the mark with a ring, the level bars next to it (52 pt mark, 40 pt bars).
struct ListeningMark: View {
    var size: CGFloat = 52
    var level: Double? = nil
    @Environment(\.pnTheme) private var t
    var body: some View {
        HStack(spacing: 14) {
            RouteMark(size: size, dot: Color(pnHex: t.rec), ring: true)
            LevelBars(height: 40, level: level)
        }
    }
}
