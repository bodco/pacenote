// Route P, the mark, and the motion maths of the brand loops (redesign, block 2, 2026-11-18). PB-144: in the
// PacenoteDesign package; the spinner, the listening dot and the level bars stay in the app (BrandComponents.swift).
// Geometry and motion are the ones of the canvas boards RM-RouteMark and MO-Motion, sections 1.3 and 2 of the
// redesign handoff. RouteMark: the Classic geometry (Brand.markD, stroke 92 of 626, dot r 70) in a square box, the
// line 74% high with 13% above it. Roadbook puts it on its yellow plate, the others have no plate.

import SwiftUI

/// Easing and cycle maths of the three loops (the same numbers as the CSS keyframes in tokens.css).
public enum PNMotion {
    public static let cycle: Double = 1.6

    /// CSS cubic-bezier(x1, y1, x2, y2) at progress x.
    public static func bezier(_ x1: Double, _ y1: Double, _ x2: Double, _ y2: Double, _ x: Double) -> Double {
        if x <= 0 { return 0 }
        if x >= 1 { return 1 }
        func cx(_ t: Double) -> Double { 3 * (1 - t) * (1 - t) * t * x1 + 3 * (1 - t) * t * t * x2 + t * t * t }
        func cy(_ t: Double) -> Double { 3 * (1 - t) * (1 - t) * t * y1 + 3 * (1 - t) * t * t * y2 + t * t * t }
        var lo = 0.0, hi = 1.0, t = x
        for _ in 0..<32 {
            let v = cx(t)
            if abs(v - x) < 1e-5 { break }
            if v < x { lo = t } else { hi = t }
            t = (lo + hi) / 2
        }
        return cy(t)
    }

    /// steps(n, end) at progress u, or the curve when n is nil.
    public static func stepped(_ u: Double, _ n: Int?, _ curve: (Double) -> Double) -> Double {
        guard let n else { return curve(u) }
        return u >= 1 ? 1 : (u * Double(n)).rounded(.down) / Double(n)
    }

    /// Phase 0..<1 of the 1.6 s loop at a date.
    public static func phase(_ date: Date) -> Double {
        date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: cycle) / cycle
    }

    /// The ring leaving a dot: scale 1 -> 2.4 and opacity .6 -> 0 over the first 70% of the loop, then at rest.
    public static func ring(_ date: Date, steps: Int?) -> (scale: CGFloat, opacity: Double) {
        let u = min(1, phase(date) / 0.7)
        let e = stepped(u, steps) { bezier(0.3, 0, 0.2, 1, $0) }
        return (CGFloat(1 + 1.4 * e), 0.6 * (1 - e))
    }

    /// The spinner's line: how much of the P is drawn and its opacity.
    public static func draw(_ date: Date, steps: Int?) -> (drawn: Double, opacity: Double) {
        let t = phase(date)
        if t < 0.6 { return (stepped(t / 0.6, steps) { bezier(0.45, 0, 0.2, 1, $0) }, 1) }
        if t < 0.85 { return (1, 1) }
        return (1, max(0, 1 - (t - 0.85) / 0.15))
    }

    public static let barSeconds: [Double] = [0.9, 1.1, 1.3, 1.0, 1.2]
    public static let barRest: [Double] = [0.5, 0.9, 0.35, 0.75, 0.55]

    /// Height (0.25...1) of bar i at a date: a triangle wave through ease-in-out, or steps(3) in Roadbook.
    public static func bar(_ i: Int, _ date: Date, steps: Int?) -> Double {
        let d = barSeconds[i]
        let u = (date.timeIntervalSinceReferenceDate + 0.17 * Double(i)).truncatingRemainder(dividingBy: d) / d
        let tri = u < 0.5 ? u * 2 : (1 - u) * 2
        let e = stepped(tri, steps) { bezier(0.42, 0, 0.58, 1, $0) }
        return 0.25 + 0.75 * e
    }
}

/// The geometry of Route P, parsed once.
public enum RouteGeometry {
    public static let path = Path(SVGPath.cgPath(Brand.markD))

    /// Maps the mark's viewBox (320 206 460 626) to a mark of the given height whose top-left is at (x, y).
    public static func transform(height h: CGFloat, x: CGFloat, y: CGFloat) -> CGAffineTransform {
        let s = h / Brand.markBox.height
        return CGAffineTransform(translationX: x, y: y).scaledBy(x: s, y: s).translatedBy(x: -Brand.markBox.minX, y: -Brand.markBox.minY)
    }
}

/// Route P in a square box. Roadbook: black line on its yellow plate; Broadsheet and Classic: no plate.
/// The line is never rotated, thinned or put in a shape. `dot` overrides the start dot (a call state), `ring` adds the
/// listening ring around it.
public struct RouteMark: View {
    var size: CGFloat
    var dot: Color? = nil
    var ring = false
    var ringColor: Color? = nil
    @Environment(\.pnTheme) private var t
    @Environment(\.accessibilityReduceMotion) private var reduce
    public init(size: CGFloat, dot: Color? = nil, ring: Bool = false, ringColor: Color? = nil) {
        self.size = size; self.dot = dot; self.ring = ring; self.ringColor = ringColor
    }

    public var body: some View {
        let plate = t.markBg.map { Color(pnHex: $0) }
        let line = Color(pnHex: t.markFg)
        let dotColor = dot ?? Color(pnHex: t.markDot)
        let animated = ring && !reduce
        TimelineView(.animation(paused: !animated)) { tl in
            Canvas { ctx, sz in
                let h = sz.height * 0.74
                let tf = RouteGeometry.transform(height: h, x: (sz.width - Brand.markBox.width * h / Brand.markBox.height) / 2, y: sz.height * 0.13)
                let s = h / Brand.markBox.height
                ctx.stroke(RouteGeometry.path.applying(tf), with: .color(line),
                           style: StrokeStyle(lineWidth: Brand.markStroke * s, lineCap: .round, lineJoin: .round))
                let c = Brand.dot.center.applying(tf), r = Brand.dot.radius * s
                if animated {
                    let g = PNMotion.ring(tl.date, steps: t.ringSteps), rr = r * g.scale
                    ctx.fill(Path(ellipseIn: CGRect(x: c.x - rr, y: c.y - rr, width: 2 * rr, height: 2 * rr)),
                             with: .color((ringColor ?? dotColor).opacity(g.opacity)))
                }
                ctx.fill(Path(ellipseIn: CGRect(x: c.x - r, y: c.y - r, width: 2 * r, height: 2 * r)), with: .color(dotColor))
            }
        }
        .frame(width: size, height: size)
        .background(plate ?? .clear)
        .accessibilityElement()
        .accessibilityLabel("Pacenote")
    }
}
