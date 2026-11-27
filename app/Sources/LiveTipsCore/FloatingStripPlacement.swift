import Foundation
import CoreGraphics

/// PB-137: where the floating call strip may sit. The user's own place is kept as it is while the strip is fully on
/// some display; only an unreachable strip (a display was unplugged, or the height grew past an edge) is pulled back.
/// Kept here so CoreChecks covers it.
public enum FloatingStripPlacement {
    /// The origin to use for `frame`. `screens` are the displays' visible rects, `main` the main one.
    public static func origin(frame: CGRect, screens: [CGRect], main: CGRect?, dragging: Bool) -> CGPoint {
        if dragging { return frame.origin }
        if screens.contains(where: { $0.contains(frame) }) { return frame.origin }
        // Largest overlap wins, so a strip straddling two displays is pulled onto the one it mostly covers.
        func overlap(_ r: CGRect) -> CGFloat { let i = r.intersection(frame); return i.isNull ? 0 : i.width * i.height }
        let best = screens.filter { overlap($0) > 0 }.max { overlap($0) < overlap($1) }
        guard let bounds = best ?? main ?? screens.first else { return frame.origin }
        return CGPoint(x: min(max(frame.minX, bounds.minX), max(bounds.minX, bounds.maxX - frame.width)),
                       y: min(max(frame.minY, bounds.minY), max(bounds.minY, bounds.maxY - frame.height)))
    }
}
