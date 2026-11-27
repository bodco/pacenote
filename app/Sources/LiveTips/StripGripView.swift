import AppKit
import SwiftUI

/// PB-137: the AppKit side of the floating call strip's grip: a transparent view that moves the strip.
struct StripGrip: NSViewRepresentable {
    func makeNSView(context: Context) -> StripGripView { StripGripView() }
    func updateNSView(_ view: StripGripView, context: Context) {}
}

final class StripGripView: NSView {
    /// The grip moves the window itself from the mouse events it gets (no AppKit drag loop), so every drag is the same code
    /// path that shot mode's probe drives with real mouse events, and the buttons never see the drag.
    private var start: (mouse: NSPoint, origin: NSPoint)?
    override var mouseDownCanMoveWindow: Bool { false }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) {
        guard let w = window else { return }
        start = (w.convertPoint(toScreen: event.locationInWindow), w.frame.origin)
    }
    override func mouseDragged(with event: NSEvent) {
        guard let w = window, let s = start else { return }
        let p = w.convertPoint(toScreen: event.locationInWindow)
        w.setFrameOrigin(NSPoint(x: s.origin.x + p.x - s.mouse.x, y: s.origin.y + p.y - s.mouse.y))
    }
    override func mouseUp(with event: NSEvent) {
        start = nil
        if let w = window, !w.frameAutosaveName.isEmpty { w.saveFrame(usingName: w.frameAutosaveName) }   // remembered for the next call
    }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .openHand) }
}
